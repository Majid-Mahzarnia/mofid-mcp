#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
export SYSTEMD_PAGER=cat GIT_PAGER=cat
PHASE=EXTRACT
STAGE=$(mktemp -d)
cleanup(){ rm -rf -- "$STAGE"; }
trap cleanup EXIT
trap 'rc=$?; echo "CONTROL_CENTER_FAILED phase=$PHASE line=$LINENO rc=$rc" >&2' ERR
cd "$STAGE"
cat > server.py <<'CC_EMBED_0_END'
import ssl, ipaddress, logging, traceback, shutil, base64, os, json, time, sqlite3, hashlib, secrets, hmac, re, threading, subprocess, socket, struct, unicodedata, urllib.request
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from http.cookies import SimpleCookie
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
BASE=Path(__file__).resolve().parent
DB=Path(os.environ.get('CC_DB','/var/lib/portfolio-control-center/users.db'))
SNAP=Path(os.environ.get('CC_SNAPSHOT','/var/lib/portfolio-status/latest.json'))
PORT=int(os.environ.get('CC_PORT','8765'))
TEST=os.environ.get('CC_TEST_MODE')=='1'
PROXY=os.environ.get('CC_PROXY')=='1'
ORIGIN=os.environ.get('CC_ORIGIN',f'http://127.0.0.1:{PORT}' if TEST else '')
HOST=urlsplit(ORIGIN).netloc
BIND=os.environ.get('CC_BIND','127.0.0.1')
AUTH_SOCKET=os.environ.get('CC_AUTH_SOCKET','/run/portfolio-auth-bridge/bridge.sock')
BROKER_SOCKET=os.environ.get('CC_BROKER_SOCKET','/run/portfolio-control-broker/control.sock')
BROWSER_SOCKET=os.environ.get('CC_BROWSER_SOCKET','/run/mofid-browser/browser.sock')
AUTH_URL=ORIGIN
MFA_KEY=Path(os.environ.get('CC_MFA_KEY','/etc/portfolio-control-center/mfa.key'))
SETTINGS={'refresh_seconds':(5,120,15),'snapshot_stale_seconds':(60,3600,360),'search_limit':(10,250,100)}
UNITS=tuple(x+'.service' for x in ('mofid-browser','mofid-market','mofid-refresh','portfolio-mcp','portfolio-tunnel','portfolio-status','portfolio-research','portfolio-universe','portfolio-fundamental','portfolio-quality','portfolio-validation','portfolio-backtest','portfolio-backup','portfolio-wal-keeper'))+tuple(x+'.timer' for x in ('mofid-market','mofid-refresh','portfolio-status','portfolio-research','portfolio-universe','portfolio-fundamental','portfolio-quality','portfolio-validation','portfolio-backtest','portfolio-backup'))
ROLES={'admin','operator','analyst','viewer'}
LOCK=threading.Lock(); CACHE={}; LIMIT={}
def db():
 c=sqlite3.connect(DB,timeout=10); c.row_factory=sqlite3.Row; return c
def init():
 os.umask(0o077)
 with db() as c:
  c.executescript('''CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, salt TEXT NOT NULL, digest TEXT NOT NULL, role TEXT NOT NULL); CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, name TEXT NOT NULL, expires INTEGER NOT NULL, csrf TEXT NOT NULL); CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value INTEGER NOT NULL); CREATE TABLE IF NOT EXISTS user_mfa(name TEXT PRIMARY KEY, encrypted BLOB NOT NULL, last_step INTEGER NOT NULL DEFAULT -1); CREATE TABLE IF NOT EXISTS errors(at INTEGER NOT NULL,request_id TEXT NOT NULL,route TEXT NOT NULL,kind TEXT NOT NULL,location TEXT NOT NULL); CREATE TABLE IF NOT EXISTS audit(at INTEGER NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL, result TEXT NOT NULL);''')
def digest(p,s): return hashlib.pbkdf2_hmac('sha256',p.encode(),bytes.fromhex(s),600000).hex()
def totp_seed():return base64.b32encode(secrets.token_bytes(20)).decode().rstrip('=')
def totp(seed,step):
 key=base64.b32decode(seed+'='*((-len(seed))%8));raw=hmac.new(key,struct.pack('>Q',step),hashlib.sha1).digest();i=raw[-1]&15;return str((struct.unpack('>I',raw[i:i+4])[0]&0x7fffffff)%1000000).zfill(6)
def check_totp(seed,code,last=-1,now=None):
 if not isinstance(code,str) or not re.fullmatch(r'[0-9]{6}',code):return None
 step=int((time.time() if now is None else now)//30)
 for i in (step,step-1,step+1):
  if i>last and hmac.compare_digest(totp(seed,i),code):return i
 return None
def enc_seed(name,seed):
 key=MFA_KEY.read_bytes();nonce=secrets.token_bytes(12);return nonce+AESGCM(key).encrypt(nonce,seed.encode(),name.encode())
def dec_seed(name,value):return AESGCM(MFA_KEY.read_bytes()).decrypt(value[:12],value[12:],name.encode()).decode()
def authenticate_mfa(name,role,code):
 with db() as c:
  c.execute('BEGIN IMMEDIATE');r=c.execute('SELECT encrypted,last_step FROM user_mfa WHERE name=?',(name,)).fetchone()
  if not r:return True
  step=check_totp(dec_seed(name,r['encrypted']),code,r['last_step'])
  if step is None:return False
  c.execute('UPDATE user_mfa SET last_step=? WHERE name=?',(step,name));return True
def useradd(name,p,role,seed=None):
 if not re.fullmatch(r'[A-Za-z0-9_.-]{3,48}',name) or role not in ROLES or not 4<=len(p)<=256: raise ValueError('Invalid username, role or password (4+ characters)')
 salt=secrets.token_hex(32)
 with db() as c:
  c.execute('INSERT INTO users VALUES(?,?,?,?)',(name,salt,digest(p,salt),role))
  if seed:c.execute('INSERT INTO user_mfa VALUES(?,?,-1)',(name,enc_seed(name,seed)))
def setting_values():
 with db() as c: values=dict(c.execute('SELECT key,value FROM settings'))
 return {k:values.get(k,v[2]) for k,v in SETTINGS.items()}
def set_setting(key,value):
 if key not in SETTINGS or type(value) is not int or not SETTINGS[key][0]<=value<=SETTINGS[key][1]:raise ValueError('Invalid setting')
 with db() as c:c.execute('INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(key,value))
def rotate_user(name,password,role=None):
 if not isinstance(password,str) or not 4<=len(password)<=256:raise ValueError('Invalid password')
 if role is not None and role not in ROLES:raise ValueError('Invalid role')
 salt=secrets.token_hex(32)
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  row=c.execute('SELECT role FROM users WHERE name=?',(name,)).fetchone()
  if not row:raise ValueError('Unknown user')
  if row['role']=='admin' and role not in (None,'admin') and c.execute("SELECT count(*) FROM users WHERE role='admin'").fetchone()[0]<=1:raise ValueError('Last admin')
  c.execute('UPDATE users SET salt=?,digest=?,role=? WHERE name=?',(salt,digest(password,salt),role or row['role'],name))
  seed=None
  c.execute('DELETE FROM sessions WHERE name=?',(name,))
 return seed
def reauth(u,pw):
 if not isinstance(pw,str) or len(pw)>256:return False
 if not rate('reauth:'+u['name'],8,60):return False
 with db() as c:r=c.execute('SELECT * FROM users WHERE name=?',(u['name'],)).fetchone()
 return bool(r and hmac.compare_digest(digest(pw,r['salt']),r['digest']))
def rate(key,n,seconds):
 now=time.monotonic()
 with LOCK:
  if len(LIMIT)>4096:
   for k in list(LIMIT):
    if not LIMIT[k] or now-LIMIT[k][-1]>600:LIMIT.pop(k,None)
   if len(LIMIT)>4096 and key not in LIMIT:return False
  a=[t for t in LIMIT.get(key,[]) if now-t<seconds]
  if len(a)>=n:return False
  LIMIT[key]=a+[now];return True
def auth_ipc(payload):
 with socket.socket(socket.AF_UNIX) as s:
  s.settimeout(15);s.connect(AUTH_SOCKET);s.sendall(json.dumps(payload).encode()+b'\n');raw=s.makefile('rb').readline(8193)
  if not raw or len(raw)>8192:raise ValueError('Auth IPC response')
  d=json.loads(raw)
  if not isinstance(d,dict):raise ValueError('Auth IPC response')
  return d
def auth_state():
 d=auth_ipc({'action':'status'});r={'status':str(d.get('status','UNKNOWN'))[:80]}
 if d.get('status')=='OTP_REQUIRED' and isinstance(d.get('form_token'),str):r['challenge']=hashlib.sha256(d['form_token'].encode()).hexdigest()
 return r
def submit_otp(b):
 code=b.get('otp');challenge=b.get('challenge')
 if not isinstance(code,str) or not re.fullmatch(r'[0-9]{4,8}',code) or not isinstance(challenge,str):raise ValueError('Invalid OTP')
 d=auth_ipc({'action':'status'});token=d.get('form_token')
 if d.get('status')!='OTP_REQUIRED' or not isinstance(token,str) or not hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(),challenge):raise ValueError('Expired challenge')
 r=auth_ipc({'action':'submit','token':token,'otp':code});return {'status':str(r.get('status','UNKNOWN'))[:80]}
def broker_request(payload):
 with socket.socket(socket.AF_UNIX) as s:
  s.settimeout(220);s.connect(BROKER_SOCKET);s.sendall(json.dumps(payload).encode()+b'\n');return json.loads(s.makefile('rb').readline(8192))
def audit(actor,action,target,result):
 with db() as c:
  c.execute('INSERT INTO audit VALUES(?,?,?,?,?)',(int(time.time()),str(actor)[:48],str(action)[:80],str(target)[:128],str(result)[:80]));c.execute('DELETE FROM audit WHERE rowid <= (SELECT max(rowid)-20000 FROM audit)')
def norm(s):return ''.join(unicodedata.normalize('NFKC',str(s)).replace('ي','ی').replace('ك','ک').replace('\u200c','').casefold().split())
def snapshot():
 with LOCK:
  st=SNAP.stat()
  if st.st_size>12000000:raise ValueError('Snapshot too large')
  key=(st.st_ino,st.st_mtime_ns,st.st_size)
  if CACHE.get('key')!=key:
   with SNAP.open('rb') as f:raw=f.read(12000001)
   if len(raw)>12000000:raise ValueError('Snapshot too large')
   d=json.loads(raw)
   if d.get('version')!='1.31.0' or not isinstance(d.get('symbols'),dict) or not isinstance(d.get('sections'),dict):raise ValueError('Unsupported snapshot')
   CACHE.update(key=key,data=d)
  return CACHE['data']
def meta(d):
 age=time.time()-float(d['generated_epoch']);return {'generated_at':d['generated_at'],'age':round(age,1),'stale':not 0<=age<=setting_values()['snapshot_stale_seconds'],'status':d['status']}
def search(d,q,offset=0):
 n=norm(q); out=[]
 for k,v in d['symbols'].items():
  fields={x:v.get(x) for x in ('isin','symbol','name','company_name','asset_group','sector','industry')}; fields['key']=k
  if not n or any(n in norm(x) for x in fields.values() if x is not None):out.append(fields)
 return {'items':out[offset:offset+setting_values()['search_limit']],'total':len(out),'offset':offset}
def units():
 p=subprocess.run(['/usr/bin/systemctl','show','--no-pager','-p','Id,LoadState,ActiveState,SubState,Result,NRestarts,UnitFileState,NextElapseUSecRealtime,ExecMainStatus',*UNITS,'portfolio-control-center.service','portfolio-control-gateway.service','portfolio-control-broker.service','portfolio-auth-bridge.service','mofid-auth-web.service'],capture_output=True,text=True,timeout=10)
 return [dict(l.split('=',1) for l in b.splitlines() if '=' in l) for b in p.stdout.strip().split('\n\n') if b]
def broker(action,unit):
 if action not in ('start','stop','restart','enable','disable') or unit not in UNITS or (action in ('enable','disable') and not unit.endswith('.timer')):raise ValueError('Invalid action')
 if unit in ('portfolio-wal-keeper.service','mofid-browser.service') and action=='stop':raise ValueError('Stop prohibited for critical service')
 return broker_request({'action':action,'unit':unit})
def browser_call(command):
 if command not in ('auth_status','start_auth','mofid_report','refresh_mofid','market_refresh','refresh_status','login_status','market_status','status'):raise ValueError('Invalid browser command')
 with socket.socket(socket.AF_UNIX) as s:
  s.settimeout(100);s.connect(BROWSER_SOCKET);s.sendall((command+'\n').encode());raw=s.makefile('rb').readline(4*1024*1024+1)
  if len(raw)>4*1024*1024:raise ValueError('Response too large')
  d=json.loads(raw)
  if not isinstance(d,dict):raise ValueError('Browser response')
  if command=='mofid_report':return d
  if command=='market_status':
   live=d.get('live_progress',{});return {**{k:d[k] for k in ('status','stage','started_at','completed_at','last_success_at','duration_seconds','batch_analyzed','request_pending') if k in d},'live_progress':{k:v for k,v in live.items() if isinstance(v,(str,int,float,bool)) and k in ('status','observed_at','scope','universe_symbols','history_symbols','standard_analyzed_symbols','extended_processed_symbols','stored_daily_candles','universe_with_history','universe_standard_analyzed','universe_processed','history_coverage_percent','standard_analysis_coverage_percent','processed_coverage_percent','remaining_without_history','remaining_unprocessed','database_size_mb','scan_status','scan_stage')}}
  return {k:d[k] for k in ('status','stage','authenticated','updated_at','completed_at','last_success_at','request_pending','queued','error_type','configured') if k in d}
def machine():
 def num(path):
  try:return int(Path(path).read_text().strip())
  except (OSError,ValueError):return None
 try:
  m={k:int(v.strip().split()[0])*1024 for k,v in (line.split(':',1) for line in Path('/proc/meminfo').read_text().splitlines()) if k in ('MemTotal','MemAvailable')}
  d=shutil.disk_usage('/');return {'cpu_count':os.cpu_count(),'load_average':list(os.getloadavg()),'memory_total_bytes':m.get('MemTotal'),'memory_available_bytes':m.get('MemAvailable'),'disk_total_bytes':d.total,'disk_used_bytes':d.used,'disk_free_bytes':d.free}
 except OSError:return {'status':'UNAVAILABLE'}
def local_probe():
 class NoRedirect(urllib.request.HTTPRedirectHandler):
  def redirect_request(self,*a,**kw):return None
 op=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
 result={}
 for name,url in [('mcp','http://127.0.0.1:8000/mcp'),('tunnel','http://127.0.0.1:8080/health?details=true')]:
  try:
   with op.open(url,timeout=2) as r:
    result[name]={'http':r.status,'reachable':True}
    if name=='tunnel':
     d=json.loads(r.read(65536));cp=d.get('components',{}).get('control-plane',{});dt=cp.get('details',{});result[name].update({'live':d.get('live'),'ready':d.get('ready'),'control_plane_status':cp.get('status'),'control_plane_state':cp.get('state'),'consecutive_failures':dt.get('consecutive_failures'),'last_success':dt.get('last_success')})
  except urllib.error.HTTPError as e:result[name]={'http':e.code,'reachable':True}
  except Exception as e:result[name]={'reachable':False,'error_type':type(e).__name__}
 return result
class H(BaseHTTPRequestHandler):
 server_version='PortfolioControl'
 sys_version=''
 def log_message(self,*a):pass
 def setup(self):
  super().setup();self.request_id=secrets.token_hex(8)
 def ip(self):
  if PROXY and self.client_address[0]=='127.0.0.1':
   try:return str(ipaddress.ip_address(self.headers.get('X-Real-IP','')))
   except ValueError:pass
  return self.client_address[0]
 def problem(self,e,path):
  # Log exception class and location only, never raw request or credentials.
  frames=traceback.extract_tb(e.__traceback__);loc='|'.join(f'{Path(f.filename).name}:{f.lineno}' for f in frames[-4:]);print(json.dumps({'request_id':self.request_id,'route':path[:100],'error_type':type(e).__name__,'location':loc},ensure_ascii=False),flush=True)
  try:
   with db() as c:
    c.execute('INSERT INTO errors VALUES(?,?,?,?,?)',(int(time.time()),self.request_id,path[:100],type(e).__name__,loc));c.execute('DELETE FROM errors WHERE rowid <= (SELECT max(rowid)-5000 FROM errors)')
  except Exception:pass

 def send(self,status,obj,ctype='application/json',headers=()):
  raw=json.dumps(obj,ensure_ascii=False,allow_nan=False).encode() if ctype=='application/json' else obj
  self.send_response(status);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-store');self.send_header('X-Request-ID',self.request_id);self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','DENY');self.send_header('Referrer-Policy','no-referrer');self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
  for k,v in headers:self.send_header(k,v)
  self.end_headers();self.wfile.write(raw)
 def session(self):
  try:
   co=SimpleCookie(self.headers.get('Cookie',''));token=co['cc'].value
   if not re.fullmatch('[a-f0-9]{64}',token):return None
   with db() as c:return c.execute('SELECT s.token,s.csrf,u.name,u.role FROM sessions s JOIN users u ON s.name=u.name WHERE s.token=? AND s.expires>?',(hashlib.sha256(token.encode()).hexdigest(),time.time())).fetchone()
  except (KeyError,ValueError,TypeError):return None
 def fail(self,status=403,msg='Forbidden'):self.send(status,{'error':msg,'request_id':self.request_id})
 def host_ok(self):return self.headers.get('Host','').lower()==HOST.lower()
 def do_GET(self):
  if not self.host_ok():return self.fail()
  path=urlsplit(self.path).path; q=parse_qs(urlsplit(self.path).query)
  if path in ('/','/app.js','/style.css'):
   f,ct={'/':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','application/javascript; charset=utf-8'),'/style.css':('style.css','text/css; charset=utf-8')}[path];return self.send(200,(BASE/f).read_bytes(),ct)
  if path=='/healthz':return self.send(200,{'status':'OK'})
  u=self.session()
  if not u:return self.fail(401,'Login required')
  try:
   if path=='/api/me':return self.send(200,{'name':u['name'],'role':u['role'],'csrf':u['csrf'],'refresh_seconds':setting_values()['refresh_seconds']})
   if path=='/api/live-scanner':
    return self.send(200,browser_call('market_status'))
   if path=='/api/services':
    if u['role'] not in ('admin','operator'):return self.fail()
    return self.send(200,{'units':units(),'probe':local_probe(),'machine':machine()})
   if path in ('/api/portfolio','/api/auth-status'):
    if u['role']!='admin':return self.fail()
    return self.send(200,browser_call('mofid_report') if path=='/api/portfolio' else auth_state())
   if path=='/api/mcp-tools':
    if u['role']!='admin':return self.fail()
    p=subprocess.run(['/usr/local/bin/portfolio','tools'],capture_output=True,timeout=20,check=True)
    if len(p.stdout)>2000000:raise ValueError('Tool list too large')
    return self.send(200,json.loads(p.stdout))
   if path=='/api/settings':
    if u['role']!='admin':return self.fail()
    return self.send(200,{'values':setting_values(),'origin':ORIGIN,'managed_configuration':broker_request({'action':'config_inventory'}),'mcp_endpoint':'http://127.0.0.1:8000/mcp','tunnel_health_endpoint':'http://127.0.0.1:8080/health?details=true','note':'Existing supported tunnel secret variables and Mofid credentials are rotatable. Provider enrollment, SSH keys and TLS origin changes require host/provider workflow. No secret values exposed.'})
   if path=='/api/users':
    if u['role']!='admin':return self.fail()
    with db() as c:return self.send(200,[dict(x) for x in c.execute('SELECT name,role,EXISTS(SELECT 1 FROM user_mfa WHERE user_mfa.name=users.name) AS mfa_enabled FROM users ORDER BY name')])
   if path=='/api/journal-summary':
    if u['role']!='admin':return self.fail()
    unit=q.get('unit',[''])[0]
    if unit not in UNITS:return self.fail(400,'Unknown unit')
    return self.send(200,broker_request({'action':'journal_summary','unit':unit}))
   if path=='/api/errors':
    if u['role']!='admin':return self.fail()
    with db() as c:return self.send(200,[dict(x) for x in c.execute('SELECT * FROM errors ORDER BY rowid DESC LIMIT 200')])
   if path=='/api/audit':
    if u['role']!='admin':return self.fail()
    with db() as c:return self.send(200,[dict(x) for x in c.execute('SELECT * FROM audit ORDER BY rowid DESC LIMIT 100')])
   d=snapshot();m=meta(d)
   if path=='/api/overview':return self.send(200,{'meta':m,'sections':{k:v for k,v in d['sections'].items() if k!='health' or u['role'] in ('admin','operator')},'symbols':len(d['symbols'])})
   if path=='/api/search':
    query=q.get('q',[''])[0][:128];result=search(d,query,max(0,min(100000,int(q.get('offset',['0'])[0]))));result['services']=[x for x in UNITS if norm(query) in norm(x)] if u['role'] in ('admin','operator') and query else []
    return self.send(200,{'meta':m,**result})
   if path=='/api/symbol':
    key=q.get('key',[''])[0];v=d['symbols'].get(key)
    return self.send(200,{'meta':m,'research':v,'operational_trade_levels':d.get('operational_trade_levels',{}).get(key,{})}) if v is not None else self.fail(404,'Unknown symbol')
   return self.fail(404,'Not found')
  except Exception as e:self.problem(e,path if path in ('/api/journal-summary','/api/overview','/api/services','/api/portfolio','/api/auth-status','/api/mcp-tools','/api/settings','/api/search','/api/symbol','/api/live-scanner') else 'get');return self.fail(503,'Data or service unavailable')
 def do_POST(self):
  if not self.host_ok() or self.headers.get('Origin')!=ORIGIN:return self.fail()
  try:
   n=int(self.headers.get('Content-Length','0'))
   if not 0<n<=8192 or self.headers.get('Content-Type','').split(';',1)[0].strip()!='application/json':return self.fail(400,'Invalid body')
   b=json.loads(self.rfile.read(n));path=urlsplit(self.path).path
   if not isinstance(b,dict):return self.fail(400,'Invalid body')
   if path=='/api/login':
    name=b.get('name','');pw=b.get('password','')
    if not isinstance(name,str) or not isinstance(pw,str) or not re.fullmatch(r'[A-Za-z0-9_.-]{3,48}',name) or len(pw)>256:return self.fail(400,'Invalid login')
    now=time.time()
    if not rate('ip:'+self.ip(),12,60) or not rate('account:'+name.casefold(),5,300):return self.fail(429,'Try again later')
    with db() as c:r=c.execute('SELECT * FROM users WHERE name=?',(name,)).fetchone()
    check=digest(pw,r['salt'] if r else '00'*32)
    if not r or not hmac.compare_digest(check,r['digest']) or not authenticate_mfa(name,r['role'],b.get('mfa')):audit(name,'login','','denied');return self.fail(401,'Invalid login or MFA code')
    token=secrets.token_hex(32);csrf=secrets.token_hex(32)
    with db() as c:
     c.execute('DELETE FROM sessions WHERE expires<?',(now,));c.execute('INSERT INTO sessions VALUES(?,?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),name,int(now+8*3600),csrf))
    audit(name,'login','','ok');return self.send(200,{'ok':True},headers=[('Set-Cookie',f"cc={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800{'; Secure' if not TEST else ''}")])
   u=self.session()
   if not u or not hmac.compare_digest(self.headers.get('X-CSRF',''),u['csrf']):return self.fail()
   if path=='/api/logout':
    with db() as c:c.execute('DELETE FROM sessions WHERE token=?',(u['token'],))
    return self.send(200,{'ok':True},headers=[('Set-Cookie','cc=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0'+('; Secure' if not TEST else ''))])
   if path=='/api/password':
    if not reauth(u,b.get('password')):return self.fail()
    rotate_user(u['name'],b.get('new_password'));audit(u['name'],'password_rotate',u['name'],'ok');return self.send(200,{'ok':True})
   if path in ('/api/settings','/api/rotate-user','/api/credentials','/api/otp','/api/tunnel-secret'):
    if u['role']!='admin' or not reauth(u,b.get('password')):return self.fail()
    if path=='/api/settings':
     set_setting(b.get('key'),b.get('value'));audit(u['name'],'setting_update',b['key'],'ok');return self.send(200,{'ok':True})
    if path=='/api/rotate-user':
     seed=rotate_user(b.get('name'),b.get('new_password'),b.get('role'));audit(u['name'],'user_rotate',b['name'],'ok');return self.send(200,{'ok':True,**({'mfa_setup_secret':seed} if seed else {})})
    if path=='/api/otp':
     r=submit_otp(b);audit(u['name'],'mofid_otp','auth',r['status']);return self.send(200,r)
    if path=='/api/tunnel-secret':
     key=b.get('key');secret=b.get('secret')
     if not isinstance(key,str) or not re.fullmatch('[A-Z0-9_]{3,100}',key) or not isinstance(secret,str) or len(secret)>4096:return self.fail(400,'Invalid token')
     audit(u['name'],'tunnel_secret_rotate',key,'requested');r=broker_request({'action':'rotate_tunnel_secret','key':key,'secret':secret});audit(u['name'],'tunnel_secret_rotate',key,str(r.get('status'))[:80]);return self.send(200,r)
    if path=='/api/credentials':
     name=b.get('broker_username');secret=b.get('broker_password')
     if not all(isinstance(x,str) and 1<=len(x)<=256 and not any(ord(ch)<32 for ch in x) for x in (name,secret)):return self.fail(400,'Invalid credential')
     audit(u['name'],'credential_rotate','mofid','requested');r=broker_request({'action':'rotate_credentials','username':name,'password':secret});audit(u['name'],'credential_rotate','mofid',str(r.get('status'))[:80]);return self.send(200,r)
   if path=='/api/users' and u['role']=='admin':
    if not reauth(u,b.get('admin_password')):return self.fail()
    seed=totp_seed() if b.get('mfa_enabled') is True else None;useradd(b.get('name',''),b.get('password',''),b.get('role',''),seed);audit(u['name'],'user_create',b['name'],'ok');return self.send(201,{'ok':True,**({'mfa_setup_secret':seed} if seed else {})})
   if path=='/api/browser' and u['role']=='admin':
    a=b.get('action')
    if a not in ('start_auth','refresh_mofid','market_refresh'):return self.fail(400,'Unknown action')
    if not reauth(u,b.get('password')):return self.fail()
    audit(u['name'],a,'browser','requested');result=browser_call(a);audit(u['name'],a,'browser',str(result.get('status'))[:100]);return self.send(200,result)
   if path=='/api/service' and u['role']=='admin':
    a=b.get('action');unit=b.get('unit')
    if b.get('confirm')!=unit:return self.fail(400,'Confirmation required')
    if not reauth(u,b.get('password')):audit(u['name'],'service_reauth',str(unit)[:100],'denied');return self.fail()
    audit(u['name'],'service_'+str(a)[:20],str(unit)[:100],'requested');result=broker(a,unit);audit(u['name'],'service_'+a,unit,str(result.get('ok')));return self.send(200,result)
   return self.fail()
  except (ValueError,TypeError,sqlite3.IntegrityError) as e:self.problem(e,path if locals().get('path') in ('/api/login','/api/logout','/api/password','/api/settings','/api/users','/api/rotate-user','/api/credentials','/api/otp','/api/tunnel-secret','/api/service','/api/browser') else 'post');return self.fail(400,'Invalid request')
  except Exception as e:self.problem(e,path if locals().get('path') in ('/api/login','/api/logout','/api/password','/api/settings','/api/users','/api/rotate-user','/api/credentials','/api/otp','/api/tunnel-secret','/api/service','/api/browser') else 'post');return self.fail(503,'Operation unavailable')
if __name__=='__main__':
 import sys,getpass
 init()
 if len(sys.argv)>1 and sys.argv[1]=='add-admin':
  p=getpass.getpass('Admin password (4+ characters): ');p2=getpass.getpass('Repeat: ')
  if p!=p2:raise SystemExit('Password mismatch')
  if not 4<=len(p)<=256:raise SystemExit('Password must contain 4 to 256 characters')
  useradd(sys.argv[2],p,'admin')
 else:
  if not TEST and (urlsplit(ORIGIN).scheme!='https' or not HOST):raise SystemExit('HTTPS origin required')
  class BoundedServer(ThreadingHTTPServer):
   daemon_threads=True
   request_queue_size=64
   slots=threading.BoundedSemaphore(24)
   def process_request(self,request,address):
    if not self.slots.acquire(False):self.shutdown_request(request);return
    try:super().process_request(request,address)
    except BaseException:self.slots.release();self.shutdown_request(request);raise
   def process_request_thread(self,request,address):
    try:
     request.settimeout(12)
     if not TEST and not PROXY:request=tls.wrap_socket(request,server_side=True)
     request.settimeout(20);self.finish_request(request,address)
    except (OSError,ValueError):pass
    finally:self.shutdown_request(request);self.slots.release()
  if PROXY and BIND!='127.0.0.1':raise SystemExit('Proxy backend must bind loopback')
  if not TEST and not PROXY:
   tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.minimum_version=ssl.TLSVersion.TLSv1_2
   tls.load_cert_chain(os.environ['CC_TLS_CERT'],os.environ['CC_TLS_KEY'])
  BoundedServer((BIND,PORT),H).serve_forever()
CC_EMBED_0_END
cat > broker.py <<'CC_EMBED_1_END'
"""Privileged, fixed-action broker. Never execute strings supplied by UI."""
import os,pwd,socket,struct,json,subprocess,re,time,tempfile,shutil,sys,stat,urllib.request,shlex,ipaddress,hashlib,ssl
from pathlib import Path
from server import UNITS
P='/run/portfolio-control-broker/control.sock'
CRED=Path('/etc/credstore.encrypted')
DROP=Path('/etc/systemd/system/mofid-browser.service.d/credentials.conf')
BACK=Path('/var/backups/portfolio-control-center')
NAMES=('mofid-username','mofid-password')
TENV=Path('/root/.config/tunnel-client/runtime.env')
TLS=Path('/etc/portfolio-control-center/tls')
SECRET_NAME=re.compile(r'(?:(?:OPENAI|TUNNEL|TUNNEL_CLIENT)_[A-Z0-9_]*(?:TOKEN|API_KEY|SECRET|ACCESS_KEY)|TUNNEL_TOKEN)\Z')
ASSIGN=re.compile(r'^(?:export[ \t]+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$')
def tunnel_inventory():
 try:
  st=TENV.lstat()
  if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o077 or st.st_size>65536:return {},None
  text=TENV.read_text();lines=text.splitlines(keepends=True);keys={}
  for i,l in enumerate(lines):
   m=ASSIGN.fullmatch(l.rstrip('\r\n'))
   if m and SECRET_NAME.fullmatch(m[1]):
    if m[1] in keys:return {},None
    keys[m[1]]=i
  return keys,lines
 except (OSError,ValueError):return {},None
def tunnel_verified():
 try:
  op=urllib.request.build_opener(urllib.request.ProxyHandler({}))
  with op.open('http://127.0.0.1:8080/health?details=true',timeout=3) as r:d=json.loads(r.read(65536))
  cp=d.get('components',{}).get('control-plane',{});details=cp.get('details',{})
  return d.get('live') is True and d.get('ready') is True and str(cp.get('status','')).lower() in ('ok','healthy','pass','ready') and details.get('consecutive_failures')==0
 except Exception:return False
def rotate_tunnel(d):
 key=d.get('key');secret=d.get('secret');keys,lines=tunnel_inventory()
 if key not in keys or not isinstance(secret,str) or not re.fullmatch(r'[A-Za-z0-9._~+/:=@%\-]{8,4096}',secret):return {'ok':False,'status':'UNSUPPORTED_TUNNEL_SECRET'}
 if active('portfolio-tunnel.service')!='active':return {'ok':False,'status':'TUNNEL_NOT_ACTIVE'}
 execstart=system('show','portfolio-tunnel.service','-p','ExecStart','--value').stdout.decode(errors='replace')
 if str(TENV) not in execstart or '/usr/local/bin/tunnel-client' not in execstart:return {'ok':False,'status':'UNSUPPORTED_TUNNEL_CONFIGURATION'}
 backup=Path(tempfile.mkdtemp(prefix='tunnel-',dir=BACK));os.chmod(backup,0o700);old=TENV.read_bytes();atomic(backup/'runtime.env',old)
 i=keys[key];lines[i]=('export ' if lines[i].startswith('export ') else '')+key+'='+shlex.quote(secret)+'\n';candidate=''.join(lines).encode()
 cmd(['/bin/bash','-n'],10,candidate)
 changed=False
 try:
  atomic(TENV,candidate);changed=True;system('restart','portfolio-tunnel.service',timeout=30)
  for _ in range(20):
   if tunnel_verified():return {'ok':True,'status':'TUNNEL_ROTATED_LOCAL_HEALTH_VERIFIED'}
   time.sleep(2)
  raise RuntimeError('tunnel control-plane verification failed')
 except Exception as e:
  if changed:
   try:atomic(TENV,old);system('restart','portfolio-tunnel.service',timeout=30)
   except Exception as rb:return {'ok':False,'status':'ROLLBACK_FAILED_CHECK_SERVER','error_type':type(rb).__name__}
  return {'ok':False,'status':'TUNNEL_ROTATION_ROLLED_BACK','error_type':type(e).__name__}
def config_inventory():
 keys,_=tunnel_inventory()
 return {'ok':True,'tunnel_secret_keys':sorted(keys),'credentials':{n:(CRED/n).is_file() for n in NAMES},'tls_certificate_present':(TLS/'server.crt').is_file(),'tls_key_present':(TLS/'server.key').is_file()}

def cmd(args,timeout=25,data=None):
 return subprocess.run(args,input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,check=True)
def system(*args,timeout=25):return cmd(['/usr/bin/systemctl','--no-ask-password',*args],timeout)
def active(unit):
 return system('show',unit,'-p','ActiveState','--value').stdout.decode().strip()
def atomic(path,data,mode=0o600):
 fd,tmp=tempfile.mkstemp(prefix='.cc-',dir=path.parent)
 try:
  with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
  os.chmod(tmp,mode);os.replace(tmp,path)
 finally:
  if os.path.exists(tmp):os.unlink(tmp)
def rotate(d):
 # Existing browser sessions are not destroyed; changing credentials requires
 # a controlled restart so systemd loads new encrypted credential blobs.
 for u in ('mofid-market.service','mofid-refresh.service'):
  if active(u) not in ('inactive','failed'):return {'ok':False,'status':'BUSY_RETRY_WHEN_IDLE','unit':u}
 vals=[d.get('username'),d.get('password')]
 if not all(isinstance(v,str) and 1<=len(v)<=256 and not any(ord(ch)<32 for ch in v) for v in vals):raise ValueError('credential format')
 if not CRED.is_dir() or not DROP.parent.is_dir():return {'ok':False,'status':'CREDENTIAL_PATH_UNAVAILABLE'}
 paths=[CRED/n for n in NAMES]+[DROP]
 if any(p.is_symlink() or (p.exists() and not p.is_file()) for p in paths):raise ValueError('unsafe credential path')
 timers=[u for u in ('mofid-market.timer','mofid-refresh.timer') if active(u)=='active']
 old_mcp=active('portfolio-mcp.service')=='active'
 old_tunnel=active('portfolio-tunnel.service')=='active'
 old_browser=active('mofid-browser.service')=='active'
 if not old_browser:return {'ok':False,'status':'BROWSER_NOT_ACTIVE'}
 backup=Path(tempfile.mkdtemp(prefix='credential-',dir=BACK));os.chmod(backup,0o700)
 for p in paths:
  if p.exists():shutil.copy2(p,backup/p.name);os.chmod(backup/p.name,0o600)
 changed=False
 try:
  for n,v in zip(NAMES,vals):
   dest=backup/(n+'.new')
   cmd(['/usr/bin/systemd-creds','encrypt','--name='+n,'-',str(dest)],30,v.encode());os.chmod(dest,0o600)
  if timers:system('stop',*timers)
  if any(active(u) not in ('inactive','failed') for u in ('mofid-market.service','mofid-refresh.service')):return {'ok':False,'status':'BUSY_RETRY_WHEN_IDLE'}
  changed=True
  for n in NAMES:atomic(CRED/n,(backup/(n+'.new')).read_bytes())
  atomic(DROP,b'[Service]\nLoadCredentialEncrypted=mofid-username:/etc/credstore.encrypted/mofid-username\nLoadCredentialEncrypted=mofid-password:/etc/credstore.encrypted/mofid-password\n',0o644)
  system('daemon-reload');system('restart','mofid-browser.service',timeout=50)
  if old_mcp:system('restart','portfolio-mcp.service',timeout=50)
  if old_tunnel and active('portfolio-tunnel.service')!='active':system('start','portfolio-tunnel.service',timeout=30)
  if active('mofid-browser.service')!='active' or (old_mcp and active('portfolio-mcp.service')!='active'):raise RuntimeError('service inactive')
  return {'ok':True,'status':'CREDENTIALS_UPDATED_LOGIN_REQUIRED'}
 except Exception as e:
  if changed:
   try:
    for p in paths:
     q=backup/p.name
     if q.exists():atomic(p,q.read_bytes(),0o644 if p==DROP else 0o600)
     else:p.unlink(missing_ok=True)
    system('daemon-reload')
    if old_browser:system('restart','mofid-browser.service',timeout=50)
    else:system('stop','mofid-browser.service')
    if old_mcp:system('restart','portfolio-mcp.service',timeout=50)
    if old_tunnel and active('portfolio-tunnel.service')!='active':system('start','portfolio-tunnel.service',timeout=30)
    return {'ok':False,'status':'ROTATION_ROLLED_BACK','error_type':type(e).__name__}
   except Exception as rb:return {'ok':False,'status':'ROLLBACK_FAILED_CHECK_SERVER','error_type':type(rb).__name__}
  return {'ok':False,'status':'ROTATION_FAILED','error_type':type(e).__name__}
 finally:
  for n in NAMES:(backup/(n+'.new')).unlink(missing_ok=True)
  if timers:
   try:system('start',*timers)
   except Exception:print('DIAGNOSTIC timer restoration failed',flush=True)
def journal_summary(unit):
 if unit not in UNITS:raise ValueError('unknown unit')
 result={'unit':unit,'categories':{},'sampled':0,'raw_messages_exposed':False}
 patterns={'HTTP_401':r'\b401\b|unauthori[sz]ed','HTTP_403':r'\b403\b|forbidden','HTTP_429':r'\b429\b|rate.limit','TIMEOUT':r'timed? ?out|timeout','CONNECTION':r'connection.refused|connection.reset|network.unreachable','DNS':r'name resolution|resolve host|dns failure','AUTH':r'auth.required|otp.required|authentication.failed','DATABASE':r'database is locked|database disk image|sqlite.*error','PROCESS':r'failed with result|main process exited|traceback','REGION':r'unsupported_country_region_territory'}
 try:
  raw=cmd(['/usr/bin/journalctl','--no-pager','-u',unit,'-n','200','-o','json'],15).stdout
  if len(raw)>4000000:return {'ok':False,'status':'JOURNAL_SAMPLE_TOO_LARGE'}
  for line in raw.splitlines():
   try:d=json.loads(line);msg=str(d.get('MESSAGE',''));ts=str(d.get('__REALTIME_TIMESTAMP',''));stamp=int(ts)//1000000 if ts.isdigit() else None
   except (ValueError,TypeError):continue
   result['sampled']+=1
   for name,pattern in patterns.items():
    if re.search(pattern,msg,re.I):
     x=result['categories'].setdefault(name,{'count':0,'last_epoch':None});x['count']+=1;x['last_epoch']=stamp
  return {'ok':True,**result}
 except Exception as e:return {'ok':False,'status':'JOURNAL_UNAVAILABLE','error_type':type(e).__name__}
def handle(d):
 a=d.get('action');u=d.get('unit')
 if a=='rotate_credentials':return rotate(d)
 if a=='config_inventory':return config_inventory()
 if a=='journal_summary':return journal_summary(u)
 if a=='rotate_tunnel_secret':return rotate_tunnel(d)
 if a not in ('start','stop','restart','enable','disable') or u not in UNITS or (a in ('enable','disable') and not u.endswith('.timer')) or (a=='stop' and u in ('portfolio-wal-keeper.service','mofid-browser.service')):raise ValueError('action not allowed')
 if a in ('enable','disable'):system(a,u)
 else:system('--no-block',a,u)
 return {'ok':True,'status':'QUEUED' if a in ('start','stop','restart') else 'CONFIGURED'}
if __name__=='__main__':
 uid=pwd.getpwnam('portfolio-ui').pw_uid;gid=pwd.getpwnam('portfolio-ui').pw_gid
 if os.path.exists(P):os.unlink(P)
 with socket.socket(socket.AF_UNIX) as s:
  s.bind(P);os.chown(P,0,gid);os.chmod(P,0o660);s.listen(4)
  while True:
   c,_=s.accept()
   with c:
    try:
     c.settimeout(5);peer=struct.unpack('3i',c.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]
     if peer!=uid:raise PermissionError()
     raw=c.makefile('rb').readline(8193)
     if not raw or len(raw)>8192:raise ValueError()
     r=handle(json.loads(raw))
    except Exception as e:r={'ok':False,'status':'REJECTED','error_type':type(e).__name__};print('BROKER:',type(e).__name__,flush=True)
    try:c.sendall(json.dumps(r).encode()+b'\n')
    except OSError:pass
CC_EMBED_1_END
cat > bridge.py <<'CC_EMBED_2_END'
"""Private OTP adapter: retains existing AuthIPCHandler UID contract."""
import json, os, pwd, grp, socket, struct
from pathlib import Path
P='/run/portfolio-auth-bridge/bridge.sock'
uid=pwd.getpwnam('portfolio-ui').pw_uid
with socket.socket(socket.AF_UNIX) as server:
    if os.path.exists(P): os.unlink(P)
    server.bind(P);os.chmod(P,0o660);server.listen(8)
    while True:
        c,_=server.accept()
        with c:
            try:
                c.settimeout(8)
                if struct.unpack('3i',c.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]!=uid: raise PermissionError()
                raw=c.makefile('rb').readline(2049)
                if not raw or len(raw)>2048: raise ValueError()
                d=json.loads(raw); a=d.get('action')
                if a=='status': d={'action':'status'}
                elif a=='submit':
                    if not isinstance(d.get('token'),str) or not 1<=len(d['token'])<=128 or not isinstance(d.get('otp'),str) or not d['otp'].isascii() or not d['otp'].isdigit() or not 4<=len(d['otp'])<=8: raise ValueError()
                    d={k:d[k] for k in ('action','token','otp')}
                else: raise ValueError()
                with socket.socket(socket.AF_UNIX) as upstream:
                    upstream.settimeout(5);upstream.connect('/run/mofid-auth/auth.sock');upstream.sendall(json.dumps(d).encode()+b'\n');raw=upstream.makefile('rb').readline(8193)
                if not raw or len(raw)>8192:raise ValueError()
                r=json.loads(raw);out={'status':str(r.get('status','UNKNOWN'))[:80]}
                if a=='status' and out['status']=='OTP_REQUIRED' and isinstance(r.get('form_token'),str):out['form_token']=r['form_token']
            except Exception as exc: out={'status':'AUTH_IPC_UNAVAILABLE','error_type':type(exc).__name__}
            try:c.sendall(json.dumps(out).encode()+b'\n')
            except OSError:pass
CC_EMBED_2_END
cat > admin.py <<'CC_EMBED_3_END'
#!/usr/bin/env python3
"""Root-only maintenance: validated HTTPS origin / certificate and recovery."""
import argparse,ipaddress,os,re,ssl,subprocess,tempfile,shutil,json,http.client,socket,time,stat
from pathlib import Path
from urllib.parse import urlsplit
CFG=Path('/etc/portfolio-control-center'); TLS=CFG/'tls'; BACK=Path('/var/backups/portfolio-control-center'); CORE_ENV=Path('/etc/portfolio/auth-url.env'); APP_ENV=CFG/'app.env'
NEW=('portfolio-control-gateway.service','portfolio-control-center.service','portfolio-auth-bridge.service','portfolio-control-broker.service')
def run(*args,timeout=60,check=True):return subprocess.run(args,timeout=timeout,check=check,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
def system(*args,check=True):return run('/usr/bin/systemctl',*args,check=check)
def origin(value):
 u=urlsplit(value.strip()); h=u.hostname or ''
 if u.scheme!='https' or u.port not in (None,443) or u.username or u.password or u.path not in ('','/') or u.query or u.fragment or any(x.isspace() for x in value):raise ValueError('Expected https://hostname or https://IPv4')
 try:
  ip=ipaddress.ip_address(h)
  if ip.version!=4:raise ValueError('IPv4 origin required for this deployment')
  san='IP:'+h
 except ValueError:
  if ':' in h or not re.fullmatch(r'(?=.{1,253}$)[a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?',h) or '..' in h or any(not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?',x) for x in h.split('.')):raise ValueError('Invalid hostname')
  if re.fullmatch(r'[0-9.]+',h):raise ValueError('Invalid IPv4')
  san='DNS:'+h
 return 'https://'+h.lower(),h.lower(),san

def atomic(p,data,mode=0o600):
 p=Path(p);fd,n=tempfile.mkstemp(prefix='.cc-',dir=p.parent)
 try:
  with os.fdopen(fd,'wb') as f:f.write(data if isinstance(data,bytes) else data.encode());f.flush();os.fsync(f.fileno())
  os.chmod(n,mode);os.replace(n,p)
 finally:
  if os.path.exists(n):os.unlink(n)
def cert_files(dest,host,san):
 dest=Path(dest);dest.mkdir(mode=0o700,parents=True,exist_ok=True)
 run('/usr/bin/openssl','req','-x509','-newkey','rsa:3072','-sha256','-nodes','-days',str((__import__('datetime').datetime(9999,12,30,tzinfo=__import__('datetime').timezone.utc)-__import__('datetime').datetime.now(__import__('datetime').timezone.utc)).days),'-subj','/CN='+host,'-addext','subjectAltName='+san,'-addext','basicConstraints=critical,CA:FALSE','-addext','keyUsage=critical,digitalSignature,keyEncipherment','-addext','extendedKeyUsage=serverAuth','-keyout',str(dest/'server.key'),'-out',str(dest/'server.crt'))
 (dest/'server.key').chmod(0o600);(dest/'server.crt').chmod(0o644)

def nginx_conf(host,listen='443',backend='8765',rundir='/run/portfolio-control-gateway',tlsdir=None,worker='www-data'):
 tlsdir=Path(tlsdir or TLS)
 return f'''user {worker};
worker_processes 2;
pid {rundir}/nginx.pid;
error_log stderr warn;
events {{ worker_connections 512; }}
http {{
    server_tokens off;
    access_log off;
    client_body_temp_path {rundir}/client;
    proxy_temp_path {rundir}/proxy;
    scgi_temp_path {rundir}/scgi;
    uwsgi_temp_path {rundir}/uwsgi;
    fastcgi_temp_path {rundir}/fastcgi;
    client_max_body_size 16k;
    client_header_timeout 10s;
    client_body_timeout 15s;
    send_timeout 30s;
    keepalive_timeout 15s;
    limit_req_zone $binary_remote_addr zone=cc_login:10m rate=10r/m;
    limit_conn_zone $binary_remote_addr zone=cc_conn:10m;
    server {{
        listen 0.0.0.0:{listen} ssl default_server;
        server_name {host};
        ssl_certificate {tlsdir}/server.crt;
        ssl_certificate_key {tlsdir}/server.key;
        ssl_protocols TLSv1.2 TLSv1.3;
        ssl_session_cache shared:CCSSL:2m;
        ssl_session_timeout 10m;
        ssl_session_tickets off;
        limit_conn cc_conn 16;
        limit_req_status 429;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-For "";
        proxy_set_header Connection "";
        proxy_connect_timeout 3s;
        proxy_read_timeout 240s;
        proxy_send_timeout 30s;
        location = /api/login {{ limit_req zone=cc_login burst=8 nodelay; proxy_pass http://127.0.0.1:{backend}; }}
        location / {{ proxy_pass http://127.0.0.1:{backend}; }}
    }}
}}
'''
class LocalTLS(http.client.HTTPSConnection):
 def connect(self):self.sock=self._context.wrap_socket(socket.create_connection(('127.0.0.1',self.port),self.timeout),server_hostname=self.host)
def probe(host,cert,port=443):
 context=ssl.create_default_context(cafile=str(cert));c=LocalTLS(host,port,context=context,timeout=5)
 try:
  c.request('GET','/healthz');r=c.getresponse();data=json.loads(r.read());return r.status==200 and data.get('status')=='OK'
 finally:c.close()
def fingerprint():
 print(run('/usr/bin/openssl','x509','-in',str(TLS/'server.crt'),'-noout','-fingerprint','-sha256','-enddate').stdout.strip())
def write_origin(value):
 o,h,s=origin(value);atomic(APP_ENV,'CC_PROXY=1\nCC_BIND=127.0.0.1\nCC_PORT=8765\nCC_ORIGIN='+o+'\n');atomic(CFG/'nginx.conf',nginx_conf(h),0o644);atomic(CFG/'origin',o+'\n',0o644);return o,h,s
def core_url():
 try:
  for l in CORE_ENV.read_text().splitlines():
   if l.startswith('PORTFOLIO_AUTH_URL='):return origin(l.partition('=')[2].strip().strip('"').strip("'"))[0]
 except (OSError,ValueError):pass
 return None
def update_core(o):
 CORE_ENV.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
 old=CORE_ENV.read_text() if CORE_ENV.exists() else '';lines=[l for l in old.splitlines() if not re.match(r'^\s*PORTFOLIO_AUTH_URL\s*=',l)];atomic(CORE_ENV,'\n'.join(lines+['PORTFOLIO_AUTH_URL='+o+'/'])+'\n')
def save(paths,prefix):
 b=Path(tempfile.mkdtemp(prefix=prefix,dir=BACK));b.chmod(0o700)
 for i,p in enumerate(paths):
  if p.is_file():shutil.copy2(p,b/str(i));(b/str(i)).chmod(0o600)
 return b
def restore(paths,b):
 for i,p in enumerate(paths):
  q=b/str(i)
  if q.is_file():atomic(p,q.read_bytes(),0o644 if p.name in ('nginx.conf','origin','server.crt','public.crt') else 0o600)
  else:p.unlink(missing_ok=True)
def wait_probe(h,c):
 for _ in range(20):
  try:
   if probe(h,c):return
  except Exception:pass
  time.sleep(1)
 raise RuntimeError('HTTPS acceptance failed')
def change(new=None):
 old=origin((CFG/'origin').read_text().strip())[0];o,h,s=origin(new or old);paths=[APP_ENV,CFG/'nginx.conf',CFG/'origin',TLS/'server.crt',TLS/'server.key',CFG/'public.crt',CORE_ENV];b=save(paths,'https-');mcp_changed=o!=old and core_url()!=o
 print('Backup:',b,flush=True)
 old_tunnel=system('is-active','--quiet','portfolio-tunnel.service',check=False).returncode==0
 try:
  cert_files(b/'new',h,s)
  for n in ('server.crt','server.key'):atomic(TLS/n,(b/'new'/n).read_bytes(),0o644 if n.endswith('.crt') else 0o600)
  atomic(CFG/'public.crt',(TLS/'server.crt').read_bytes(),0o644)
  if o!=old:write_origin(o)
  run('/usr/sbin/nginx','-t','-c',str(CFG/'nginx.conf'))
  if o!=old:system('restart','portfolio-control-center.service')
  system('reload','portfolio-control-gateway.service');wait_probe(h,TLS/'server.crt')
  if mcp_changed:
   update_core(o);system('restart','portfolio-mcp.service');system('is-active','--quiet','portfolio-mcp.service')
   if old_tunnel and system('is-active','--quiet','portfolio-tunnel.service',check=False).returncode!=0:system('start','portfolio-tunnel.service')
  fingerprint();print('HTTPS_CHANGE: PASS',o)
 except BaseException:
  restore(paths,b)
  system('restart','portfolio-control-center.service',check=False);system('restart','portfolio-control-gateway.service',check=False)
  if mcp_changed:
   system('restart','portfolio-mcp.service',check=False)
   if old_tunnel:system('start','portfolio-tunnel.service',check=False)
  print('HTTPS_CHANGE: ROLLBACK_ATTEMPTED; verify status. Backup:',b);raise
 finally:shutil.rmtree(b/'new',ignore_errors=True)
def status():
 for u in NEW+('mofid-auth-web.service','portfolio-mcp.service','portfolio-tunnel.service','mofid-browser.service'):
  p=system('show',u,'-p','Id,LoadState,ActiveState,SubState,Result,ExecMainStatus,NRestarts',check=False);print(p.stdout.strip())
 print('Origin:',(CFG/'origin').read_text().strip());fingerprint()
 if (CFG/'migration.json').exists():print('Migration backup:',json.loads((CFG/'migration.json').read_text()).get('backup'))
def inventory():
 paths=[APP_ENV,CORE_ENV,Path('/root/.config/tunnel-client/runtime.env')]
 for p in paths:
  try:
   if p.stat().st_size>65536:continue
   names=sorted({m.group(1) for l in p.read_text().splitlines() if (m:=re.match(r'^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=',l))});print(str(p)+': '+', '.join(names))
  except OSError:print(str(p)+': unavailable')
 print('Encrypted broker credentials:', '/etc/credstore.encrypted/mofid-username', '/etc/credstore.encrypted/mofid-password')
def rollback():
 d=json.loads((CFG/'migration.json').read_text());b=Path(d['backup']);print('Restoring previous Auth Web configuration from',b)
 for u in NEW:system('disable','--now',u,check=False)
 if d['core_changed']:
  if (b/'auth-url.env').is_file():atomic(CORE_ENV,(b/'auth-url.env').read_bytes())
  else:CORE_ENV.unlink(missing_ok=True)
  if d['mcp_active']:system('restart','portfolio-mcp.service',check=False)
 if d['old_enabled']:system('enable','mofid-auth-web.service')
 else:system('disable','mofid-auth-web.service',check=False)
 if d['old_active']:system('start','mofid-auth-web.service');system('is-active','--quiet','mofid-auth-web.service')
 print('ROLLBACK: completed; new application files retained for troubleshooting')
def main():
 import sys
 if os.geteuid()!=0:raise SystemExit('Root required')
 p=argparse.ArgumentParser();p.add_argument('action',choices=['status','inventory','rotate-tls','change-origin','rollback']);p.add_argument('url',nargs='?');a=p.parse_args()
 if a.action=='status':status()
 elif a.action=='inventory':inventory()
 else:
  if input('Confirm '+a.action+' (YES): ')!='YES':raise SystemExit('Cancelled')
  if a.action=='rotate-tls':change()
  elif a.action=='change-origin':change(a.url or input('New HTTPS origin: '))
  else:rollback()
if __name__=='__main__':main()
CC_EMBED_3_END
cat > index.html <<'CC_EMBED_4_END'
<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Portfolio Monitor Control Center</title><link rel="stylesheet" href="/style.css"><script defer src="/app.js"></script></head><body><main id="login"><form id="loginform"><h1>Portfolio Monitor</h1><p>Control Center · 3.0 RC</p><input name="name" placeholder="Username" required autocomplete="username"><input name="password" type="password" placeholder="Password" required autocomplete="current-password"><details><summary>Authenticator (optional / اختیاری)</summary><input name="mfa" placeholder="Authenticator code (only if enabled)" inputmode="numeric" autocomplete="one-time-code" maxlength="6"></details><button>ورود امن</button><p id="loginerror" role="alert"></p></form></main><div id="shell" hidden><aside><h2>◈ Portfolio</h2><p>CONTROL CENTER</p><nav id="nav"></nav><button id="language">FA / EN</button><button id="theme">تغییر تم</button><button id="logout">خروج</button></aside><main><header><div><h1 id="title">داشبورد</h1><p id="status">...</p></div><input id="search" placeholder="جست‌وجوی نماد / ISIN / بخش‌ها · Ctrl+K"><span id="identity"></span></header><section id="content"></section></main></div><div id="notices" role="status" aria-live="polite"></div></body></html>
CC_EMBED_4_END
cat > style.css <<'CC_EMBED_5_END'
:root{color-scheme:dark;--bg:#0b1220;--panel:#131e30;--text:#e9f1fb;--muted:#9aadc6;--line:#25354b;--accent:#2dd4bf}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px Tahoma,Arial,sans-serif}body.light{color-scheme:light;--bg:#edf3f8;--panel:#fff;--text:#13263c;--muted:#51647c;--line:#cbd5e1;--accent:#087d70}#shell:not([hidden]){display:grid;grid-template-columns:230px minmax(0,1fr);min-height:100vh}aside{background:var(--panel);border-inline-end:1px solid var(--line);padding:22px;position:sticky;top:0;height:100vh;overflow:auto}aside h2{color:var(--accent)}aside p,header p,small{color:var(--muted)}nav{display:grid;gap:6px;margin:24px 0}button,input,select{font:inherit;color:var(--text);background:var(--panel);border:1px solid var(--line);border-radius:9px;padding:12px}button{cursor:pointer;transition:background .15s,transform .15s}button:hover{border-color:var(--accent);transform:translateY(-1px)}nav button{text-align:start}nav button.active{border-color:var(--accent);color:var(--accent)}main{padding:24px;min-width:0}header{display:flex;align-items:center;gap:20px;flex-wrap:wrap;margin-bottom:24px}header h1{margin:0}header input{flex:1;min-width:200px}#login{min-height:100vh;display:grid;place-items:center}#login[hidden]{display:none}form{display:grid;gap:14px;background:var(--panel);padding:24px;border:1px solid var(--line);border-radius:16px;max-width:480px}#login form{width:min(420px,95vw)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px}.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px;min-width:0;animation:appear .2s ease-out}.card strong{display:block;color:var(--accent);font-size:26px;margin-top:8px;overflow-wrap:anywhere}.card h3{margin-top:0}.row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:9px 0;border-bottom:1px solid var(--line)}.row span{flex:1;overflow-wrap:anywhere}.muted{color:var(--muted)}.danger{color:#f87171}pre{white-space:pre-wrap;overflow-wrap:anywhere;direction:ltr;text-align:left;font:12px monospace}details{margin:10px 0}summary{cursor:pointer}a{color:var(--accent)}meter{width:100%;height:20px;accent-color:var(--accent)}@keyframes appear{from{opacity:.5;transform:translateY(3px)}to{opacity:1;transform:none}}@media(max-width:750px){#shell:not([hidden]){display:block}aside{height:auto;position:static}nav{display:flex;flex-wrap:wrap}main{padding:12px}}@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}

#notices{position:fixed;inset:auto 16px 16px auto;max-width:min(420px,90vw);z-index:5;display:grid;gap:8px}.notice{background:var(--panel);border:1px solid var(--accent);padding:16px;border-radius:12px;box-shadow:0 10px 24px #0004;overflow-wrap:anywhere}.notice.danger{border-color:#f87171}label{display:grid;gap:6px;color:var(--muted)}.unit{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;padding:16px;background:var(--panel);border:1px solid var(--line);border-radius:12px;margin:10px 0}.unit strong{overflow-wrap:anywhere}.unit small{display:block}.actions{display:flex;gap:5px;flex-wrap:wrap}.actions button{padding:7px}.grid{margin:12px 0}.card button{margin-top:12px}.card{transition:box-shadow .25s,border-color .25s}.card:hover{border-color:var(--accent);box-shadow:0 8px 26px #0002}button:disabled{opacity:.5;cursor:wait}button:focus-visible,input:focus-visible{outline:2px solid var(--accent)}form{margin:12px 0}dialog{border:1px solid var(--line);background:var(--panel);color:var(--text);border-radius:14px}dialog::backdrop{background:#0009}#content[aria-busy=true]{opacity:.85}.return-row{display:grid;grid-template-columns:100px 1fr 100px;align-items:center;gap:12px;padding:8px}.return-row meter.negative{accent-color:#f87171}.return-row meter.positive{accent-color:#2dd4bf}
CC_EMBED_5_END
cat > app.js <<'CC_EMBED_6_END'
'use strict';
const $=id=>document.getElementById(id);let me=null,view='overview',data=null,seq=0,searchOffset=0,refreshTimer,lang=localStorage.getItem('cc-lang')||'fa';
const pages={overview:['داشبورد','Overview'],market:['بازار و اسکنر','Market & scanner'],search:['جستجوی بازار','Market explorer'],portfolio:['پرتفوی خصوصی','Private portfolio'],research:['تحلیل تاریخی','Historical research'],fundamental:['تحلیل بنیادی','Fundamentals'],statistical_ranking:['رتبه‌بندی آماری','Statistical ranking'],quality:['کیفیت و اعتبارسنجی','Quality & validation'],universe:['پوشش بازار','Universe coverage'],diagnostics:['خطاهای اسکن','Scanner diagnostics'],services:['زیرساخت و سرویس‌ها','Infrastructure'],mcp_tools:['ابزارهای MCP','MCP tools'],auth:['ورود به مفید','Mofid login'],settings:['تنظیمات','Settings'],users:['کاربران','Users'],audit:['Audit Log','Audit log'],errors:['خطا و عیب‌یابی','Troubleshooting'],account:['حساب کاربری','My account']};
const t=(fa,en)=>lang==='fa'?fa:en; const label=k=>pages[k]?.[lang==='fa'?0:1]||k;
function el(tag,txt,cls){let n=document.createElement(tag);if(txt!==undefined)n.textContent=String(txt);if(cls)n.className=cls;return n}
function add(p,tag,txt,cls){let n=el(tag,txt,cls);p.append(n);return n}
function notice(text,kind='info'){let n=add($('notices'),'div',text,`notice ${kind}`);setTimeout(()=>n.remove(),10000)}
async function api(path,body){let o={credentials:'same-origin',cache:'no-store'};if(body!==undefined)o={...o,method:'POST',headers:{'Content-Type':'application/json','X-CSRF':me?.csrf||''},body:JSON.stringify(body)};let r=await fetch('/api/'+path,o);let d;try{d=await r.json()}catch{throw Error(`HTTP ${r.status}`)}if(!r.ok)throw Error(`${d.error||r.status}${d.request_id?' · ID '+d.request_id:''}`);return d}
function fmt(v){return typeof v==='number'?v.toLocaleString(lang==='fa'?'fa-IR':'en-US',{maximumFractionDigits:2}):v??'—'}
function card(p,k,v,sub){let c=add(p,'div',undefined,'card');add(c,'small',k);add(c,'strong',fmt(v));if(sub)add(c,'p',sub,'muted');return c}
function meter(p,k,value,total){if(!Number.isFinite(value)||!Number.isFinite(total)||total<=0)return;let r=add(p,'div',undefined,'card');add(r,'small',k);add(r,'strong',`${fmt(value)} / ${fmt(total)}`);let m=add(r,'meter');m.max=total;m.value=Math.min(total,Math.max(0,value));add(r,'small',fmt(value/total*100)+'%')}
function tree(p,obj,depth=0){if(obj===null||typeof obj!=='object'){add(p,'span',fmt(obj));return}for(let [k,v] of Object.entries(obj)){if(v!==null&&typeof v==='object'){let d=add(p,'details');add(d,'summary',k+(Array.isArray(v)?` (${v.length})`:''));if(depth<7)tree(d,v,depth+1);else add(d,'pre',JSON.stringify(v,null,2))}else{let r=add(p,'div',undefined,'row');add(r,'span',k,'muted');add(r,'span',fmt(v))}}}
function field(f,name,type='text',placeholder=name,min=0){let l=add(f,'label',placeholder);let i=add(l,'input');i.name=name;i.type=type;i.required=true;i.autocomplete=type==='password'?'new-password':'off';if(min)i.minLength=min;return i}
function select(f,name,values){let l=add(f,'label',name);let s=add(l,'select');s.name=name;for(let v of values){let o=add(s,'option',v);o.value=v}return s}
function button(p,text,fn,cls){let b=add(p,'button',text,cls);b.type='button';b.onclick=async()=>{b.disabled=true;try{await fn()}catch(e){notice(e.message,'danger')}finally{b.disabled=false}};return b}
function reauth(){return new Promise(resolve=>{let d=el('dialog'),f=add(d,'form'),p=field(f,'password','password',t('رمز فعلی پنل','Current panel password'));p.autocomplete='current-password';add(f,'button',t('تأیید','Confirm'));button(f,t('انصراف','Cancel'),()=>finish(null));function finish(v){d.close();d.remove();resolve(v)}d.oncancel=e=>{e.preventDefault();finish(null)};f.onsubmit=e=>{e.preventDefault();finish(p.value)};document.body.append(d);d.showModal();p.focus()})}
function setupMFA(seed){if(!seed)return;let d=el('dialog'),f=add(d,'form');add(f,'h3','Authenticator enrollment');add(f,'p',t('کلید یک‌بار نمایش داده می‌شود. آن را به شکل امن به کاربر بدهید.','This key is shown once. Provide it securely to the user.'));add(f,'code',seed);let b=add(f,'button',t('بستن','Close'));f.onsubmit=e=>{e.preventDefault();d.close();d.remove()};document.body.append(d);d.showModal()}
async function perform(path,body){let password=await reauth();if(!password)return null;let r=await api(path,{...body,password});notice(r.status||t('عملیات انجام شد','Operation completed'),r.ok===false?'danger':'info');if(r.mfa_setup_secret)setupMFA(r.mfa_setup_secret);return r}
function action(root,text,action){button(root,text,async()=>{if(!confirm(text+'?'))return;await perform('browser',{action});await render()})}
function navigate(v){view=v;document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('active',b.dataset.view===v));render()}
function allowed(k){if(['services'].includes(k))return ['admin','operator'].includes(me.role);if(['auth','users','audit','errors','portfolio','mcp_tools','settings'].includes(k))return me.role==='admin';return true}
function nav(){let n=$('nav');n.replaceChildren();for(let k of Object.keys(pages)){if(!allowed(k))continue;let b=add(n,'button',label(k));b.dataset.view=k;b.onclick=()=>navigate(k)}}
function progress(p,m){let g=add(p,'div',undefined,'grid');card(g,t('نمادها','Symbols'),m.universe_symbols);meter(g,t('تاریخچه آماده','History ready'),m.history_ready??m.universe_with_history,m.universe_symbols);meter(g,t('تحلیل استاندارد','Standard analysis'),m.standard_analyzed??m.universe_standard_analyzed,m.universe_symbols);meter(g,t('داده بنیادی معتبر','Valid financial data'),m.financial_valid,m.universe_symbols);card(g,t('کندل ذخیره شده','Stored candles'),m.stored_adjusted_candles??m.stored_daily_candles);if(m.universe_processed!==undefined)meter(g,t('نمادهای پردازش شده','Processed symbols'),m.universe_processed,m.universe_symbols)}
function output(p,d){let b=add(p,'details');add(b,'summary',t('تمام جزئیات و داده‌های منبع','All source details'));tree(b,d)}
function formAction(p,title,fields,path,prepare,after){let f=add(p,'form');add(f,'h3',title);for(let args of fields)field(f,...args);add(f,'button',t('ذخیره / اجرا','Save / run'));f.onsubmit=async e=>{e.preventDefault();let b=f.querySelector('button');b.disabled=true;try{let d=Object.fromEntries(new FormData(f));let r=await perform(path,prepare?prepare(d):d);if(r){f.reset();if(after)await after(r)}}catch(e){notice(e.message,'danger')}finally{b.disabled=false}};return f}
function symbolView(p,s){add(p,'h2',s.research.symbol||s.research.isin||'Symbol');add(p,'p',s.meta.generated_at+(s.meta.stale?' · STALE':''),'muted');let r=s.research;let g=add(p,'div',undefined,'grid');for(let k of ['isin','asset_group','sector','latest_price','last_price','trade_date','market_price_irr'])if(r[k]!=null)card(g,k,r[k]);let windows=r.research?.return_statistics?.windows;if(windows){add(p,'h3',t('بازده تاریخی تعدیل‌شده','Adjusted historical returns'));let list=add(p,'div',undefined,'returns');let rows=Object.entries(windows).filter(([k,v])=>Number.isFinite(v.cumulative_return_percent));let scale=Math.max(1,...rows.map(([k,v])=>Math.abs(v.cumulative_return_percent)));for(let [k,v] of rows){let x=add(list,'div',undefined,'return-row');add(x,'span',k==='all'?t('تمام تاریخچه','All history'):k+'d');let m=add(x,'meter',undefined,v.cumulative_return_percent<0?'negative':'positive');m.max=scale;m.value=Math.abs(v.cumulative_return_percent);add(x,'strong',fmt(v.cumulative_return_percent)+'%')}add(p,'p',t('بازده گذشته تضمین آینده نیست.','Historical returns do not guarantee future results.'),'muted')}output(p,s)}
async function render(){let id=++seq,c=$('content');$('title').textContent=label(view);c.setAttribute('aria-busy','true');let root=el('div');try{
 if(view==='services'){let d=await api('services');let g=add(root,'div',undefined,'grid');for(let [k,v] of Object.entries(d.probe))card(g,k,v.reachable?'HTTP '+v.http:'Offline',k==='tunnel'?`live=${v.live} · ready=${v.ready} · ${v.control_plane_status??'unknown'}`:t('پروب محلی، نه اتصال خارجی','Local probe, not external connectivity'));let m=d.machine||{};if(m.memory_total_bytes)meter(g,'RAM',m.memory_total_bytes-m.memory_available_bytes,m.memory_total_bytes);if(m.disk_total_bytes)meter(g,'Disk',m.disk_used_bytes,m.disk_total_bytes);card(g,'CPU cores',m.cpu_count);output(root,d.probe);for(let u of d.units){let r=add(root,'div',undefined,'unit');let info=add(r,'div');add(info,'strong',u.Id);add(info,'p',`${u.ActiveState} / ${u.SubState} · ${u.Result??''} · ${u.UnitFileState??''}`,'muted');if(u.NextElapseUSecRealtime)add(info,'small',u.NextElapseUSecRealtime);let a=add(r,'div',undefined,'actions');if(me.role==='admin'&&u.LoadState==='loaded'&&!['portfolio-control-center.service','portfolio-control-gateway.service','portfolio-control-broker.service','portfolio-auth-bridge.service','mofid-auth-web.service'].includes(u.Id))for(let cmd of (u.Id.endsWith('.timer')?['start','stop','restart','enable','disable']:['start','stop','restart'])){if(cmd==='stop'&&['portfolio-wal-keeper.service','mofid-browser.service'].includes(u.Id))continue;button(a,cmd,async()=>{if(!confirm(`${cmd} ${u.Id}?`))return;await perform('service',{action:cmd,unit:u.Id,confirm:u.Id});render()})}if(me.role==='admin'&&!['portfolio-control-center.service','portfolio-control-gateway.service','portfolio-control-broker.service','portfolio-auth-bridge.service','mofid-auth-web.service'].includes(u.Id)){button(a,t('تحلیل خطا','Log summary'),async()=>{let z=await api('journal-summary?unit='+encodeURIComponent(u.Id));output(r,z)})}}}
 else if(view==='portfolio'){add(root,'h2',t('گزارش ذخیره‌شده مفید','Cached Mofid report'));add(root,'p',t('این حساب مشترک مدیریتی است؛ قیمت زنده تأیید نشده است.','This is the administrative broker account; live prices are not verified.'),'muted');action(root,t('درخواست به‌روزرسانی','Request refresh'),'refresh_mofid');let d=await api('portfolio');let g=add(root,'div',undefined,'grid');for(let [k,v] of Object.entries(d))if(typeof v==='number'||k==='status')card(g,k,v);output(root,d)}
 else if(view==='mcp_tools'){let d=await api('mcp-tools');card(root,t('ابزارهای ثبت‌شده','Registered tools'),d.count);for(let x of d.tools||[]){let z=add(root,'details');add(z,'summary',x.name);tree(z,x)}}
 else if(view==='auth'){add(root,'h2',t('مرکز ورود مفید','Mofid authentication center'));add(root,'p',t('موتور اصلی مفید حفظ شده است. رمز و OTP در لاگ ذخیره نمی‌شوند.','The existing authentication engine is retained. Passwords and OTPs are not logged.'));action(root,t('شروع ورود / اتصال مجدد','Start authentication / reconnect'),'start_auth');button(root,t('بررسی وضعیت','Check status'),()=>render());try{let d=await api('auth-status');card(root,'Authentication',d.status);if(d.status==='OTP_REQUIRED'&&d.challenge){formAction(root,t('تأیید کد پیامک','Confirm SMS code'),[['otp','password',t('کد OTP','OTP code')]],'otp',x=>({...x,challenge:d.challenge}),()=>render())}else if(d.status==='CREDENTIALS_UNAVAILABLE'){button(root,t('تنظیم رمز مفید','Configure broker credentials'),()=>navigate('settings'))}}catch(e){add(root,'p',e.message,'danger')}}
 else if(view==='users'){let users=await api('users');for(let u of users){let r=add(root,'div',undefined,'row');add(r,'span',u.name);add(r,'span',u.role+(u.mfa_enabled?' · MFA':''));button(r,t('تغییر رمز/نقش','Rotate password/role'),()=>{let f=add(root,'form');add(f,'h3',u.name);field(f,'new_password','password',t('رمز جدید','New password'),4);select(f,'role',['viewer','analyst','operator','admin']).value=u.role;add(f,'button',t('ذخیره','Save'));f.onsubmit=async e=>{e.preventDefault();try{await perform('rotate-user',{name:u.name,...Object.fromEntries(new FormData(f))});if(u.name===me.name)location.reload();else render()}catch(e){notice(e.message,'danger')}}})}let f=add(root,'form');add(f,'h3',t('کاربر جدید','New user'));field(f,'name');field(f,'password','password',t('رمز جدید','New password'),4);select(f,'role',['viewer','analyst','operator','admin']);let mf=add(f,'label',t('ورود دومرحله‌ای (اختیاری)','Two-factor authentication (optional)'));let mc=add(mf,'input');mc.type='checkbox';add(f,'button',t('ساخت کاربر','Create user'));f.onsubmit=async e=>{e.preventDefault();let password=await reauth();if(!password)return;try{let r=await api('users',{...Object.fromEntries(new FormData(f)),admin_password:password,mfa_enabled:mc.checked});if(r.mfa_setup_secret)setupMFA(r.mfa_setup_secret);f.reset();render()}catch(e){notice(e.message,'danger')}}}
 else if(view==='settings'){let d=await api('settings');output(root,d);for(let [k,v] of Object.entries(d.values)){let f=add(root,'form');add(f,'h3',k);let i=field(f,'value','number');i.value=v;add(f,'button',t('ذخیره','Save'));f.onsubmit=async e=>{e.preventDefault();try{await perform('settings',{key:k,value:Number(i.value)});render()}catch(e){notice(e.message,'danger')}}}formAction(root,t('تعویض اطلاعات ورود مفید','Rotate Mofid credentials'),[['broker_username','text','Mofid username'],['broker_password','password','Mofid password']],'credentials',null,()=>render());let keys=d.managed_configuration?.tunnel_secret_keys||[];if(keys.length){let f=add(root,'form');add(f,'h3',t('تعویض Token تونل','Rotate tunnel token'));select(f,'key',keys);field(f,'secret','password',t('Token جدید','New token'));add(f,'button',t('اعتبارسنجی و تعویض','Validate and rotate'));f.onsubmit=async e=>{e.preventDefault();try{await perform('tunnel-secret',Object.fromEntries(new FormData(f)));f.reset()}catch(e){notice(e.message,'danger')}}}add(root,'p',t('تغییر گواهی، آدرس عمومی، کلید SSH و ثبت مجدد Tunnel از عملیات امن مدیریتی میزبان است.','TLS certificate, public origin, SSH keys and tunnel enrollment are controlled host operations.'),'muted')}
 else if(view==='account'){formAction(root,t('تغییر رمز پنل','Change panel password'),[['new_password','password',t('رمز جدید','New password'),4]],'password',null,()=>location.reload())}
 else if(view==='audit'||view==='errors'){let d=await api(view);button(root,t('دانلود JSON','Download JSON'),()=>{let url=URL.createObjectURL(new Blob([JSON.stringify(d,null,2)],{type:'application/json'}));let a=el('a');a.href=url;a.download=view+'.json';a.click();URL.revokeObjectURL(url)});for(let x of d){let r=add(root,'div',undefined,'unit');let g=add(r,'div');add(g,'strong',new Date(x.at*1000).toLocaleString());tree(g,x)}}
 else if(view==='search'){let q=$('search').value,n=q.toLowerCase();for(let b of $('nav').children)if(b.textContent.includes(q)||b.dataset.view.includes(n)){button(root,b.textContent,()=>navigate(b.dataset.view))}let d=await api('search?q='+encodeURIComponent(q)+'&offset='+searchOffset);add(root,'p',`${fmt(d.total)} ${t('نماد','symbols')}`);for(let service of d.services||[]){button(root,service,()=>navigate('services'))}for(let s of d.items){let r=add(root,'div',undefined,'unit');let g=add(r,'div');add(g,'strong',s.symbol||s.key);add(g,'small',`${s.name||s.company_name||''} · ${s.isin||s.key}`);button(r,t('جزئیات','Details'),async()=>{let x=await api('symbol?key='+encodeURIComponent(s.key));c.replaceChildren();symbolView(c,x)})}if(searchOffset>0)button(root,t('قبلی','Previous'),()=>{searchOffset=Math.max(0,searchOffset-(d.items.length||100));render()});if(searchOffset+d.items.length<d.total)button(root,t('بعدی','Next'),()=>{searchOffset+=d.items.length;render()})}
 else {data=await api('overview');$('status').textContent=`${data.meta.status} · ${data.meta.stale?'STALE':'SNAPSHOT'} · ${data.meta.generated_at} · ${data.meta.age}s`;if(view==='overview'){progress(root,data.sections.market||{});let g=add(root,'div',undefined,'grid');for(let [k,v] of Object.entries(data.sections)){let x=card(g,label(k),v.status||'—');button(x,t('جزئیات','Details'),()=>{if(pages[k])navigate(k);else{c.replaceChildren();tree(c,v)}})}}else if(view==='market'){progress(root,data.sections.market||{});if(me.role==='admin')action(root,t('درخواست اسکن بازار','Request market scan'),'market_refresh');try{let d=await api('live-scanner');add(root,'h2',t('وضعیت زنده اسکنر','Live scanner'));progress(root,d.live_progress||{});output(root,d)}catch(e){add(root,'p',e.message,'danger')}output(root,data.sections.market||{})}else{output(root,data.sections[view]||{});if(root.firstChild?.tagName==='DETAILS')root.firstChild.open=true}}
 if(id===seq)c.replaceChildren(root)
 }catch(e){if(id===seq){c.replaceChildren();add(c,'p',e.message,'danger');button(c,t('تلاش مجدد','Retry'),()=>render())}}finally{if(id===seq)c.setAttribute('aria-busy','false')}}
function setLanguage(){document.documentElement.lang=lang;document.documentElement.dir=lang==='fa'?'rtl':'ltr';localStorage.setItem('cc-lang',lang);$('search').placeholder=t('جستجوی نماد، ISIN، بخش‌ها · Ctrl+K','Search symbols, ISIN, modules · Ctrl+K');$('logout').textContent=t('خروج','Logout');$('theme').textContent=t('تم','Theme');if(me){nav();render()}}
async function enter(){try{me=await api('me');$('login').hidden=true;$('shell').hidden=false;$('identity').textContent=me.name+' · '+me.role;setLanguage();navigate('overview');clearInterval(refreshTimer);refreshTimer=setInterval(()=>{if(me&&['overview','market'].includes(view)&&!document.querySelector('dialog[open]'))render()},1000*(me.refresh_seconds||15))}catch{me=null;$('login').hidden=false;$('shell').hidden=true}}
$('loginform').onsubmit=async e=>{e.preventDefault();try{await api('login',Object.fromEntries(new FormData(e.target)));e.target.reset();enter()}catch(e){$('loginerror').textContent=e.message}};
$('logout').onclick=async()=>{try{await api('logout',{})}finally{location.reload()}};
$('theme').onclick=()=>{document.body.classList.toggle('light');localStorage.setItem('cc-theme',document.body.classList.contains('light')?'light':'dark')};if(localStorage.getItem('cc-theme')==='light')document.body.classList.add('light');$('language').onclick=()=>{lang=lang==='fa'?'en':'fa';setLanguage()};
let timer;$('search').oninput=()=>{clearTimeout(timer);searchOffset=0;timer=setTimeout(()=>navigate('search'),250)};document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();$('search').focus()}});setLanguage();enter();
CC_EMBED_6_END
cat > test.py <<'CC_EMBED_7_END'
"""Synthetic, isolated integration tests. No connection to the real broker."""
import os,tempfile,subprocess,sys,time,json,urllib.request,urllib.error,http.cookiejar,socket,socketserver,threading,ssl,shutil,hashlib,stat
from pathlib import Path
BASE=Path(__file__).parent
class Mock(socketserver.StreamRequestHandler):
 def handle(self):
  raw=self.rfile.readline(8192);d=json.loads(raw);a=d.get('action')
  if a=='status':r={'status':'OTP_REQUIRED','form_token':'synthetic-challenge'}
  elif a=='submit':r={'status':'ACCEPTED' if d.get('token')=='synthetic-challenge' and d.get('otp')=='123456' else 'INVALID'}
  elif a=='config_inventory':r={'ok':True,'tunnel_secret_keys':['TUNNEL_TOKEN'],'credentials':{}}
  else:r={'ok':False,'status':'REJECTED'}
  self.wfile.write(json.dumps(r).encode()+b'\n')
def freeport():
 with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]
with tempfile.TemporaryDirectory() as td:
 p=Path(td);port=freeport();origin=f'http://127.0.0.1:{port}';key=p/'mfa.key';key.write_bytes(os.urandom(32));key.chmod(0o600)
 env=dict(os.environ,CC_DB=str(p/'users.db'),CC_SNAPSHOT=str(p/'latest.json'),CC_PORT=str(port),CC_TEST_MODE='1',CC_PROXY='0',CC_ORIGIN=origin,CC_BIND='127.0.0.1',CC_MFA_KEY=str(key),CC_AUTH_SOCKET=str(p/'auth.sock'),CC_BROKER_SOCKET=str(p/'broker.sock'),CC_BROWSER_SOCKET=str(p/'missing.sock'))
 os.environ.update({k:v for k,v in env.items() if k.startswith('CC_')});import server,broker,admin
 server.init();pw='test-password-1234';seed=server.totp_seed();seed2=server.totp_seed();server.useradd('admin',pw,'admin',seed);server.useradd('browseradmin',pw,'admin',seed2);server.useradd('viewer',pw,'viewer')
 assert server.check_totp(seed,server.totp(seed,100),now=3000)==100
 assert server.check_totp(seed,server.totp(seed,100),last=100,now=3000) is None
 with server.db() as c:assert seed.encode() not in c.execute('SELECT encrypted FROM user_mfa WHERE name=?',('admin',)).fetchone()[0]
 server.useradd('simpleadmin','a1B2','admin')
 assert server.authenticate_mfa('simpleadmin','admin',None)
 print('TOTP_ENCRYPTION_REPLAY: PASS')
 snap=p/'latest.json';snap.write_text(json.dumps({'version':'1.31.0','generated_epoch':time.time(),'generated_at':'TEST','status':'OK','sections':{'market':{'status':'OK','universe_symbols':2,'history_ready':1,'stored_adjusted_candles':120},'health':{'status':'OK'}},'symbols':{'IRTEST':{'symbol':'كيان','isin':'IRTEST'},'IRTEST2':{'symbol':'نمونه','isin':'IRTEST2'}},'operational_trade_levels':{}}))
 servers=[socketserver.UnixStreamServer(str(p/n),Mock) for n in ('auth.sock','broker.sock')]
 for sv in servers:threading.Thread(target=sv.serve_forever,daemon=True).start()
 proc=subprocess.Popen([sys.executable,str(BASE/'server.py')],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
 def opener():return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
 op=opener()
 def req(path,body=None,csrf='',base=origin,expected=200,host=None,client=None,source_origin=None):
  hdr={'Origin':source_origin or base,'X-CSRF':csrf};raw=None
  if host:hdr['Host']=host
  if body is not None:hdr['Content-Type']='application/json';raw=json.dumps(body).encode()
  try:
   with (client or op).open(urllib.request.Request(base+path,data=raw,headers=hdr),timeout=10) as r:code=r.status;d=json.loads(r.read())
  except urllib.error.HTTPError as e:code=e.code;d=json.loads(e.read())
  assert code==expected,(path,code,expected,d);return d
 try:
  for i in range(50):
   try:req('/healthz');break
   except OSError:time.sleep(.1)
  else:raise AssertionError('server not ready')
  req('/healthz',host='bad.invalid',expected=403)
  req('/api/overview',expected=401);req('/api/login',{'name':'admin','password':pw},source_origin='https://invalid.example',expected=403)
  req('/api/login',{'name':'admin','password':pw},expected=401)
  cl=opener();req('/api/login',{'name':'simpleadmin','password':'a1B2'},client=cl);simple=req('/api/me',client=cl);assert simple['role']=='admin';req('/api/password',{'password':'a1B2','new_password':'B2c3'},simple['csrf'],client=cl);req('/api/me',expected=401,client=cl);req('/api/login',{'name':'simpleadmin','password':'B2c3'},client=cl);assert req('/api/me',client=cl)['role']=='admin';print('PASSWORD_ONLY_ADMIN_4_CHAR_ROTATION: PASS')
  req('/api/login',{'name':'viewer','password':pw});v=req('/api/me');assert v['role']=='viewer';assert 'health' not in req('/api/overview')['sections'];assert req('/api/search?q=%DA%A9%DB%8C%D8%A7%D9%86')['items'][0]['key']=='IRTEST';assert req('/api/search')['total']==2
  for path in ('services','users','portfolio','auth-status','mcp-tools','settings','errors','audit'):req('/api/'+path,expected=403)
  req('/api/browser',{'action':'start_auth','password':pw},v['csrf'],expected=403);req('/api/service',{'action':'restart','unit':'portfolio-mcp.service'},v['csrf'],expected=403);req('/api/logout',{},v['csrf']);req('/api/me',expected=401)
  code=server.totp(seed,int(time.time()//30));req('/api/login',{'name':'admin','password':pw,'mfa':code});a=req('/api/me');csrf=a['csrf'];req('/api/login',{'name':'admin','password':pw,'mfa':code},expected=401,client=opener())
  req('/api/users',{'name':'analyst','password':pw,'role':'analyst'},expected=403);req('/api/users',{'name':'analyst','password':pw,'role':'analyst'},csrf,expected=403);req('/api/users',{'name':'analyst','password':pw,'role':'analyst','admin_password':pw},csrf,expected=201)
  req('/api/users',{'name':'simpleoperator','password':'a1B2','role':'operator','admin_password':pw},csrf,expected=201);cl=opener();req('/api/login',{'name':'simpleoperator','password':'a1B2'},client=cl);assert req('/api/me',client=cl)['role']=='operator'
  req('/api/service',{'unit':'bad.service','action':'restart','confirm':'bad.service','password':pw},csrf,expected=400)
  assert req('/api/symbol?key=IRTEST')['research']['isin']=='IRTEST';assert req('/api/settings')['managed_configuration']['tunnel_secret_keys']==['TUNNEL_TOKEN']
  req('/api/settings',{'key':'refresh_seconds','value':30,'password':pw},csrf);assert req('/api/settings')['values']['refresh_seconds']==30
  state=req('/api/auth-status');assert state['status']=='OTP_REQUIRED' and state['challenge']!= 'synthetic-challenge' and 'form_token' not in state
  req('/api/otp',{'otp':'123456','challenge':'expired','password':pw},csrf,expected=400)
  assert req('/api/otp',{'otp':'123456','challenge':state['challenge'],'password':pw},csrf)['status']=='ACCEPTED'
  req('/api/live-scanner',expected=503);snap.rename(p/'hold');err=req('/api/overview',expected=503);assert err['request_id'];(p/'hold').rename(snap);assert any(x['request_id']==err['request_id'] for x in req('/api/errors'));assert req('/api/audit')
  print('HTTP_RBAC_CSRF_SEARCH_SETTINGS_OTP_DIAGNOSTICS: PASS')
  for bad in ({'action':'shell','unit':'bad'},{'action':'restart','unit':'../../etc/passwd'},{'action':'disable','unit':'portfolio-mcp.service'}):
   try:broker.handle(bad)
   except ValueError:pass
   else:raise AssertionError('broker failed to reject '+str(bad))
  assert broker.handle({'action':'rotate_tunnel_secret','key':'PATH','secret':'evil'})['ok'] is False
  print('BROKER_ALLOWLIST: PASS')
  assert admin.origin('https://127.0.0.1/')[0]=='https://127.0.0.1';assert admin.origin('https://example.test')[2]=='DNS:example.test'
  for bad in ('http://a','https://a;foo','https://user:a@example.com','https://example.com:444','https://a/abc','https://999.999.999.999','https://a\n.example'):
   try:admin.origin(bad)
   except ValueError:pass
   else:raise AssertionError('origin validation '+bad)
  print('ORIGIN_VALIDATION: PASS')
  if os.environ.get('CC_BROWSER_TEST')=='1':
   from playwright.sync_api import sync_playwright
   with sync_playwright() as playwright:
    browser=playwright.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);page=browser.new_page(viewport={'width':1280,'height':900});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.goto(origin);page.locator('input[name=name]').fill('browseradmin');page.locator('input[name=password]').fill(pw);page.locator('details summary').click();page.locator('input[name=mfa]').fill(server.totp(seed2,int(time.time()//30)));page.locator('#loginform button').click();page.locator('#shell').wait_for(state='visible');page.locator('#content .card').first.wait_for();page.locator('#search').fill('کیان');page.get_by_text('كيان',exact=True).wait_for();page.locator('nav button[data-view=auth]').click();page.get_by_text('OTP_REQUIRED',exact=True).wait_for();page.locator('nav button[data-view=settings]').click();page.get_by_text('refresh_seconds',exact=True).first.wait_for();page.locator('#language').click();assert page.locator('html').get_attribute('dir')=='ltr';page.locator('nav button[data-view=overview]').click();page.locator('#content .card').first.wait_for();page.locator('#theme').click();assert page.locator('body').get_attribute('class')=='light';page.locator('#theme').click();page.screenshot(path=os.environ.get('CC_SCREENSHOT','/tmp/cc-browser-test.png'));assert not errors,errors;browser.close()
   print('CHROMIUM_UI_SEARCH_AUTH_SETTINGS_RTL_THEME: PASS')
  if os.environ.get('CC_NGINX_TEST')=='1':
   assert shutil.which('nginx');p.chmod(0o755);tls=p/'tls';admin.cert_files(tls,'localhost','DNS:localhost');assert '9999' in subprocess.check_output(['openssl','x509','-in',str(tls/'server.crt'),'-noout','-enddate'],text=True);print('TLS_MAX_CALENDAR_VALIDITY: PASS');httpport=freeport();httpsport=freeport();run=p/'nginx-run';run.mkdir();cfg=p/'nginx.conf';cfg.write_text(admin.nginx_conf('localhost',str(httpsport),str(httpport),str(run),str(tls),worker='www-data'))
   tls_origin=f'https://localhost:{httpsport}';env2=dict(env,CC_PROXY='1',CC_TEST_MODE='0',CC_PORT=str(httpport),CC_ORIGIN=tls_origin)
   pp=subprocess.Popen([sys.executable,str(BASE/'server.py')],env=env2,stdout=subprocess.PIPE,stderr=subprocess.STDOUT);ng=None
   try:
    subprocess.run(['nginx','-t','-c',str(cfg)],check=True,capture_output=True);ng=subprocess.Popen(['nginx','-c',str(cfg),'-g','daemon off;'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    for _ in range(30):
     try:
      if admin.probe('localhost',tls/'server.crt',httpsport):break
     except Exception:time.sleep(.2)
    else:raise AssertionError('TLS reverse proxy unavailable')
    context=ssl.create_default_context(cafile=str(tls/'server.crt'));cj=http.cookiejar.CookieJar();cl=urllib.request.build_opener(urllib.request.HTTPSHandler(context=context),urllib.request.HTTPCookieProcessor(cj));req('/api/login',{'name':'viewer','password':pw},base=tls_origin,client=cl);assert any(c.secure and c.has_nonstandard_attr('HttpOnly') for c in cj);assert req('/api/me',base=tls_origin,client=cl)['role']=='viewer';req('/healthz',base=tls_origin,client=cl,host='evil.invalid',expected=403)
    print('NGINX_TLS_SELF_SIGNED_SECURE_COOKIE: PASS')
   finally:
    if ng:ng.terminate();ng.wait(timeout=10)
    pp.terminate();pp.wait(timeout=5)
 finally:
  proc.terminate();out=proc.communicate(timeout=10)[0].decode(errors='replace');assert pw not in out and seed not in out and 'synthetic-challenge' not in out
  for sv in servers:sv.shutdown();sv.server_close()
 print('SELF_TEST: PASS')
CC_EMBED_7_END
if [[ ${1:-} == --extract ]]; then
 [[ $# -eq 2 ]] || { echo 'Usage: --extract DIRECTORY'; exit 2; }
 dest=$2
 [[ $dest == /* && ! -e $dest ]] || { echo 'Use a new absolute destination'; exit 2; }
 install -d -m 755 "$dest"
 cp -- *.py app.js index.html style.css "$dest/"
 echo "SOURCE_EXTRACTED: $dest"
 exit 0
fi
PHASE=SELF_TEST
if [[ ${1:-} == --self-test ]]; then
 python3 -m py_compile *.py
 python3 test.py
 if command -v node >/dev/null; then node --check app.js; else echo 'JS syntax: SKIPPED (node unavailable)'; fi
 echo 'CONTROL_CENTER_SELF_TEST: PASS'
 exit 0
fi
[[ $# -eq 0 ]] || { echo 'Usage: bash installer.sh [--self-test|--extract /absolute/path]'; exit 2; }
PHASE=PREFLIGHT
[[ $EUID -eq 0 && -t 0 ]] || { echo 'Run as root in an interactive terminal.'; exit 1; }
source /etc/os-release
[[ $ID == ubuntu && $(ps -p 1 -o comm=) == systemd ]] || { echo 'Ubuntu systemd host required.'; exit 1; }
APP=/opt/portfolio-control-center
CFG=/etc/portfolio-control-center
STATE=/var/lib/portfolio-control-center
BACK=/var/backups/portfolio-control-center
CORE=/etc/portfolio/auth-url.env
LOGDIR=/var/log/portfolio-control-center
UNITDIR=/etc/systemd/system
NEW=(portfolio-control-center.service portfolio-control-broker.service portfolio-auth-bridge.service portfolio-control-gateway.service)
if [[ ${CC_RECOVER_PRE_ENROLL:-0} == 1 ]]; then
 PHASE=PRE_ENROLL_RECOVERY
 systemctl is-active --quiet mofid-auth-web.service || { echo 'Old Auth Web not active; refusing recovery.'; exit 1; }
 for u in "${NEW[@]}"; do
  [[ $(systemctl show -p LoadState --value "$u") == not-found && ! -e "$UNITDIR/$u" ]] || { echo "Existing unit: $u; refusing recovery."; exit 1; }
 done
 [[ -z $(ss -H -ltn 'sport = :8765') ]] || { echo 'Backend port in use; refusing recovery.'; exit 1; }
 [[ -f "$CFG/migration.json" && -f "$APP/server.py" && -f "$APP/admin.py" ]] || { echo 'Partial installer not recognized.'; exit 1; }
 cmp -s "$APP/admin.py" /usr/local/sbin/portfolio-control-admin || { echo 'Admin command mismatch; refusing recovery.'; exit 1; }
 [[ $(id -Gn portfolio-ui) == portfolio-ui && $(getent passwd portfolio-ui | cut -d: -f7) == /usr/sbin/nologin ]] || { echo 'Unexpected UI service account.'; exit 1; }
 /usr/bin/python3 - "$CFG" "$STATE" "$BACK" "$CORE" <<'PYREC'
import json,sqlite3,sys
from pathlib import Path
cfg,state,back,core=map(Path,sys.argv[1:]);m=json.loads((cfg/'migration.json').read_text());b=Path(m['backup']);assert m['old_active'] and b.parent==back and b.is_dir(), 'Unrecognized migration record'
old=b/'auth-url.env';assert core.exists()==old.exists() and (not old.exists() or old.read_bytes()==core.read_bytes()), 'Core auth URL changed'
d=state/'users.db'
if d.exists():
 with sqlite3.connect(d.as_uri()+'?mode=ro',uri=True) as c:assert c.execute('SELECT count(*) FROM users').fetchone()[0]==0, 'Existing UI users; do not recover automatically'
print('PRE_ENROLL_RECOVERY_CHECK: PASS')
PYREC
 RECOVERY=$(mktemp -d /root/portfolio-control-pre-enroll-XXXXXX)
 for p in "$APP" "$CFG" "$STATE" "$BACK" "$LOGDIR" /usr/local/sbin/portfolio-control-admin; do
  [[ ! -L "$p" ]] || { echo "Symlink refused: $p"; exit 1; }
 done
 for pair in "$APP:application" "$CFG:configuration" "$STATE:state" "$BACK:backups" "$LOGDIR:logs" /usr/local/sbin/portfolio-control-admin:admin-command; do
  p=${pair%:*}; dest=${pair##*:}; if [[ -e "$p" ]]; then mv -- "$p" "$RECOVERY/$dest"; fi
 done
 echo "PRE_ENROLL_RECOVERY: PASS; preserved files in $RECOVERY"
 PHASE=PREFLIGHT
fi
for p in "$APP" "$CFG" "$STATE" "$BACK" "$LOGDIR" /usr/local/sbin/portfolio-control-admin /etc/portfolio-control-center.env; do
 [[ ! -e $p ]] || { echo "Existing path: $p; refusing to overwrite an existing UI or failed deployment. Use its recovery instructions."; exit 1; }
done
for u in "${NEW[@]}"; do [[ ! -e "$UNITDIR/$u" ]] || { echo "Existing unit: $u"; exit 1; }; done
if id portfolio-ui >/dev/null 2>&1; then
 [[ ${CC_RECOVER_PRE_ENROLL:-0} == 1 && $(id -Gn portfolio-ui) == portfolio-ui && $(getent passwd portfolio-ui | cut -d: -f7) == /usr/sbin/nologin ]] || { echo 'Existing portfolio-ui account; refusing overwrite.'; exit 1; }
else
 ! getent group portfolio-ui >/dev/null || { echo 'Existing portfolio-ui group; refusing overwrite.'; exit 1; }
fi
[[ -z $(ss -H -ltn 'sport = :8765') ]] || { echo 'Port 8765 is already occupied.'; exit 1; }
# Only an empty host may enter the existing project's supported fresh install.
if [[ ! -d /opt/mofid-agent && ! -d /opt/portfolio-mcp && ! -e /usr/local/bin/portfolio ]]; then
 echo 'Existing core not found. The official v2.0.0-rc.2 core installer will run first.'
 read -rp 'Dedicated fresh Ubuntu host? Type FRESH to continue: ' fresh
 [[ $fresh == FRESH ]] || exit 1
 PHASE=CORE_INSTALL
 if ! command -v git >/dev/null; then apt-get update; DEBIAN_FRONTEND=noninteractive apt-get install -y git ca-certificates; fi
 install -d -m 755 /usr/local/src
 [[ ! -e /usr/local/src/mofid-mcp ]] || { echo 'Existing source checkout'; exit 1; }
 git clone --depth 1 --branch v2.0.0-rc.2 https://github.com/Majid-Mahzarnia/mofid-mcp.git /usr/local/src/mofid-mcp
 bash /usr/local/src/mofid-mcp/install.sh
fi
PHASE=CORE_COMPATIBILITY
for x in python3 systemctl systemd-analyze runuser ss curl openssl systemd-creds; do command -v "$x" >/dev/null; done
for g in portfolio-mcp mofid-browser mofid-auth-ipc; do getent group "$g" >/dev/null; done
id mofid-auth-web >/dev/null
[[ -d /opt/mofid-agent && -x /usr/local/bin/portfolio && -f /var/lib/portfolio-status/latest.json && -S /run/mofid-browser/browser.sock && -S /run/mofid-auth/auth.sock ]] || { echo 'Core installation, status snapshot or browser/auth IPC unavailable. Repair core before migration.'; exit 1; }
OLD_ACTIVE=0; OLD_ENABLED=0; MCP_ACTIVE=0
if systemctl is-active --quiet mofid-auth-web.service; then OLD_ACTIVE=1; fi
old_enable=$(systemctl is-enabled mofid-auth-web.service 2>/dev/null || true)
case "$old_enable" in enabled) OLD_ENABLED=1;; disabled|static|indirect) :;; *) echo "Unsupported old Auth Web enablement state: $old_enable"; exit 1;; esac
if systemctl is-active --quiet portfolio-mcp.service; then MCP_ACTIVE=1; fi
OLD_PID=$(systemctl show -p MainPID --value mofid-auth-web.service)
# An unknown listener is NEVER killed. The old Auth Web is the only allowed occupant.
ss -H -ltnp 'sport = :443' > "$STAGE/listeners.txt"
python3 - "$STAGE/listeners.txt" "$OLD_PID" "$OLD_ACTIVE" <<'PY'
import sys,re
from pathlib import Path
lines=Path(sys.argv[1]).read_text().splitlines();pid=int(sys.argv[2] or 0);active=sys.argv[3]=='1'
for line in lines:
 pids={int(x) for x in re.findall(r'pid=(\d+)',line)}
 if not active or pid<=0 or pids!={pid}:raise SystemExit('Unknown 443 listener; abort without stopping anything.')
print('PORT_443_OWNERSHIP: PASS')
PY
# Dependencies: never launch the distro default Nginx during package installation.
PHASE=DEPENDENCIES
if ! /usr/bin/python3 -c 'from cryptography.hazmat.primitives.ciphers.aead import AESGCM' >/dev/null 2>&1 || ! command -v nginx >/dev/null; then
 apt-get update
 if ! command -v nginx >/dev/null; then
  if [[ -e /etc/systemd/system/nginx.service || -e /run/systemd/system/nginx.service ]]; then echo 'Existing Nginx service override; install dependency manually.'; exit 1; fi
  systemctl mask --runtime nginx.service
  if ! DEBIAN_FRONTEND=noninteractive apt-get install -y nginx python3-cryptography; then
   systemctl unmask --runtime nginx.service || true; echo 'Dependency installation failed.'; exit 1
  fi
  systemctl disable nginx.service >/dev/null 2>&1 || true
  systemctl unmask --runtime nginx.service
 else
  DEBIAN_FRONTEND=noninteractive apt-get install -y python3-cryptography
 fi
fi
PHASE=SELF_TEST
/usr/bin/python3 -m py_compile *.py
/usr/bin/python3 test.py
if command -v node >/dev/null; then node --check app.js; fi
/usr/bin/python3 - <<'PY'
import server
s=server.snapshot();print('REAL_SNAPSHOT_SCHEMA: PASS; symbols=',len(s['symbols']))
PY
PHASE=ORIGIN_AND_CONSENT
existing=$(/usr/bin/python3 - <<'PY'
import admin
print(admin.core_url() or '')
PY
)
if [[ -n "$existing" ]]; then
 ORIGIN=$existing
 echo "Preserving existing MCP auth origin: $ORIGIN"
else
 read -rp 'Public HTTPS origin (https://hostname or https://IPv4): ' ORIGIN
fi
ORIGIN=$(/usr/bin/python3 - "$ORIGIN" <<'PY'
import admin,sys
print(admin.origin(sys.argv[1])[0])
PY
)
HOST=${ORIGIN#https://}
echo "HTTPS: $ORIGIN/ | IPv4 listener: all addresses (443) | Self-signed TLS"
echo 'The old Auth Web will be replaced only after private backend / OTP checks pass. No database or market history migration.'
echo 'Panel login uses username and password (minimum 4 characters). MFA is optional for new users. Trust the certificate fingerprint before entering credentials.'
read -rp 'Type YES to install and migrate port 443: ' consent
[[ $consent == YES ]] || exit 1
read -rp 'Panel administrator username: ' admin_name
[[ $admin_name =~ ^[A-Za-z0-9_.-]{3,48}$ ]] || { echo 'Invalid username'; exit 1; }
PHASE=BACKUP_AND_FILES
install -d -m 700 "$BACK" "$LOGDIR"
LOG="$LOGDIR/install-$(date -u +%Y%m%dT%H%M%SZ).log"
install -m 600 /dev/null "$LOG"
# Do not redirect /dev/tty: password and MFA provisioning are intentionally not logged.
exec > >(tee -a "$LOG") 2>&1
B=$(mktemp -d "$BACK/migration-XXXXXX")
chmod 700 "$B"
if [[ -f $CORE ]]; then cp -a -- "$CORE" "$B/auth-url.env"; chmod 600 "$B/auth-url.env"; fi
systemctl show mofid-auth-web.service -p Id,LoadState,ActiveState,SubState,UnitFileState > "$B/old-auth-state.txt"
if [[ -f $UNITDIR/mofid-auth-web.service ]]; then cp -a -- "$UNITDIR/mofid-auth-web.service" "$B/old-auth-web.service"; fi
if ! id portfolio-ui >/dev/null 2>&1; then useradd --system --user-group --no-create-home --shell /usr/sbin/nologin portfolio-ui; fi
install -d -m 755 "$APP"
install -d -m 750 -o root -g portfolio-ui "$CFG"
install -d -m 700 -o portfolio-ui -g portfolio-ui "$STATE"
install -d -m 700 "$CFG/tls" /etc/credstore.encrypted
install -d -m 755 /etc/systemd/system/mofid-browser.service.d
systemd-creds setup >/dev/null 2>&1 || echo 'System credential store setup not verified; existing credentials unchanged.'
for f in server.py broker.py bridge.py admin.py index.html style.css app.js test.py; do install -m 644 "$f" "$APP/$f"; done
install -m 755 admin.py /usr/local/sbin/portfolio-control-admin
CORE_CHANGED=0
[[ $existing == "$ORIGIN" ]] || CORE_CHANGED=1
/usr/bin/python3 - "$ORIGIN" "$B" "$OLD_ACTIVE" "$OLD_ENABLED" "$MCP_ACTIVE" "$CORE_CHANGED" <<'PY'
import admin,sys,os,json
from pathlib import Path
origin,backup,oa,oe,ma,changed=sys.argv[1:];o,h,s=admin.write_origin(origin)
admin.cert_files(admin.TLS,h,s)
admin.atomic(admin.CFG/'public.crt',(admin.TLS/'server.crt').read_bytes(),0o644)
admin.atomic(admin.CFG/'mfa.key',os.urandom(32),0o640)
import grp
os.chown(admin.CFG/'mfa.key',0,grp.getgrnam('portfolio-ui').gr_gid)
admin.atomic(admin.CFG/'migration.json',json.dumps({'backup':backup,'old_active':oa=='1','old_enabled':oe=='1','mcp_active':ma=='1','core_changed':changed=='1'}))
PY
enrolled=0
for _ in 1 2 3; do
 if runuser -u portfolio-ui -- /usr/bin/python3 "$APP/server.py" add-admin "$admin_name"; then enrolled=1;break; fi
 echo 'Administrator creation failed; retry with a valid password.'
done
[[ $enrolled == 1 ]] || { echo 'Admin enrollment unsuccessful. Old Auth Web has not been stopped.'; false; }
PHASE=SYSTEMD
cat > "$UNITDIR/portfolio-control-center.service" <<'EOF'
[Unit]
Description=Portfolio Monitor Control Center
After=network.target portfolio-control-broker.service portfolio-auth-bridge.service
Wants=portfolio-control-broker.service portfolio-auth-bridge.service
[Service]
User=portfolio-ui
Group=portfolio-ui
SupplementaryGroups=portfolio-mcp mofid-browser
WorkingDirectory=/opt/portfolio-control-center
EnvironmentFile=/etc/portfolio-control-center/app.env
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=/usr/bin/python3 /opt/portfolio-control-center/server.py
Restart=on-failure
RestartSec=3
UMask=0077
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
ReadWritePaths=/var/lib/portfolio-control-center
TasksMax=96
MemoryMax=768M
[Install]
WantedBy=multi-user.target
EOF
cat > "$UNITDIR/portfolio-control-broker.service" <<'EOF'
[Unit]
Description=Portfolio Control Center Restricted Systemd and Credentials Broker
[Service]
User=root
Group=root
WorkingDirectory=/opt/portfolio-control-center
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=/usr/bin/python3 /opt/portfolio-control-center/broker.py
RuntimeDirectory=portfolio-control-broker
RuntimeDirectoryMode=0755
Restart=on-failure
UMask=0077
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=read-only
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
ReadWritePaths=/run/portfolio-control-broker /etc/credstore.encrypted /etc/systemd/system /var/backups/portfolio-control-center -/root/.config/tunnel-client
MemoryMax=256M
TasksMax=32
[Install]
WantedBy=multi-user.target
EOF
cat > "$UNITDIR/portfolio-auth-bridge.service" <<'EOF'
[Unit]
Description=Private Mofid OTP Bridge for Control Center
After=mofid-browser.service
[Service]
User=mofid-auth-web
Group=portfolio-ui
SupplementaryGroups=mofid-auth-ipc
WorkingDirectory=/opt/portfolio-control-center
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=/usr/bin/python3 /opt/portfolio-control-center/bridge.py
RuntimeDirectory=portfolio-auth-bridge
RuntimeDirectoryMode=0750
Restart=on-failure
UMask=0077
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
RestrictAddressFamilies=AF_UNIX
ReadWritePaths=/run/portfolio-auth-bridge
MemoryMax=64M
TasksMax=16
[Install]
WantedBy=multi-user.target
EOF
cat > "$UNITDIR/portfolio-control-gateway.service" <<'EOF'
[Unit]
Description=Portfolio Control Center HTTPS Gateway (443)
After=network.target portfolio-control-center.service
Wants=portfolio-control-center.service
[Service]
Type=simple
RuntimeDirectory=portfolio-control-gateway
RuntimeDirectoryMode=0755
ExecStartPre=/usr/sbin/nginx -e stderr -t -c /etc/portfolio-control-center/nginx.conf
ExecStart=/usr/sbin/nginx -e stderr -c /etc/portfolio-control-center/nginx.conf -g 'daemon off;'
ExecReload=/usr/sbin/nginx -e stderr -c /etc/portfolio-control-center/nginx.conf -s reload
KillSignal=SIGQUIT
TimeoutStopSec=15
Restart=on-failure
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
ReadWritePaths=/run/portfolio-control-gateway
MemoryMax=256M
TasksMax=48
[Install]
WantedBy=multi-user.target
EOF
for u in "${NEW[@]}"; do chmod 644 "$UNITDIR/$u"; done
systemd-analyze verify "${NEW[@]/#/$UNITDIR/}"
systemctl daemon-reload
rollback_install(){
 echo "ROLLBACK: restoring previous Auth Web; phase=$PHASE; log=$LOG" >&2
 systemctl disable --now portfolio-control-gateway.service portfolio-control-center.service portfolio-auth-bridge.service portfolio-control-broker.service >/dev/null 2>&1 || true
 if [[ $CORE_CHANGED == 1 ]]; then
  if [[ -f $B/auth-url.env ]]; then install -m 600 "$B/auth-url.env" "$CORE"; else rm -f -- "$CORE"; fi
  if [[ $MCP_ACTIVE == 1 ]]; then systemctl restart portfolio-mcp.service || echo 'MCP restoration failed; inspect journal.' >&2; fi
 fi
 if [[ $OLD_ENABLED == 1 ]]; then systemctl enable mofid-auth-web.service || true; else systemctl disable mofid-auth-web.service || true; fi
 if [[ $OLD_ACTIVE == 1 ]]; then systemctl start mofid-auth-web.service || echo 'OLD_AUTH_RESTART_FAILED' >&2; fi
 echo 'New application files and logs retained. Do not blindly rerun.' >&2
}
trap 'rc=$?; rollback_install; echo "CONTROL_CENTER_FAILED phase=$PHASE line=$LINENO rc=$rc" >&2; exit "$rc"' ERR
trap 'rollback_install; exit 130' INT TERM
PHASE=PRIVATE_ACCEPTANCE
systemctl start portfolio-control-broker.service portfolio-auth-bridge.service portfolio-control-center.service
for _ in $(seq 1 30); do
 if curl -fsS --max-time 2 -H "Host: $HOST" http://127.0.0.1:8765/healthz >/dev/null && [[ -S /run/portfolio-control-broker/control.sock && -S /run/portfolio-auth-bridge/bridge.sock ]]; then break; fi
 sleep 1
done
for u in portfolio-control-broker.service portfolio-auth-bridge.service portfolio-control-center.service; do systemctl is-active --quiet "$u"; done
curl -fsS --max-time 5 -H "Host: $HOST" http://127.0.0.1:8765/healthz
# Real production permissions, not root's view. Status reads only; no broker login triggered.
runuser -u portfolio-ui -g portfolio-ui -G portfolio-mcp -G mofid-browser -- /usr/bin/python3 - "$APP" <<'PY'
import sys,json,socket
sys.path.insert(0,sys.argv[1]);import server
print('REAL_SNAPSHOT_READ: PASS',len(server.snapshot()['symbols']))
b=server.browser_call('status');assert b.get('status')=='OK',b;print('REAL_BROWSER_IPC: PASS')
r=server.auth_state();assert r['status'] not in ('AUTH_IPC_UNAVAILABLE','UNKNOWN'),r['status'];print('REAL_AUTH_IPC: PASS',r['status'])
assert server.broker_request({'action':'invalid','unit':'invalid'})['ok'] is False;print('REAL_BROKER_REJECTION: PASS')
assert server.broker_request({'action':'config_inventory'})['ok'] is True;print('REAL_CONFIGURATION_INVENTORY: PASS')
PY
PHASE=PORT_443_MIGRATION
if [[ $OLD_ACTIVE == 1 ]]; then systemctl stop mofid-auth-web.service; fi
[[ -z $(ss -H -ltn 'sport = :443') ]] || { echo '443 still in use'; false; }
systemctl start portfolio-control-gateway.service
/usr/bin/python3 - "$HOST" "$APP" <<'PY'
import sys
sys.path.insert(0,sys.argv[2]);import admin
admin.wait_probe(sys.argv[1],admin.TLS/'server.crt');print('REAL_HTTPS_TLS_ACCEPTANCE: PASS')
PY
PHASE=CORE_AUTH_URL
if [[ $CORE_CHANGED == 1 ]]; then
 /usr/bin/python3 - "$ORIGIN" "$APP" <<'PY'
import sys
sys.path.insert(0,sys.argv[2]);import admin
admin.update_core(sys.argv[1])
PY
 if [[ $MCP_ACTIVE == 1 ]]; then systemctl restart portfolio-mcp.service; systemctl is-active --quiet portfolio-mcp.service; fi
fi
PHASE=PUBLIC_SMOKE_TEST
# Real HTTPS authentication smoke: ephemeral viewer, verified certificate, no real account or password logged.
runuser -u portfolio-ui -- /usr/bin/python3 - "$APP" "$HOST" <<'PY'
import sys,os,ssl,secrets,json
sys.path.insert(0,sys.argv[1]);import server,admin
host=sys.argv[2];name='smoke-'+secrets.token_hex(6);pw=secrets.token_urlsafe(32)
server.init();server.useradd(name,pw,'viewer')
try:
 # The certificate itself is public but root TLS directory is private. This smoke uses an internal public copy supplied by installer.
 cert='/etc/portfolio-control-center/public.crt'
 context=ssl.create_default_context(cafile=cert)
 def req(method,path,body=None,cookie=None):
  c=admin.LocalTLS(host,443,context=context,timeout=10);headers={'Origin':'https://'+host}
  if body is not None:headers['Content-Type']='application/json'
  if cookie:headers['Cookie']=cookie
  try:
   c.request(method,path,body=json.dumps(body) if body is not None else None,headers=headers);r=c.getresponse();return r.status,json.loads(r.read()),r.getheader('Set-Cookie')
  finally:c.close()
 assert req('GET','/api/overview')[0]==401
 status,d,cookie=req('POST','/api/login',{'name':name,'password':pw});assert status==200 and cookie and 'Secure' in cookie and 'HttpOnly' in cookie
 cookie=cookie.split(';',1)[0];assert req('GET','/api/me',cookie=cookie)[1]['role']=='viewer';assert req('GET','/api/portfolio',cookie=cookie)[0]==403;assert req('GET','/api/overview',cookie=cookie)[0]==200
 print('REAL_HTTPS_LOGIN_RBAC: PASS')
finally:
 with server.db() as c:c.execute('DELETE FROM sessions WHERE name=?',(name,));c.execute('DELETE FROM users WHERE name=?',(name,))
PY
PHASE=ENABLE_AND_VERIFY
systemctl enable "${NEW[@]}"
if [[ $OLD_ENABLED == 1 ]]; then systemctl disable mofid-auth-web.service; fi
for u in "${NEW[@]}"; do systemctl is-active --quiet "$u"; done
[[ $(systemctl is-active mofid-auth-web.service || true) != active ]]
trap 'rc=$?; echo "CONTROL_CENTER_FAILED phase=$PHASE line=$LINENO rc=$rc" >&2' ERR
trap - INT TERM
PHASE=RESULT
printf '\nCONTROL_CENTER_INSTALL: PASS\nHTTPS_URL: %s/\nLOG: %s\nBACKUP: %s\n' "$ORIGIN" "$LOG" "$B"
openssl x509 -in "$CFG/tls/server.crt" -noout -fingerprint -sha256 -enddate
ss -H -ltnp 'sport = :443'
echo 'Live Mofid login/OTP, actual token rotation and reachability from outside the server require separate acceptance. No firewall rules were changed.'
echo 'Maintenance: portfolio-control-admin status | inventory | rotate-tls | change-origin | rollback'
)
