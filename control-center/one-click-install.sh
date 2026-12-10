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
  s.settimeout(220);s.connect(BROKER_SOCKET);s.sendall(json.dumps(payload).encode()+b'\n');raw=s.makefile('rb').readline(262145)
  if len(raw)>262144:raise ValueError('Broker response too large')
  return json.loads(raw)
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
def market_map(d,window):
 if window not in ('1','3','5','10','30','90','240','all'):raise ValueError('Invalid period')
 items=[]
 for key,v in d['symbols'].items():
  r=v.get('research') or {};w=((r.get('return_statistics') or {}).get('windows') or {}).get(window) or {};value=w.get('cumulative_return_percent');observations=w.get('observations');required=w.get('required_returns')
  if w.get('status')!='VALID' or not isinstance(value,(int,float)) or isinstance(value,bool) or (window!='all' and (not isinstance(observations,int) or observations<int(window))):continue
  import math
  if not math.isfinite(value):continue
  items.append({'key':key,'symbol':v.get('symbol'),'asset_group':v.get('asset_group'),'return_percent':value,'observations':observations,'last_candle_date':r.get('last_candle_date'),'candle_count':r.get('candle_count')})
 return {'items':items,'window':window,'total_symbols':len(d['symbols']),'basis':'ADJUSTED_CLOSE_TO_CLOSE','meta':meta(d)}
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
   live=d.get('live_progress',{});return {**{k:d[k] for k in ('status','stage','started_at','completed_at','last_success_at','duration_seconds','batch_analyzed','request_pending') if k in d},'live_progress':{k:v for k,v in live.items() if isinstance(v,(str,int,float,bool)) and k in ('status','observed_at','scope','elapsed_seconds','universe_symbols','history_symbols','standard_analyzed_symbols','extended_processed_symbols','stored_daily_candles','universe_with_history','universe_standard_analyzed','universe_processed','history_coverage_percent','standard_analysis_coverage_percent','processed_coverage_percent','remaining_without_history','remaining_unprocessed','database_size_mb','scan_status','scan_stage')}}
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
   if path=='/api/market-map':return self.send(200,market_map(d,q.get('window',['30'])[0]))
   if path=='/api/candles':
    key=q.get('key',[''])[0];limit=int(q.get('limit',['120'])[0])
    if key not in d['symbols'] or not re.fullmatch(r'[A-Z0-9]{12}',key) or not 1<=limit<=500:return self.fail(400,'Unknown symbol or invalid range')
    if not rate('chart:'+u['name'],40,60):return self.fail(429,'Chart request limit')
    result=broker_request({'action':'candles','isin':key,'limit':limit})
    if result.get('status') not in ('OK','NO_HISTORY'):return self.fail(503,'Candle data unavailable')
    return self.send(200,{**result,'meta':m})
   if path=='/api/search':
    query=q.get('q',[''])[0][:128];result=search(d,query,max(0,min(100000,int(q.get('offset',['0'])[0]))));result['services']=[x for x in UNITS if norm(query) in norm(x)] if u['role'] in ('admin','operator') and query else []
    return self.send(200,{'meta':m,**result})
   if path=='/api/symbol':
    key=q.get('key',[''])[0];v=d['symbols'].get(key)
    return self.send(200,{'meta':m,'research':v,'operational_trade_levels':d.get('operational_trade_levels',{}).get(key,{})}) if v is not None else self.fail(404,'Unknown symbol')
   return self.fail(404,'Not found')
  except Exception as e:self.problem(e,path if path in ('/api/journal-summary','/api/overview','/api/services','/api/portfolio','/api/auth-status','/api/mcp-tools','/api/settings','/api/search','/api/symbol','/api/live-scanner','/api/market-map','/api/candles') else 'get');return self.fail(503,'Data or service unavailable')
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
   if path=='/api/collection' and u['role']=='admin':
    if not reauth(u,b.get('password')):return self.fail()
    if b.get('action')!='enable':return self.fail(400,'Unknown action')
    if auth_state().get('status')!='AUTHENTICATED':return self.fail(409,'Mofid authentication required')
    outcomes=[]
    for unit in ('mofid-market.timer','mofid-refresh.timer'):
     for action in ('enable','start'):
      result=broker(action,unit);outcomes.append({'unit':unit,'action':action,'ok':result.get('ok') is True});audit(u['name'],'collection_'+action,unit,str(result.get('ok')))
    return self.send(200,{'ok':all(x['ok'] for x in outcomes),'status':'COLLECTION_TIMERS_REQUESTED','operations':outcomes})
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
import sqlite3,math,os,pwd,socket,struct,json,subprocess,re,time,tempfile,shutil,sys,stat,urllib.request,shlex,ipaddress,hashlib,ssl
from pathlib import Path
from server import UNITS
P='/run/portfolio-control-broker/control.sock'
CRED=Path('/etc/credstore.encrypted')
DROP=Path('/etc/systemd/system/mofid-browser.service.d/credentials.conf')
BACK=Path('/var/backups/portfolio-control-center')
NAMES=('mofid-username','mofid-password')
TENV=Path('/root/.config/tunnel-client/runtime.env')
TLS=Path('/etc/portfolio-control-center/tls')
SECRET_NAME=re.compile(r'(?:(?:OPENAI|TUNNEL|TUNNEL_CLIENT)_[A-Z0-9_]*(?:TOKEN|API_KEY|SECRET|ACCESS_KEY)|TUNNEL_TOKEN|CONTROL_PLANE_API_KEY)\Z')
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
MARKET_DB=Path('/home/mofid-agent/database/market.db')
def candles(isin,limit):
 if not isinstance(isin,str) or not re.fullmatch(r'[A-Z0-9]{12}',isin) or type(limit) is not int or not 1<=limit<=500:raise ValueError('Invalid candle query')
 from contextlib import closing
 with closing(sqlite3.connect(MARKET_DB.as_uri()+'?mode=ro',uri=True,timeout=3)) as c:
  c.execute('PRAGMA query_only=ON')
  rows=c.execute('SELECT candle_time,open,high,low,close,volume FROM daily_candles WHERE isin=? AND adjusted=1 ORDER BY candle_time DESC LIMIT ?',(isin,limit)).fetchall()
 valid=[]
 for row in reversed(rows):
  ts,o,h,l,cl,v=row
  if type(ts) is not int or not 0<ts<4102444800 or not all(isinstance(x,(int,float)) and math.isfinite(x) for x in (o,h,l,cl,v)) or not 0<l<=min(o,cl)<=max(o,cl)<=h or v<0:continue
  valid.append(list(row))
 return {'status':'OK' if valid else 'NO_HISTORY','isin':isin,'basis':'ADJUSTED_DAILY','candles':valid,'invalid_rows':len(rows)-len(valid),'observed_epoch':time.time()}
def handle(d):
 a=d.get('action');u=d.get('unit')
 if a=='candles':return candles(d.get('isin'),d.get('limit'))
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
<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="dark light"><title>Portfolio Monitor | Atlas</title><link rel="stylesheet" href="/style.css"><script defer src="/app.js"></script></head><body><main id="login"><section class="login-hero" aria-hidden="true"><div class="orb orb-a"></div><div class="orb orb-b"></div><div class="login-mark">P<span>·</span>M</div><div class="login-kicker">PORTFOLIO MONITOR / ATLAS</div><h2>One platform.<br>Complete perspective.</h2><p>MARKET INTELLIGENCE <span>·</span> OPERATIONS <span>·</span> RESEARCH</p><div class="decor-grid"><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i></div></section><form id="loginform"><div class="eyebrow">CONTROL CENTER / 3.0</div><h1>Portfolio Monitor</h1><p class="muted">ورود به فضای کاری / Sign in to your workspace</p><label>نام کاربری / Username<input name="name" placeholder="admin" required autocomplete="username"></label><label>رمز عبور / Password<input name="password" type="password" placeholder="••••••••" required autocomplete="current-password"></label><details><summary>Authenticator (optional / اختیاری)</summary><input name="mfa" placeholder="Authenticator code (only if enabled)" inputmode="numeric" autocomplete="one-time-code" maxlength="6"></details><button class="primary">ورود / Sign in</button><p id="loginerror" role="alert"></p><small>Protected workspace · HTTPS</small></form></main><div id="shell" hidden><aside><div class="brand"><div class="brand-mark">P<span>·</span>M</div><div><h2>Portfolio<span> / Atlas</span></h2><p>CONTROL CENTER</p></div></div><div class="workspace"><span class="status-dot"></span><div><strong>Portfolio Monitor</strong><small>SELF-HOSTED WORKSPACE</small></div></div><nav id="nav"></nav><div class="side-foot"><button id="language">FA / EN</button><button id="theme">Theme</button><button id="logout">Logout</button></div><small class="side-version">ATLAS / 3.0 RC · PRIVATE</small></aside><main class="main-area"><header><button id="menu-toggle" class="icon-button" aria-label="Menu">☰</button><div class="head-search"><span aria-hidden="true">⌕</span><input id="search" placeholder="جست‌وجوی نماد / ISIN / بخش‌ها · Ctrl+K"><kbd>Ctrl K</kbd></div><button id="refresh-now" class="icon-button" aria-label="Refresh" title="Refresh">↻</button><div class="header-identity"><div class="avatar">PM</div><span id="identity"></span></div></header><div class="page-head"><div><div class="eyebrow">WORKSPACE / MARKET INTELLIGENCE</div><h1 id="title">داشبورد</h1></div><div id="status" class="status-line" role="status">...</div></div><section id="content"></section></main></div><div id="notices" role="status" aria-live="polite"></div></body></html>
CC_EMBED_4_END
cat > style.css <<'CC_EMBED_5_END'
:root{color-scheme:dark;--bg:#0b1220;--panel:#131e30;--text:#e9f1fb;--muted:#9aadc6;--line:#25354b;--accent:#2dd4bf}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px Tahoma,Arial,sans-serif}body.light{color-scheme:light;--bg:#edf3f8;--panel:#fff;--text:#13263c;--muted:#51647c;--line:#cbd5e1;--accent:#087d70}#shell:not([hidden]){display:grid;grid-template-columns:230px minmax(0,1fr);min-height:100vh}aside{background:var(--panel);border-inline-end:1px solid var(--line);padding:22px;position:sticky;top:0;height:100vh;overflow:auto}aside h2{color:var(--accent)}aside p,header p,small{color:var(--muted)}nav{display:grid;gap:6px;margin:24px 0}button,input,select{font:inherit;color:var(--text);background:var(--panel);border:1px solid var(--line);border-radius:9px;padding:12px}button{cursor:pointer;transition:background .15s,transform .15s}button:hover{border-color:var(--accent);transform:translateY(-1px)}nav button{text-align:start}nav button.active{border-color:var(--accent);color:var(--accent)}main{padding:24px;min-width:0}header{display:flex;align-items:center;gap:20px;flex-wrap:wrap;margin-bottom:24px}header h1{margin:0}header input{flex:1;min-width:200px}#login{min-height:100vh;display:grid;place-items:center}#login[hidden]{display:none}form{display:grid;gap:14px;background:var(--panel);padding:24px;border:1px solid var(--line);border-radius:16px;max-width:480px}#login form{width:min(420px,95vw)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px}.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px;min-width:0;animation:appear .2s ease-out}.card strong{display:block;color:var(--accent);font-size:26px;margin-top:8px;overflow-wrap:anywhere}.card h3{margin-top:0}.row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:9px 0;border-bottom:1px solid var(--line)}.row span{flex:1;overflow-wrap:anywhere}.muted{color:var(--muted)}.danger{color:#f87171}pre{white-space:pre-wrap;overflow-wrap:anywhere;direction:ltr;text-align:left;font:12px monospace}details{margin:10px 0}summary{cursor:pointer}a{color:var(--accent)}meter{width:100%;height:20px;accent-color:var(--accent)}@keyframes appear{from{opacity:.5;transform:translateY(3px)}to{opacity:1;transform:none}}@media(max-width:750px){#shell:not([hidden]){display:block}aside{height:auto;position:static}nav{display:flex;flex-wrap:wrap}main{padding:12px}}@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}

#notices{position:fixed;inset:auto 16px 16px auto;max-width:min(420px,90vw);z-index:5;display:grid;gap:8px}.notice{background:var(--panel);border:1px solid var(--accent);padding:16px;border-radius:12px;box-shadow:0 10px 24px #0004;overflow-wrap:anywhere}.notice.danger{border-color:#f87171}label{display:grid;gap:6px;color:var(--muted)}.unit{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;padding:16px;background:var(--panel);border:1px solid var(--line);border-radius:12px;margin:10px 0}.unit strong{overflow-wrap:anywhere}.unit small{display:block}.actions{display:flex;gap:5px;flex-wrap:wrap}.actions button{padding:7px}.grid{margin:12px 0}.card button{margin-top:12px}.card{transition:box-shadow .25s,border-color .25s}.card:hover{border-color:var(--accent);box-shadow:0 8px 26px #0002}button:disabled{opacity:.5;cursor:wait}button:focus-visible,input:focus-visible{outline:2px solid var(--accent)}form{margin:12px 0}dialog{border:1px solid var(--line);background:var(--panel);color:var(--text);border-radius:14px}dialog::backdrop{background:#0009}#content[aria-busy=true]{opacity:.85}.return-row{display:grid;grid-template-columns:100px 1fr 100px;align-items:center;gap:12px;padding:8px}.return-row meter.negative{accent-color:#f87171}.return-row meter.positive{accent-color:#2dd4bf}
/* Atlas design system: local assets only, full RTL, no external scripts. */
:root{--bg:#0b0e18;--panel:#131827;--panel2:#181f30;--text:#e7edf9;--muted:#8d9cb7;--line:#253047;--accent:#8d9cff;--positive:#39d8b0;--negative:#fb7185;--warn:#f5ba66;--shadow:0 12px 35px #02061750;--radius:16px;--chart-grid:#27334a;--chart-text:#9caec6}body{font-family:Tahoma,"Segoe UI",system-ui,sans-serif;font-size:13px;font-variant-numeric:tabular-nums;background:radial-gradient(ellipse at 92% 0%,#1b24422e 0%,transparent 45%),var(--bg);line-height:1.55}body.light{--bg:#f4f6fb;--panel:#fff;--panel2:#f6f8fc;--text:#202c42;--muted:#63718b;--line:#dde4ee;--accent:#5156c8;--positive:#00856f;--negative:#bd3556;--warn:#a86a12;--shadow:0 8px 26px #192e4a0b;--chart-grid:#e3e8f0;--chart-text:#536780}button,input,select{border-radius:8px;background:var(--panel2);padding:10px 12px}button:hover{background:var(--panel2);border-color:var(--accent);transform:none}button:active{transform:scale(.98)}button.primary,.chart-toolbar button.active{background:var(--accent);color:#10162c;border-color:transparent;font-weight:700}body.light button.primary,body.light .chart-toolbar button.active{color:#fff}#shell:not([hidden]){grid-template-columns:244px minmax(0,1fr)}aside{padding:20px 14px;background:var(--panel);display:flex;flex-direction:column;z-index:20}aside h2{color:var(--text);font-size:17px;margin:0}aside h2 span{color:var(--accent);font-weight:500;font-size:13px}aside p{font-size:10px;letter-spacing:1.4px;margin:0}.brand{display:flex;align-items:center;gap:12px;padding:4px 8px 21px;direction:ltr}.brand-mark,.avatar{display:grid;place-items:center;flex:none;border-radius:12px;width:42px;height:42px;background:linear-gradient(145deg,#8e9dff,#4b54bc);color:#fff;font-weight:800;box-shadow:0 6px 22px #6876ee40;direction:ltr}.brand-mark{display:flex;justify-content:center;gap:1px;font-size:14px}.brand-mark span{color:#d9e3ff}.workspace{display:flex;align-items:center;gap:9px;padding:12px 10px;border:1px solid var(--line);border-radius:10px;background:var(--panel2);margin-bottom:13px}.workspace strong,.workspace small{display:block}.workspace small,.side-version{font-size:9px;letter-spacing:.7px;direction:ltr}.status-dot{width:8px;height:8px;border-radius:50%;background:var(--positive);flex:none}.status-dot.running{animation:signal 1.7s infinite}.nav-group{font-size:10px;color:var(--muted);padding:12px 10px 4px;letter-spacing:.6px;text-transform:uppercase}nav{gap:3px;margin:0 0 15px}nav button{display:flex;align-items:center;gap:10px;padding:9px 10px;background:transparent;border:1px solid transparent;color:var(--muted);font-size:12px;font-weight:500}nav button.active{background:color-mix(in srgb,var(--accent) 15%,transparent);border-color:color-mix(in srgb,var(--accent) 25%,transparent);color:var(--accent);font-weight:700}nav button:hover{color:var(--text)}.nav-icon{width:18px;height:18px;flex:none;stroke:currentColor;fill:none;stroke-width:1.6;stroke-linecap:round;stroke-linejoin:round}.side-foot{display:flex;flex-wrap:wrap;gap:5px;margin-top:auto;padding-top:12px;border-top:1px solid var(--line)}.side-foot button{font-size:10px;padding:8px;flex:1}.side-version{margin-top:9px;text-align:center}.main-area{padding:0 27px 30px;max-width:1800px;width:100%;margin:auto}header{position:sticky;top:0;background:color-mix(in srgb,var(--bg) 93%,transparent);backdrop-filter:blur(16px);z-index:10;min-height:65px;margin:0 -27px 0;padding:12px 27px;border-bottom:1px solid var(--line);gap:12px}.head-search{display:flex;align-items:center;gap:10px;flex:1;max-width:600px;background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:0 12px}.head-search span{font-size:24px;color:var(--muted)}.head-search input{border:0;outline:none;background:transparent;min-width:80px;padding:10px 0;width:100%}.head-search input:focus-visible{outline:0}.head-search kbd{direction:ltr;white-space:nowrap;font-size:10px;color:var(--muted);border:1px solid var(--line);border-radius:5px;padding:2px 6px}.header-identity{display:flex;align-items:center;gap:10px;margin-inline-start:auto}.avatar{width:34px;height:34px;font-size:11px;background:var(--panel2);border:1px solid var(--line);box-shadow:none;color:var(--accent)}#identity{font-size:11px;color:var(--muted)}.icon-button{width:36px;height:36px;display:grid;place-items:center;font-size:19px;padding:0}.page-head{display:flex;align-items:flex-end;justify-content:space-between;gap:15px;margin:25px 0 18px}.page-head h1{font-size:27px;line-height:1.2;margin:5px 0 0;font-weight:700}.eyebrow{font-size:10px;color:var(--muted);font-weight:600;letter-spacing:1.5px;direction:ltr;text-align:start}.status-line{font-size:10px;color:var(--muted);max-width:50%;text-align:end;overflow-wrap:anywhere;direction:ltr}.atlas-grid{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:14px;margin-bottom:14px}.span-12{grid-column:span 12}.span-8{grid-column:span 8}.span-7{grid-column:span 7}.span-6{grid-column:span 6}.span-5{grid-column:span 5}.span-4{grid-column:span 4}.span-3{grid-column:span 3}.card,.panel{background:var(--panel);border:1px solid var(--line);border-radius:var(--radius);padding:17px;min-width:0;box-shadow:var(--shadow);overflow:hidden}.card{animation:appear .24s ease-out}.card strong{color:var(--text);font-size:24px;font-weight:700;letter-spacing:-.7px}.card small,.muted,small{color:var(--muted)}.card p{margin:8px 0 0;font-size:11px}.kpi .kpi-top{display:flex;align-items:center;justify-content:space-between;gap:8px}.kpi .kpi-top .nav-icon{color:var(--accent);width:20px;height:20px}.kpi .kpi-caption{display:flex;justify-content:space-between;align-items:center;font-size:11px;color:var(--muted);margin:6px 0 0}.kpi .big{font-size:27px;font-weight:700;margin:7px 0;letter-spacing:-.6px;direction:ltr;text-align:start}.tag{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line);border-radius:999px;padding:3px 8px;color:var(--muted);font-size:10px;white-space:nowrap;direction:ltr}.tag.good{color:var(--positive);border-color:color-mix(in srgb,var(--positive) 35%,transparent)}.tag.bad{color:var(--negative);border-color:color-mix(in srgb,var(--negative) 35%,transparent)}.tag.warn{color:var(--warn)}.panel-title{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:15px;flex-wrap:wrap}.panel-title h2{font-size:15px;margin:0;line-height:1.5}.panel-title p{margin:2px 0 0;color:var(--muted);font-size:11px}.panel-title .tools{display:flex;gap:5px;align-items:center;flex-wrap:wrap}.chart-toolbar{display:flex;align-items:center;gap:5px;flex-wrap:wrap;direction:ltr}.chart-toolbar button,.chart-toolbar select{font-size:10px;padding:6px 9px}.plot{min-width:0;position:relative;direction:ltr}.plot svg{width:100%;height:auto;display:block;overflow:visible}.chart-label{fill:var(--chart-text);font-size:10px;font-family:Tahoma,Arial,sans-serif}.chart-grid{stroke:var(--chart-grid);stroke-width:1;stroke-dasharray:3 4}.chart-tooltip{position:absolute;background:var(--panel2);border:1px solid var(--line);border-radius:10px;padding:10px;font-size:11px;box-shadow:var(--shadow);pointer-events:none;z-index:4;max-width:100%;white-space:nowrap;direction:ltr}.chart-tooltip[hidden]{display:none}.chart-summary{display:flex;gap:12px;flex-wrap:wrap;color:var(--muted);font-size:11px;direction:ltr;margin:2px 0 10px}.chart-summary b{color:var(--text);font-size:17px}.up{color:var(--positive)!important}.down{color:var(--negative)!important}.coverage-list{display:grid;gap:16px}.coverage-row{display:grid;gap:6px}.coverage-label{display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:12px}.coverage-label small{font-size:10px}.track{height:8px;background:var(--panel2);border:1px solid var(--line);border-radius:8px;position:relative;overflow:hidden}.fill{height:100%;background:linear-gradient(90deg,#6675d9,var(--accent));border-radius:8px;transition:width .7s cubic-bezier(.22,.85,.35,1);position:relative;min-width:0}.fill.teal{background:linear-gradient(90deg,#0d917d,var(--positive))}.fill.amber{background:linear-gradient(90deg,#af792d,var(--warn))}.fill.running::after,.indeterminate::after{content:"";position:absolute;inset:0;background:linear-gradient(110deg,transparent 25%,#ffffff66 50%,transparent 75%);width:65%;animation:scan 1.8s linear infinite}.indeterminate{height:3px;background:var(--panel2);overflow:hidden;position:relative;border-radius:3px;margin:10px 0}.running-ring{animation:signal 1.7s infinite}.scanner-top{display:flex;align-items:center;justify-content:space-between;gap:10px;margin:6px 0 14px}.scanner-stage{font-size:12px;color:var(--muted);overflow-wrap:anywhere;direction:ltr}.stat-inline{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:14px 0}.stat-inline>div{background:var(--panel2);border-radius:9px;padding:10px;border:1px solid var(--line)}.stat-inline strong{display:block;font-size:16px;margin-top:3px;color:var(--text)}.stat-inline small{font-size:10px}.heatmap{display:grid;grid-template-columns:repeat(8,minmax(0,1fr));gap:4px;direction:ltr}.heat-cell{min-width:0;padding:10px 2px;min-height:47px;overflow:hidden;text-align:center;border-radius:6px;border:1px solid #ffffff10;display:flex;flex-direction:column;justify-content:center;gap:2px;transition:transform .16s,filter .16s}.heat-cell:hover{filter:brightness(1.25);transform:scale(1.04);z-index:2}.heat-cell b{font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;direction:rtl}.heat-cell small{font-size:10px;color:#edf9ff}.heat-up-1{background:#153b39;color:#bdffe9}.heat-up-2{background:#125e51;color:#e3fff6}.heat-up-3{background:#12866d;color:#fff}.heat-up-4{background:#149f7f;color:#fff}.heat-down-1{background:#452a3a;color:#ffe1e7}.heat-down-2{background:#773147;color:#fff}.heat-down-3{background:#a33754;color:#fff}.heat-down-4{background:#bf3e5b;color:#fff}.heat-flat{background:#334155;color:#e2e8f0}.data-table-wrap{overflow:auto;max-height:620px;border-radius:10px;border:1px solid var(--line)}.data-table{width:100%;border-collapse:collapse;white-space:nowrap;text-align:start;font-size:12px}.data-table th{position:sticky;top:0;background:var(--panel2);text-align:start;font-weight:500;color:var(--muted);z-index:1}.data-table th,.data-table td{padding:10px 12px;border-bottom:1px solid var(--line)}.data-table tr:last-child td{border-bottom:0}.data-table tr:hover td{background:color-mix(in srgb,var(--accent) 5%,transparent)}.link-btn{border:0;padding:2px 0;background:none;color:var(--accent);font-weight:600}.data-table td.num{direction:ltr;text-align:end}.donut-wrap{display:flex;align-items:center;gap:20px;flex-wrap:wrap;justify-content:center}.donut-wrap svg{width:145px;height:145px}.donut-legend{display:grid;gap:7px;flex:1;min-width:130px}.legend-row{display:flex;align-items:center;gap:8px}.legend-row span:last-child{margin-inline-start:auto}.legend-swatch{width:9px;height:9px;border-radius:3px;flex:none}.section-meta{font-size:11px;color:var(--muted);margin:8px 0 12px}.empty{padding:26px 15px;border:1px dashed var(--line);border-radius:10px;color:var(--muted);text-align:center;min-height:80px}.flow{display:flex;align-items:center;justify-content:center;gap:5px;flex-wrap:wrap;direction:ltr;margin:10px 0 14px}.flow-node{background:var(--panel2);border:1px solid var(--line);border-radius:9px;padding:10px;text-align:center;min-width:92px}.flow-node.good{border-color:color-mix(in srgb,var(--positive) 50%,var(--line))}.flow-node.bad{border-color:var(--negative)}.flow-edge{width:24px;height:2px;background:var(--line);position:relative}.flow-edge.active::after{content:"";position:absolute;width:5px;height:5px;border-radius:50%;background:var(--positive);top:-1px;animation:travel 1.8s linear infinite}.flow-node small{display:block;font-size:10px}.unit{border-radius:10px;margin:5px 0;padding:12px}.unit strong{font-size:12px}.unit.running{border-inline-start:3px solid var(--positive)}details{border:1px solid var(--line);background:var(--panel2);border-radius:9px;padding:10px}details details{background:transparent}.row{font-size:12px}.row span:first-child{color:var(--muted)}#content[aria-busy=true]{opacity:1}#content[aria-busy=true]:empty::before{content:"Loading / در حال دریافت داده…";display:block;padding:28px;color:var(--muted);animation:signal 1.2s infinite}.notice{font-size:12px}.danger{color:var(--negative)}.login-hero{position:relative;overflow:hidden;min-height:100vh;display:flex;flex-direction:column;justify-content:center;padding:8vw;background:radial-gradient(ellipse at 30% 20%,#4953a055,transparent 58%),linear-gradient(140deg,#11182d,#0c1020);color:#f5f7ff;direction:ltr;text-align:left}.login-hero h2{font-size:clamp(28px,5vw,70px);font-weight:600;line-height:1.08;letter-spacing:-2px;position:relative;margin:20px 0}.login-hero p,.login-kicker{font-size:10px;letter-spacing:2px;color:#a8b7dc;position:relative}.login-mark{display:flex;align-items:center;justify-content:center;width:68px;height:68px;background:linear-gradient(135deg,#a4aeff,#565acf);font-size:24px;font-weight:800;border-radius:18px;box-shadow:0 15px 40px #6b74e955;position:relative;margin-bottom:40px}.login-mark span{color:#dce7ff}.orb{position:absolute;border-radius:50%;filter:blur(25px);opacity:.28;pointer-events:none}.orb-a{width:360px;height:360px;background:#5464e8;top:-150px;left:-100px;animation:float 10s ease-in-out infinite alternate}.orb-b{width:250px;height:250px;background:#23d7ac;bottom:0;right:-130px;animation:float 12s ease-in-out infinite alternate-reverse}.decor-grid{display:flex;align-items:flex-end;gap:9px;height:130px;position:relative;opacity:.5;margin-top:25px;overflow:hidden}.decor-grid i{flex:1;background:linear-gradient(0deg,#7786d022,#8b9bff99);height:40%;border-radius:6px 6px 0 0;animation:float 8s ease-in-out infinite alternate}.decor-grid i:nth-child(3n){height:70%;animation-delay:-2s}.decor-grid i:nth-child(4n){height:95%;animation-delay:-4s}.decor-grid i:nth-child(5n){height:30%;animation-delay:-5s}#login:not([hidden]){display:grid;grid-template-columns:1.15fr 1fr;padding:0;align-items:stretch;direction:ltr}#login form{justify-self:center;align-self:center;direction:rtl;box-shadow:none;background:transparent;border:0;padding:25px;max-width:420px;gap:18px}#login form h1{font-size:29px;letter-spacing:-.9px;margin:0;direction:ltr;text-align:start}#login form input{height:45px}#login form button.primary{height:46px}#loginerror:empty{display:none}#menu-toggle{display:none}@keyframes signal{0%,100%{opacity:1;box-shadow:0 0 0 0 #39d8b033}50%{opacity:.6;box-shadow:0 0 0 5px #39d8b000}}@keyframes scan{0%{transform:translateX(-120%)}100%{transform:translateX(220%)}}@keyframes travel{0%{left:0;opacity:.6}100%{left:100%;opacity:1}}@keyframes float{from{transform:translateY(-8px)}to{transform:translateY(12px)}}@media(max-width:1180px){.span-3{grid-column:span 6}.span-8,.span-7,.span-5,.span-4{grid-column:span 6}.heatmap{grid-template-columns:repeat(5,minmax(0,1fr))}}@media(max-width:950px){#shell:not([hidden]){grid-template-columns:190px minmax(0,1fr)}.main-area{padding-inline:16px}header{margin-inline:-16px;padding-inline:16px}.span-8,.span-7,.span-6,.span-5,.span-4{grid-column:span 12}.heatmap{grid-template-columns:repeat(7,minmax(0,1fr))}.brand{gap:6px}.brand h2{font-size:14px}}@media(max-width:700px){#shell:not([hidden]){display:block}aside{position:fixed;inset:0 auto 0 0;max-width:82vw;width:235px;transform:translateX(-110%);height:100dvh;transition:transform .2s ease;box-shadow:var(--shadow)}html[dir=rtl] aside{inset:0 0 0 auto;transform:translateX(110%)}body.menu-open aside{transform:none}#menu-toggle{display:grid}header{flex-wrap:nowrap;gap:7px}.head-search kbd,#identity{display:none}.page-head{align-items:flex-start;flex-direction:column}.status-line{max-width:100%;text-align:start}.span-3{grid-column:span 6}.card,.panel{padding:13px}.kpi .big{font-size:20px}.heatmap{grid-template-columns:repeat(4,minmax(0,1fr))}#login:not([hidden]){display:grid;grid-template-columns:1fr;min-height:100vh;align-content:center}.login-hero{display:none}.header-identity{margin:0}.atlas-grid{gap:9px}.flow-node{min-width:70px}.flow-edge{width:12px}}@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
.jobs-grid{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:8px}.job-tile{background:var(--panel2);border:1px solid var(--line);border-radius:10px;padding:10px;overflow:hidden}.job-head{display:flex;align-items:center;justify-content:space-between;gap:4px;flex-wrap:wrap;direction:ltr}.job-head b{font-size:11px;overflow-wrap:anywhere}.job-tile small{display:block;font-size:10px;overflow-wrap:anywhere;direction:ltr}.job-tile.job-running{border-color:color-mix(in srgb,var(--positive) 48%,var(--line));box-shadow:0 0 15px #1abc9320}.idle-track{height:3px;margin:10px 0;background:var(--line);border-radius:3px}@media(max-width:1180px){.jobs-grid{grid-template-columns:repeat(3,minmax(0,1fr))}}@media(max-width:700px){.jobs-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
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
function navigate(v){document.body.classList.remove('menu-open');view=v;document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('active',b.dataset.view===v));render()}
function allowed(k){if(['services'].includes(k))return ['admin','operator'].includes(me.role);if(['auth','users','audit','errors','portfolio','mcp_tools','settings'].includes(k))return me.role==='admin';return true}
function nav(){let n=$('nav');n.replaceChildren();const groups=[[t('بازار و دارایی','Market & assets'),['overview','market','search','portfolio','research','fundamental','statistical_ranking','quality','universe']],[t('زیرساخت','Operations'),['diagnostics','services','mcp_tools','auth','errors','audit']],[t('مدیریت','Administration'),['settings','users','account']]];for(let [title,keys] of groups){let allowedKeys=keys.filter(allowed);if(!allowedKeys.length)continue;add(n,'div',title,'nav-group');for(let k of allowedKeys){let b=add(n,'button');b.dataset.view=k;icon(k,b);add(b,'span',label(k));b.classList.toggle('active',k===view);b.onclick=()=>navigate(k)}}}
function progress(p,m){let g=add(p,'div',undefined,'grid');card(g,t('نمادها','Symbols'),m.universe_symbols);meter(g,t('تاریخچه آماده','History ready'),m.history_ready??m.universe_with_history,m.universe_symbols);meter(g,t('تحلیل استاندارد','Standard analysis'),m.standard_analyzed??m.universe_standard_analyzed,m.universe_symbols);meter(g,t('داده بنیادی معتبر','Valid financial data'),m.financial_valid,m.universe_symbols);card(g,t('کندل ذخیره شده','Stored candles'),m.stored_adjusted_candles??m.stored_daily_candles);if(m.universe_processed!==undefined)meter(g,t('نمادهای پردازش شده','Processed symbols'),m.universe_processed,m.universe_symbols)}
function output(p,d){let b=add(p,'details');add(b,'summary',t('تمام جزئیات و داده‌های منبع','All source details'));tree(b,d)}
function formAction(p,title,fields,path,prepare,after){let f=add(p,'form');add(f,'h3',title);for(let args of fields)field(f,...args);add(f,'button',t('ذخیره / اجرا','Save / run'));f.onsubmit=async e=>{e.preventDefault();let b=f.querySelector('button');b.disabled=true;try{let d=Object.fromEntries(new FormData(f));let r=await perform(path,prepare?prepare(d):d);if(r){f.reset();if(after)await after(r)}}catch(e){notice(e.message,'danger')}finally{b.disabled=false}};return f}
// Atlas: all charts are built from real snapshot/adjusted-candle records.
const svgNS='http://www.w3.org/2000/svg';
function svg(tag,attrs={},parent){const n=document.createElementNS(svgNS,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));if(parent)parent.append(n);return n}
const iconPaths={overview:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',market:'M3 19V5 M3 19h18 M6 15l4-5 4 3 6-7',search:'M10 3a7 7 0 1 0 0 14 7 7 0 0 0 0-14 M15 15l6 6',portfolio:'M3 7h18v13H3z M7 7V4h10v3 M3 12h18 M10 12v3h4v-3',research:'M4 20V4h16v16z M8 16v-4 M12 16V8 M16 16v-6',fundamental:'M3 20h18 M5 17V9 M10 17V5 M15 17V11 M20 17V7',statistical_ranking:'M4 20V10h5v10 M10 20V4h5v16 M16 20v-7h5v7',quality:'M12 3l8 3v6c0 5-4 8-8 9-4-1-8-4-8-9V6z M8 12l3 3 5-6',universe:'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18 M3 12h18 M12 3c5 5 5 13 0 18 M12 3c-5 5-5 13 0 18',diagnostics:'M3 12h4l3-7 4 14 3-7h4',services:'M3 4h18v7H3z M3 13h18v7H3z M6 7.5h2 M6 16.5h2',mcp_tools:'M4 9h6V3h4v6h6v6h-6v6h-4v-6H4z',auth:'M8 11V7a4 4 0 0 1 8 0v4 M5 11h14v10H5z M12 15v2',settings:'M4 7h16 M4 17h16 M9 4v6 M15 14v6',users:'M9 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M2 21v-3a7 7 0 0 1 14 0v3 M17 4a3 3 0 0 1 0 6 M18 14a5 5 0 0 1 4 5v2',audit:'M5 3h14v18H5z M8 8h8 M8 12h8 M8 16h6',errors:'M12 3l10 18H2z M12 9v5 M12 17v.2',account:'M12 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M4 21v-2a8 8 0 0 1 16 0v2'};
function icon(k,p){const s=svg('svg',{viewBox:'0 0 24 24',class:'nav-icon','aria-hidden':'true'},p);svg('path',{d:iconPaths[k]||iconPaths.overview},s);return s}
function panel(p,title,subtitle,span=12){const c=add(p,'section',undefined,'panel span-'+span),h=add(c,'div',undefined,'panel-title'),z=add(h,'div');add(z,'h2',title);if(subtitle)add(z,'p',subtitle);return {c,h,tools:add(h,'div',undefined,'tools')}}
function empty(p,msg){return add(p,'div',msg,'empty')}
const num=v=>typeof v==='number'&&Number.isFinite(v);const pct=v=>num(v)?(v>0?'+':'')+fmt(v)+'%':'—';
function tag(p,v,kind=''){let n=add(p,'span',v,'tag '+kind);return n}
function kpi(p,k,v,sub,i){let c=add(p,'div',undefined,'card kpi span-3'),r=add(c,'div',undefined,'kpi-top');add(r,'small',k);icon(i,r);let n=add(c,'div',fmt(v),'big');if(sub)add(c,'div',sub,'kpi-caption');return n}
function coverage(p,k,v,total,color=''){let z=add(p,'div',undefined,'coverage-row'),r=add(z,'div',undefined,'coverage-label');add(r,'span',k);let valid=num(v)&&num(total)&&total>0;add(r,'small',valid?`${fmt(v)} / ${fmt(total)} · ${fmt(100*v/total)}%`:'—');let track=add(z,'div',undefined,'track'),fill=add(track,'div',undefined,'fill '+color);fill.style.width=valid?`${Math.max(0,Math.min(100,v/total*100))}%`:'0%';return fill}
function coverageContent(p,m={}){p.replaceChildren();let g=add(p,'div',undefined,'coverage-list');let total=m.universe_symbols;coverage(g,t('تاریخچه آماده (۶۰ کندل)','History ready (60+ candles)'),m.history_ready,total);coverage(g,t('تحلیل استاندارد','Standard analysis'),m.standard_analyzed,total,'teal');coverage(g,t('داده بنیادی معتبر','Valid financial cache'),m.financial_valid,total,'amber');coverage(g,t('داده بنیادی تازه','Fresh financial cache'),m.financial_fresh,total,'teal')}
function donut(p,values){const rows=values.filter(x=>num(x[1])&&x[1]>0);const total=rows.reduce((s,x)=>s+x[1],0);if(!total){empty(p,t('داده کافی نیست','No data available'));return}let wrap=add(p,'div',undefined,'donut-wrap'),s=svg('svg',{viewBox:'0 0 150 150',role:'img','aria-label':'Distribution chart'},wrap),c=75,r=56,C=2*Math.PI*r;let colors=['#8294ff','#34d4b0','#efb568','#e779a1','#6b9ddd','#a98ced','#6bc2da','#a9b5c5'];svg('circle',{cx:c,cy:c,r,fill:'none',stroke:'var(--line)','stroke-width':19},s);let offset=0,leg=add(wrap,'div',undefined,'donut-legend');rows.forEach(([name,v],i)=>{const portion=v/total*C,color=colors[i%colors.length];let a=svg('circle',{cx:c,cy:c,r,fill:'none',stroke:color,'stroke-width':19,'stroke-dasharray':`${Math.max(0,portion-2)} ${C}`,'stroke-dashoffset':-offset,transform:'rotate(-90 75 75)'},s);svg('title',{},a).textContent=`${name}: ${fmt(v)}`;offset+=portion;let l=add(leg,'div',undefined,'legend-row'),sw=add(l,'span',undefined,'legend-swatch');sw.style.background=color;add(l,'span',name);add(l,'span',fmt(v/total*100)+'%')});svg('text',{x:c,y:c-2,'text-anchor':'middle',fill:'var(--text)','font-size':19,'font-weight':700},s).textContent=fmt(total);svg('text',{x:c,y:c+16,'text-anchor':'middle',class:'chart-label'},s).textContent=t('مجموع','TOTAL')}
function table(p,rows,cols){if(!rows.length){empty(p,t('داده‌ای موجود نیست','No records'));return}let wrap=add(p,'div',undefined,'data-table-wrap'),tb=add(wrap,'table',undefined,'data-table'),head=add(add(tb,'thead'),'tr');for(let c of cols)add(head,'th',c[0]);let body=add(tb,'tbody');for(let row of rows){let tr=add(body,'tr');for(let [label,get,kind] of cols){let td=add(tr,'td',undefined,kind==='num'?'num':undefined),v=get(row);if(v instanceof Node)td.append(v);else{td.textContent=fmt(v);if(kind==='pct'&&num(v)){td.textContent=pct(v);td.classList.add(v<0?'down':'up')}}}}return wrap}
function symbolLink(row){const b=el('button',row.symbol||row.key||row.isin,'link-btn');b.type='button';b.onclick=()=>openSymbol(row.key||row.isin);return b}
let selectedKey=null,selectedName=null,activeChart=null,scannerRunning=false,liveBusy=false,pollBusy=false,chartSerial=0;
function candleChart(p,rows,mode='candles',ma=true){p.replaceChildren();if(!Array.isArray(rows)||!rows.length){empty(p,t('تاریخچه تعدیل‌شده موجود نیست','No adjusted price history'));return}const W=760,H=310,L=10,R=90,T=15,Bottom=37,volumeH=55,priceH=H-Bottom-volumeH-T-12,plotW=W-L-R;const valid=rows.filter(v=>Array.isArray(v)&&v.length===6&&v.every(num));if(!valid.length){empty(p,t('کندل معتبر موجود نیست','No valid candles'));return}rows=valid;let n=rows.length,lo=Math.min(...rows.map(r=>r[3])),hi=Math.max(...rows.map(r=>r[2])),pad=(hi-lo)*.08||Math.max(1,hi*.015),min=lo-pad,max=hi+pad,vol=Math.max(1,...rows.map(r=>r[5]));let x=i=>L+(i+.5)*plotW/n,y=v=>T+(max-v)/(max-min)*priceH,step=plotW/n;let wrap=add(p,'div',undefined,'plot'),s=svg('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':'Adjusted daily candlestick chart'},wrap);let bg=svg('g',{},s);for(let i=0;i<5;i++){let val=min+(max-min)*i/4,yy=y(val);svg('line',{x1:L,x2:W-R,y1:yy,y2:yy,class:'chart-grid'},bg);svg('text',{x:W-R+7,y:yy+3,class:'chart-label'},bg).textContent=fmt(val)}let vb=T+priceH+volumeH+10;svg('line',{x1:L,x2:W-R,y1:vb,y2:vb,stroke:'var(--line)'},s);let defs=svg('defs',{},s),grad=svg('linearGradient',{id:'priceGradient',x1:'0',x2:'0',y1:'0',y2:'1'},defs);svg('stop',{offset:'0%','stop-color':'#8798ff','stop-opacity':.27},grad);svg('stop',{offset:'100%','stop-color':'#8798ff','stop-opacity':0},grad);if(mode==='line'){let d=rows.map((r,i)=>(i?'L':'M')+x(i)+' '+y(r[4])).join(' ');svg('path',{d:d+` L${x(n-1)} ${y(min)} L${x(0)} ${y(min)}Z`,fill:'url(#priceGradient)'},s);svg('path',{d,stroke:'#8798ff','stroke-width':2,fill:'none'},s)}else rows.forEach((r,i)=>{let color=r[4]>=r[1]?'#34cbaa':'#f46987',cx=x(i);svg('line',{x1:cx,x2:cx,y1:y(r[2]),y2:y(r[3]),stroke:color,'stroke-width':Math.max(.7,Math.min(1.5,step*.2))},s);svg('rect',{x:cx-Math.max(.5,step*.31),y:Math.min(y(r[1]),y(r[4])),width:Math.max(1,step*.62),height:Math.max(1.1,Math.abs(y(r[1])-y(r[4]))),fill:color,rx:.5,class:'candle'},s)});rows.forEach((r,i)=>{let v=r[5]/vol*volumeH;svg('rect',{x:x(i)-Math.max(.5,step*.31),y:vb-v,width:Math.max(1,step*.62),height:Math.max(0,v),fill:r[4]>=r[1]?'#34cbaa':'#f46987',opacity:.43},s)});if(ma&&n>=20){let sum=0,d='';for(let i=0;i<n;i++){sum+=rows[i][4];if(i>=20)sum-=rows[i-20][4];if(i>=19)d+=(i===19?'M':'L')+x(i)+' '+y(sum/20)+' '}svg('path',{d,fill:'none',stroke:'#e9b65a','stroke-width':1.5,opacity:.9},s)}let date=ts=>new Date(ts*1000).toLocaleDateString(lang==='fa'?'fa-IR':'en-GB',{timeZone:'Asia/Tehran',month:'short',day:'numeric'});for(let i of [...new Set([0,Math.floor((n-1)/3),Math.floor((n-1)*2/3),n-1])])svg('text',{x:x(i),y:H-11,'text-anchor':i===0?'start':i===n-1?'end':'middle',class:'chart-label'},s).textContent=date(rows[i][0]);svg('text',{x:W-R+7,y:vb-6,class:'chart-label'},s).textContent='VOL';let cross=svg('line',{x1:0,x2:0,y1:T,y2:vb,stroke:'var(--chart-text)','stroke-dasharray':'4 4',visibility:'hidden'},s);let crossY=svg('line',{x1:L,x2:W-R,y1:0,y2:0,stroke:'var(--chart-text)','stroke-dasharray':'4 4',visibility:'hidden'},s),dot=svg('circle',{cx:0,cy:0,r:3,fill:'var(--accent)',visibility:'hidden'},s);let tip=add(wrap,'div',undefined,'chart-tooltip');tip.hidden=true;let layer=svg('rect',{x:L,y:T,width:plotW,height:vb-T,fill:'transparent',tabindex:'0','aria-label':'Explore historical candles'},s);function inspect(i){let r=rows[i];for(let z of [cross,crossY,dot])z.setAttribute('visibility','visible');cross.setAttribute('x1',x(i));cross.setAttribute('x2',x(i));crossY.setAttribute('y1',y(r[4]));crossY.setAttribute('y2',y(r[4]));dot.setAttribute('cx',x(i));dot.setAttribute('cy',y(r[4]));tip.textContent=`${date(r[0])} · O ${fmt(r[1])} · H ${fmt(r[2])} · L ${fmt(r[3])} · C ${fmt(r[4])} · V ${fmt(r[5])}`;tip.style.top='0';tip.style.left=i>n/2?'0':'auto';tip.style.right=i>n/2?'auto':'0';tip.hidden=false}let index=n-1;layer.addEventListener('pointermove',e=>{let b=s.getBoundingClientRect();index=Math.max(0,Math.min(n-1,Math.floor(((e.clientX-b.left)/b.width*W-L)/step)));inspect(index)});layer.addEventListener('keydown',e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();index=Math.max(0,Math.min(n-1,index+(e.key==='ArrowRight'?1:-1)));inspect(index)}});layer.addEventListener('focus',()=>inspect(index));for(let event of ['pointerleave','blur'])layer.addEventListener(event,()=>{for(let z of [cross,crossY,dot])z.setAttribute('visibility','hidden');tip.hidden=true});}
function chartPanel(p,key,name,span=12){let {c,h,tools}=panel(p,name||t('نمودار قیمت','Price history'),t('کندل روزانه تعدیل‌شده · ریال · داده ذخیره شده','Adjusted daily candles · IRR · stored data'),span),bar=add(tools,'div',undefined,'chart-toolbar');let summary=add(c,'div',undefined,'chart-summary'),plot=add(c,'div');let range=120,mode='candles',ma=true,rows=[],current=0;let buttons=[];const ranges=[30,90,120,240,500];for(let limit of ranges){let b=button(bar,limit===500?'MAX 500':String(limit),async()=>{range=limit;await load()});buttons.push([limit,b])}let toggle=button(bar,t('خطی','Line'),()=>{mode=mode==='candles'?'line':'candles';toggle.textContent=mode==='candles'?t('خطی','Line'):t('کندل','Candle');candleChart(plot,rows,mode,ma)});let m=button(bar,'MA20',()=>{ma=!ma;m.classList.toggle('active',ma);candleChart(plot,rows,mode,ma)});m.classList.add('active');async function load(){let serial=++current;buttons.forEach(([v,b])=>b.classList.toggle('active',v===range));plot.setAttribute('aria-busy','true');if(!rows.length){plot.replaceChildren();empty(plot,t('در حال دریافت کندل‌ها…','Loading historical candles…'))}try{let d=await api('candles?key='+encodeURIComponent(key)+'&limit='+range);if(serial!==current||!c.isConnected&&c.parentElement===null)return;rows=d.candles||[];summary.replaceChildren();if(rows.length){let last=rows.at(-1),first=rows[0];add(summary,'b',fmt(last[4])+' IRR');let change=(last[4]/first[4]-1)*100;add(summary,'span',pct(change),change>=0?'up':'down');add(summary,'span',`${rows.length} ${t('کندل','candles')} · ${new Date(last[0]*1000).toLocaleDateString(lang==='fa'?'fa-IR':'en-GB',{timeZone:'Asia/Tehran'})}`);if(d.invalid_rows)add(summary,'span',`${d.invalid_rows} rejected`,'danger')}candleChart(plot,rows,mode,ma)}catch(e){if(serial===current){plot.replaceChildren();empty(plot,e.message);button(plot,t('تلاش مجدد','Retry'),load)}}finally{if(serial===current)plot.setAttribute('aria-busy','false')}}load();return {c,load}}
function heatPanel(parent,initial='30',span=12){let {c,tools}=panel(parent,t('نقشه حرارتی بازده','Historical return map'),t('اندازه یکسان؛ رنگ = بازده تعدیل‌شده، نه قیمت لحظه‌ای','Equal-size tiles · adjusted return, not live price'),span);let sel=add(tools,'select');for(let v of ['1','3','5','10','30','90','240','all']){let o=add(sel,'option',v==='all'?t('تمام تاریخچه','All history'):v+' sessions');o.value=v}sel.value=initial;let filter=add(tools,'select');for(let [k,v] of [['all',t('همه دارایی‌ها','All assets')],['EQUITY',t('سهام','Equities')],['FUND',t('صندوق‌ها','Funds')]]){let o=add(filter,'option',v);o.value=k}let summary=add(c,'div',undefined,'section-meta'),grid=add(c,'div',undefined,'heatmap'),nav=add(c,'div',undefined,'chart-toolbar'),prev=button(nav,t('قبلی','Previous'),()=>{page=Math.max(0,page-1);draw()}),next=button(nav,t('بعدی','Next'),()=>{page++;draw()});let page=0,items=[],total=0,loading=0,lastMeta='';function draw(){grid.replaceChildren();let selected=items.filter(x=>filter.value==='all'||(filter.value==='FUND'?String(x.asset_group).includes('FUND'):x.asset_group===filter.value));selected.sort((a,b)=>a.asset_group?.localeCompare(b.asset_group||'')||String(a.symbol).localeCompare(String(b.symbol),'fa'));let pos=selected.filter(x=>x.return_percent>0).length,neg=selected.filter(x=>x.return_percent<0).length;summary.textContent=`${fmt(selected.length)} / ${fmt(total)} · ${t('مثبت','Positive')} ${fmt(pos)} · ${t('منفی','Negative')} ${fmt(neg)} · ${lastMeta}`;let size=64;prev.disabled=page===0;next.disabled=(page+1)*size>=selected.length;if(!selected.length){empty(grid,t('داده کافی در این بازه وجود ندارد','No data for this interval'));return}for(let row of selected.slice(page*size,(page+1)*size)){let v=row.return_percent,k=v===0?'flat':(v>0?'up-':'down-')+Math.min(4,Math.max(1,Math.ceil(Math.abs(v)/4)));let b=button(grid,undefined,()=>openSymbol(row.key),'heat-cell heat-'+k);add(b,'b',row.symbol||row.key);add(b,'small',pct(v));b.title=`${row.symbol||row.key} · ${row.last_candle_date||'—'} · ${row.observations??'—'} sessions`;}}async function load(){let i=++loading;summary.textContent=t('در حال بارگذاری…','Loading…');try{let d=await api('market-map?window='+sel.value);if(i!==loading)return;items=d.items;total=d.total_symbols;lastMeta=d.meta.stale?'STALE SNAPSHOT':t('اطلاعات ذخیره‌شده','Stored data');page=0;draw()}catch(e){summary.textContent=e.message;grid.replaceChildren();empty(grid,t('نقشه در دسترس نیست','Map unavailable'))}}sel.onchange=load;filter.onchange=()=>{page=0;draw()};load();return {c,load}}
function scannerContent(p,d){p.replaceChildren();let live=d?.live_progress||{},status=d?.status||live.scan_status||'UNKNOWN',running=status==='RUNNING'||live.scan_status==='RUNNING',row=add(p,'div',undefined,'scanner-top');tag(row,running?'RUNNING':status,running?'good':status==='SUCCESS'?'good':'warn');add(row,'span',d?.stage||live.scan_stage||'—','scanner-stage');if(running)add(p,'div',undefined,'indeterminate');let l=add(p,'div',undefined,'coverage-list');let all=live.universe_symbols;for(let [k,v,color] of [[t('دارای تاریخچه','Any history'),live.universe_with_history,'teal'],[t('تحلیل استاندارد','Standard'),live.universe_standard_analyzed,''],[t('پردازش شده','Processed'),live.universe_processed,'amber']]){let f=coverage(l,k,v,all,color);if(running)f.classList.add('running')}let stats=add(p,'div',undefined,'stat-inline');for(let [k,v] of [[t('کندل‌ها','Candles'),live.stored_daily_candles],[t('بدون تاریخچه','No history'),live.remaining_without_history],[t('حجم دیتابیس MB','DB size MB'),live.database_size_mb],[t('زمان اجرا (ثانیه)','Elapsed (s)'),live.elapsed_seconds]]){let z=add(stats,'div');add(z,'small',k);add(z,'strong',fmt(v))}add(p,'small',`${live.observed_at||d?.last_success_at||'—'} · ${t('درصد پوشش بازار، نه درصد پیشرفت یک Job','Market coverage, not job completion percentage')}`);scannerRunning=running}
async function livePoll(){const p=document.querySelector('[data-live-scanner]');if(!p||liveBusy)return;liveBusy=true;try{let d=await api('live-scanner');if(p.isConnected)scannerContent(p,d)}catch(e){if(p.isConnected){p.replaceChildren();empty(p,e.message)}}finally{liveBusy=false}}
function scannerPanel(p,span=4){let {c,tools}=panel(p,t('اسکنر زنده','Live scanner'),t('داده واقعی از Browser Agent','Actual local Browser Agent counters'),span);let z=add(c,'div');z.dataset.liveScanner='1';empty(z,t('در حال بررسی وضعیت…','Reading scanner status…'));button(tools,'↻',livePoll);if(me.role==='admin')action(c,t('درخواست اسکن','Request scan'),'market_refresh');return c}
function topology(p,h={}){let f=add(p,'div',undefined,'flow');let m=h.local_mcp||{},tn=h.tunnel||{},sc=h.scanner||{},nodes=[['Scanner',sc.status,sc.status==='RUNNING'||sc.status==='SUCCESS'],['Snapshot',data?.meta?.status,data?.meta?.stale===false],['MCP',m.status,m.status==='PASS'],['Tunnel',tn.ready===true?'READY':tn.ready===false?'NOT READY':tn.status||'UNKNOWN',tn.ready===true&&tn.live===true]];nodes.forEach(([n,s,ok],i)=>{if(i)add(f,'div',undefined,'flow-edge '+(ok&&nodes[i-1][2]?'active':''));let z=add(f,'div',undefined,'flow-node '+(ok?'good':s&&s!=='UNKNOWN'?'bad':''));add(z,'strong',n);add(z,'small',s||'—')});add(p,'small',t('مسیر مفهومی وضعیت سرویس‌ها؛ وضعیت Tunnel محلی است.','Logical service status; tunnel health is local.'))}
function rankPanel(p,d,span=12){let {c}=panel(p,t('رتبه‌بندی آماری','Statistical ranking'),t('پژوهشی؛ نه سیگنال خرید یا احتمال سود','Exploratory research · not trade signals or profit probabilities'),span);let rows=d?.top50||[];table(c,rows.slice(0,15),[[t('رتبه','Rank'),x=>x.rank,'num'],[t('نماد','Symbol'),symbolLink],[t('امتیاز','Score'),x=>x.score,'num'],['30D',x=>x.returns_percent?.['30'],'pct'],['90D',x=>x.returns_percent?.['90'],'pct'],['RSI',x=>x.rsi14,'num']]);return rows}
function overviewVisual(root,d){let market=d.sections.market||{},g=add(root,'div',undefined,'atlas-grid');let metrics=[['universe_symbols',t('کل نمادهای بازار','Market universe'),'universe'],['history_ready',t('تاریخچه آماده','History ready'),'research'],['financial_valid',t('داده بنیادی معتبر','Valid financial data'),'fundamental'],['stored_adjusted_candles',t('کندل تعدیل‌شده','Adjusted candles'),'market']];for(let [key,l,i] of metrics){let z=kpi(g,l,market[key],d.meta.stale?'STALE SNAPSHOT':t('منبع: Snapshot','Snapshot source'),i);z.dataset.metric=key}let top=add(root,'div',undefined,'atlas-grid'),chartSlot=add(top,'div',undefined,'span-8');let ranking=d.sections.statistical_ranking?.top50||[];let pick=ranking[0];if(pick){chartPanel(chartSlot,pick.isin,pick.symbol,12)}else{let x=panel(chartSlot,t('نمودار بازار','Price history'),t('نماد منتخب از تاریخچه موجود','Selected symbol with stored history'));empty(x.c,t('در حال انتخاب نماد دارای تاریخچه…','Finding a symbol with history…'));api('market-map?window=30').then(z=>{if(!chartSlot.isConnected)return;let a=z.items.find(r=>r.candle_count>=60)||z.items[0];if(a){chartSlot.replaceChildren();chartPanel(chartSlot,a.key,a.symbol,12)}else{x.c.replaceChildren();empty(x.c,t('تاریخچه موجود نیست؛ از جستجو نماد انتخاب کنید.','No stored history; choose a symbol in search.'))}}).catch(e=>{if(x.c.isConnected){x.c.replaceChildren();empty(x.c,e.message)}})}scannerPanel(top,4);let mid=add(root,'div',undefined,'atlas-grid');let cv=panel(mid,t('پوشش داده‌ها','Data coverage'),t('تعداد واقعی در مقابل کل نمادها','Actual counts against market universe'),4);let cp=add(cv.c,'div');cp.dataset.coverage='1';coverageContent(cp,market);heatPanel(mid,'30',8);let lower=add(root,'div',undefined,'atlas-grid');rankPanel(lower,d.sections.statistical_ranking,8);let ops=panel(lower,t('سلامت زیرساخت','Infrastructure health'),t('آخرین Snapshot مانیتورینگ','Latest monitoring snapshot'),4);let op=add(ops.c,'div');op.dataset.topology='1';if(d.sections.health)topology(op,d.sections.health);else empty(op,t('نیازمند مجوز مدیریت','Requires operator permission'));if(['admin','operator'].includes(me.role))jobsPanel(lower,12);let mod=panel(lower,t('ماژول‌ها','Modules'),t('وضعیت آخرین گزارش','Latest report state'),12),cards=add(mod.c,'div',undefined,'grid');for(let [k,v] of Object.entries(d.sections)){let x=card(cards,label(k),v.status||'—');if(pages[k])button(x,t('باز کردن','Open'),()=>navigate(k))}}
async function pollOverview(){if(!me||!['overview','market'].includes(view)||pollBusy)return;pollBusy=true;try{let d=await api('overview');if(!['overview','market'].includes(view))return;data=d;showMeta(d.meta);for(let n of document.querySelectorAll('[data-metric]'))n.textContent=fmt(d.sections.market?.[n.dataset.metric]);let c=document.querySelector('[data-coverage]');if(c)coverageContent(c,d.sections.market);let o=document.querySelector('[data-topology]');if(o&&d.sections.health){o.replaceChildren();topology(o,d.sections.health)}}catch(e){$('status').textContent=t('دریافت ناموفق: ','Refresh failed: ')+e.message}finally{pollBusy=false;livePoll()}}
function showMeta(m){$('status').textContent=`${m.status} · ${m.stale?'STALE':'SNAPSHOT'} · ${m.generated_at} · ${m.age}s`;$('status').classList.toggle('down',m.stale)}
async function openSymbol(key){if(!key)return;selectedKey=key;view='symbol';document.body.classList.remove('menu-open');document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('active',b.dataset.view==='search'));render()}
function returnsChart(p,windows){let rows=Object.entries(windows||{}).filter(([k,v])=>v?.status==='VALID'&&num(v.cumulative_return_percent));if(!rows.length){empty(p,t('بازده معتبر موجود نیست','No validated returns'));return}let max=Math.max(1,...rows.map(([,v])=>Math.abs(v.cumulative_return_percent)));for(let [k,v] of rows){let r=add(p,'div',undefined,'coverage-row'),l=add(r,'div',undefined,'coverage-label');add(l,'span',k==='all'?t('تمام تاریخچه','All history'):k+' sessions');add(l,'strong',pct(v.cumulative_return_percent),v.cumulative_return_percent<0?'down':'up');let tr=add(r,'div',undefined,'track'),f=add(tr,'div',undefined,'fill '+(v.cumulative_return_percent>=0?'teal':''));f.style.width=(Math.abs(v.cumulative_return_percent)/max*100)+'%';if(v.cumulative_return_percent<0)f.style.background='var(--negative)'}}
function symbolVisual(p,s){let r=s.research,key=r.isin||selectedKey;selectedName=r.symbol||key;$('title').textContent=selectedName;let line=add(p,'div',undefined,'panel-title');add(line,'p',`${key} · ${r.asset_group||'—'} · ${s.meta.generated_at}${s.meta.stale?' · STALE':''}`);button(line,t('بازگشت به جستجو','Back to search'),()=>navigate('search'));let w=r.research?.return_statistics?.windows||{},g=add(p,'div',undefined,'atlas-grid');kpi(g,t('تعداد کندل','Candles'),r.research?.candle_count??r.candle_count,r.research?.last_candle_date,'research');kpi(g,'30D return',pct(w['30']?.cumulative_return_percent),t('تاریخی','Historical'),'market');kpi(g,'RSI 14',r.research?.technical_fields?.['indicators.rsi14'],t('شاخص فنی','Technical indicator'),'research');kpi(g,'P/E',r.financial_fields?.pe,t('اطلاعات ذخیره‌شده','Cached financial ratio'),'fundamental');let main=add(p,'div',undefined,'atlas-grid');chartPanel(main,key,selectedName,8);let z=panel(main,t('بازده تاریخی','Historical returns'),t('جلسات معاملاتی مشاهده‌شده','Observed trading sessions'),4);returnsChart(add(z.c,'div',undefined,'coverage-list'),w);let lower=add(p,'div',undefined,'atlas-grid'),stats=panel(lower,t('آمار بازده','Return statistics'),t('بازده مثبت تاریخی احتمال سود آینده نیست','Historical positive days are not profit probability'),7);table(stats.c,Object.entries(w).map(([k,v])=>({k,...v})),[['Window',x=>x.k],['Return',x=>x.cumulative_return_percent,'pct'],['Positive %',x=>x.positive_percent,'num'],['Drawdown %',x=>x.maximum_drawdown_percent,'num'],['PF',x=>x.daily_profit_factor,'num']]);let dist=panel(lower,t('توزیع روزهای معاملاتی','Trading day distribution'),'30 sessions',5);donut(dist.c,[[t('مثبت','Positive'),w['30']?.positive_days],[t('منفی','Negative'),w['30']?.negative_days],[t('بدون تغییر','Flat'),w['30']?.flat_days]]);output(p,s)}
function portfolioVisual(p,d){let s=d.summary||{},rows=Array.isArray(d.portfolio)?d.portfolio:[];let g=add(p,'div',undefined,'atlas-grid');for(let [k,v,i] of [[t('ارزش بازار (ریال)','Market value (IRR)'),s.market_value,'portfolio'],[t('خالص ارزش فروش','Net sale value'),s.net_sale_value,'market'],[t('سود و زیان مانده','Unrealized P/L'),s.unrealized_profit,'research'],[t('سود و زیان کل','Total P/L'),s.total_profit,'fundamental']])kpi(g,k,v,d.generated_at||t('گزارش ذخیره‌شده','Cached report'),i);let mid=add(p,'div',undefined,'atlas-grid'),al=panel(mid,t('ترکیب پرتفوی','Allocation'),t('ارزش دارایی‌های موجود','Holdings market value'),4);donut(al.c,rows.map(r=>[r.symbol,r.market_value]));let tb=panel(mid,t('دارایی‌ها','Holdings'),t('ارقام ریال؛ قیمت زنده تأیید نشده','IRR · live prices not verified'),8);table(tb.c,rows,[[t('نماد','Symbol'),r=>{let b=el('button',r.symbol,'link-btn');b.onclick=()=>{$('search').value=r.symbol;searchOffset=0;navigate('search')};return b}],[t('تعداد','Quantity'),r=>r.quantity,'num'],[t('قیمت','Price'),r=>r.market_price,'num'],[t('ارزش','Value'),r=>r.market_value,'num'],[t('بازده','Return'),r=>r.return_percent,'pct']]);if(!rows.length)empty(p,d.status||'NO_REPORT');output(p,d)}
function detailVisual(p,k,d){let g=add(p,'div',undefined,'atlas-grid');let numbers=Object.entries(d).filter(([k,v])=>num(v)).slice(0,16);for(let [k,v] of numbers)kpi(g,k,v,null,k==='duration_seconds'?'diagnostics':'research');if(k==='statistical_ranking'){rankPanel(g,d,12);let rejects=Object.entries(d.rejected_by_first_reason||{});if(rejects.length){let a=panel(g,t('علل رد فیلترها','Filter rejection reasons'),'',12);let m=Math.max(...rejects.map(x=>x[1]));for(let [n,v] of rejects)coverage(a.c,n,v,m)}}if(k==='quality'){for(let [key,section] of Object.entries(d).filter(([k,v])=>['backtest','temporal_validation','risk','funds','money_flow'].includes(k)&&v&&typeof v==='object')){let a=panel(g,key,t('گزارش پژوهشی','Research report'),6);let top=Object.entries(section).filter(([k,v])=>num(v)).slice(0,8);if(top.length){let z=add(a.c,'div',undefined,'stat-inline');for(let [n,v] of top){let c=add(z,'div');add(c,'small',n);add(c,'strong',fmt(v))}}output(a.c,section)}}output(p,d)}

const jobNames=['mofid-market','mofid-refresh','portfolio-research','portfolio-fundamental','portfolio-universe','portfolio-quality','portfolio-validation','portfolio-backtest','portfolio-status','portfolio-backup'];let infraBusy=false,infraHistory=[];
function jobsPanel(p,span=12){let {c,tools}=panel(p,t('پردازش‌ها و موتورهای فعال','Live processing engines'),t('وضعیت واقعی Systemd؛ نوار نامعین برای کار بدون درصد معتبر','Systemd states · indeterminate activity when completion is unknown'),span);let z=add(c,'div',undefined,'jobs-grid');z.dataset.jobs='1';empty(z,t('در حال بررسی سرویس‌ها…','Checking services…'));button(tools,'↻',pollInfrastructure)}
function jobsContent(p,d){p.replaceChildren();let units=d.units||[];for(let key of jobNames){let u=units.find(x=>x.Id===key+'.service'),timer=units.find(x=>x.Id===key+'.timer');let active=u?.ActiveState==='activating'||(u?.ActiveState==='active'&&u?.SubState==='running'),failed=u?.ActiveState==='failed'||(u?.Result&&u.Result!=='success'&&u.Result!=='done'),r=add(p,'div',undefined,'job-tile '+(active?'job-running':'')),top=add(r,'div',undefined,'job-head');add(top,'b',key.replace(/^portfolio-|^mofid-/,''));tag(top,active?'RUNNING':failed?'FAILED':u?.LoadState==='not-found'?'NOT INSTALLED':u?.ActiveState||'UNKNOWN',active?'good':failed?'bad':'');if(active)add(r,'div',undefined,'indeterminate');else add(r,'div',undefined,'idle-track');add(r,'small',`Timer: ${timer?.ActiveState||'—'}`);add(r,'small',timer?.NextElapseUSecRealtime||'—')}}
function directTopology(p,d){p.replaceChildren();let probes=d.probe||{},m=probes.mcp||{},tn=probes.tunnel||{},f=add(p,'div',undefined,'flow');let nodes=[['Browser',d.units?.find(x=>x.Id==='mofid-browser.service')?.ActiveState],['MCP',m.http===406?'HTTP 406 · endpoint':m.reachable?'HTTP '+m.http:'OFFLINE'],['Tunnel',tn.ready===true&&tn.live===true?'READY':tn.reachable?'NOT READY':'OFFLINE']];nodes.forEach(([n,s],i)=>{let ok=(n==='Browser'&&s==='active')||(n==='MCP'&&m.http===406)||(n==='Tunnel'&&tn.ready===true&&tn.live===true);if(i)add(f,'div',undefined,'flow-edge '+(ok?'active':''));let z=add(f,'div',undefined,'flow-node '+(ok?'good':'bad'));add(z,'strong',n);add(z,'small',s||'UNKNOWN')});add(p,'small',t('HTTP 406 فقط پاسخ Endpoint محلی را تأیید می‌کند، نه صحت همه ابزارهای MCP.','HTTP 406 verifies local endpoint response, not all MCP tools.'));}
function trendPlot(p,series){p.replaceChildren();if(!series.length){empty(p,'No measurements');return}let W=480,H=100,L=5,R=35,cap=Math.max(1,...series.map(v=>v[1]));let s=svg('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':'Measured one-minute load average'},p);let x=i=>L+i*(W-L-R)/Math.max(1,series.length-1),y=v=>H-10-v/cap*(H-25);for(let i=0;i<3;i++){let val=cap*i/2;svg('line',{x1:L,x2:W-R,y1:y(val),y2:y(val),class:'chart-grid'},s);svg('text',{x:W-R+3,y:y(val)+3,class:'chart-label'},s).textContent=fmt(val)}let d=series.map((v,i)=>(i?'L':'M')+x(i)+' '+y(v[1])).join(' ');if(series.length>1)svg('path',{d:d+` L${x(series.length-1)} ${H-10} L${x(0)} ${H-10}Z`,fill:'#8294ff',opacity:.12},s);svg('path',{d,stroke:'#8294ff','stroke-width':2,fill:'none'},s);svg('circle',{cx:x(series.length-1),cy:y(series.at(-1)[1]),r:3,fill:'#8294ff'},s);add(p,'small',`${series.length} ${t('نمونه در این نشست مرورگر','samples in this browser session')}`)}
function infraMetrics(p,d){p.replaceChildren();let m=d.machine||{},g=add(p,'div',undefined,'coverage-list');let gibs=v=>num(v)?v/1073741824:null;coverage(g,t('رم (GiB)','RAM (GiB)'),num(m.memory_total_bytes)&&num(m.memory_available_bytes)?gibs(m.memory_total_bytes-m.memory_available_bytes):null,gibs(m.memory_total_bytes),'teal');coverage(g,t('دیسک (GiB)','Disk (GiB)'),gibs(m.disk_used_bytes),gibs(m.disk_total_bytes),'amber');let stats=add(p,'div',undefined,'stat-inline');for(let [n,v] of [['CPU cores',m.cpu_count],['Load 1m',m.load_average?.[0]],['Load 5m',m.load_average?.[1]],['Load 15m',m.load_average?.[2]]]){let z=add(stats,'div');add(z,'small',n);add(z,'strong',fmt(v))}let ch=add(p,'div',undefined,'plot');if(num(m.load_average?.[0])){infraHistory.push([Date.now(),m.load_average[0]]);infraHistory=infraHistory.slice(-48)}trendPlot(ch,infraHistory)}
function syncUnits(d){for(let u of d.units||[]){let card=document.querySelector('[data-unit="'+CSS.escape(u.Id||'')+'"]');if(!card)continue;let state=card.querySelector('.unit-state');if(state){state.textContent=`${u.ActiveState} / ${u.SubState} · ${u.Result??''} · ${u.UnitFileState??''}`;state.className='unit-state '+(u.ActiveState==='failed'?'down':u.ActiveState==='active'?'up':'muted')}card.classList.toggle('running',u.ActiveState==='activating'||(u.ActiveState==='active'&&jobNames.includes(u.Id.replace('.service',''))&&u.SubState==='running'))}}
async function pollInfrastructure(){if(!me||!['admin','operator'].includes(me.role)||!['overview','services','market'].includes(view)||infraBusy)return;let p=document.querySelector('[data-jobs]'),q=document.querySelector('[data-direct-topology]'),m=document.querySelector('[data-infra-metrics]');if(!p&&!q&&!m)return;infraBusy=true;try{let d=await api('services');if(p?.isConnected)jobsContent(p,d);if(q?.isConnected)directTopology(q,d);if(m?.isConnected)infraMetrics(m,d);if(view==='services')syncUnits(d)}catch(e){if(p?.isConnected){p.replaceChildren();empty(p,e.message)}if(q?.isConnected){q.replaceChildren();empty(q,e.message)}}finally{infraBusy=false}}

async function render(){let id=++seq,c=$('content');$('title').textContent=label(view);c.setAttribute('aria-busy','true');let root=el('div');try{
 if(view==='symbol'){let d=await api('symbol?key='+encodeURIComponent(selectedKey));symbolVisual(root,d)}
 else if(view==='services'){let d=await api('services');let g=add(root,'div',undefined,'atlas-grid');let x=panel(g,t('ارتباط سرویس‌ها','Service connectivity'),t('پروب مستقیم محلی','Direct local probe'),6);let top=add(x.c,'div');top.dataset.directTopology='1';directTopology(top,d);let y=panel(g,t('منابع سیستم','System resources'),t('اندازه‌گیری فعلی میزبان','Current host measurement'),6);let met=add(y.c,'div');met.dataset.infraMetrics='1';infraMetrics(met,d);jobsPanel(g,12);output(root,d.probe);for(let u of d.units){let r=add(root,'div',undefined,'unit '+(u.ActiveState==='activating'||(u.ActiveState==='active'&&u.Id.endsWith('.service')&&u.SubState==='running')?'running':''));r.dataset.unit=u.Id;let info=add(r,'div');add(info,'strong',u.Id);add(info,'p',`${u.ActiveState} / ${u.SubState} · ${u.Result??''} · ${u.UnitFileState??''}`,'unit-state muted');if(u.NextElapseUSecRealtime)add(info,'small',u.NextElapseUSecRealtime);let a=add(r,'div',undefined,'actions');if(me.role==='admin'&&u.LoadState==='loaded'&&!['portfolio-control-center.service','portfolio-control-gateway.service','portfolio-control-broker.service','portfolio-auth-bridge.service','mofid-auth-web.service'].includes(u.Id))for(let cmd of (u.Id.endsWith('.timer')?['start','stop','restart','enable','disable']:['start','stop','restart'])){if(cmd==='stop'&&['portfolio-wal-keeper.service','mofid-browser.service'].includes(u.Id))continue;button(a,cmd,async()=>{if(!confirm(`${cmd} ${u.Id}?`))return;await perform('service',{action:cmd,unit:u.Id,confirm:u.Id});render()})}if(me.role==='admin'&&!['portfolio-control-center.service','portfolio-control-gateway.service','portfolio-control-broker.service','portfolio-auth-bridge.service','mofid-auth-web.service'].includes(u.Id)){button(a,t('تحلیل خطا','Log summary'),async()=>{let z=await api('journal-summary?unit='+encodeURIComponent(u.Id));output(r,z)})}}}
 else if(view==='portfolio'){add(root,'h2',t('گزارش ذخیره‌شده مفید','Cached Mofid report'));add(root,'p',t('این حساب مشترک مدیریتی است؛ قیمت زنده تأیید نشده است.','This is the administrative broker account; live prices are not verified.'),'muted');action(root,t('درخواست به‌روزرسانی','Request refresh'),'refresh_mofid');let d=await api('portfolio');portfolioVisual(root,d)}
 else if(view==='mcp_tools'){let d=await api('mcp-tools');card(root,t('ابزارهای ثبت‌شده','Registered tools'),d.count);for(let x of d.tools||[]){let z=add(root,'details');add(z,'summary',x.name);tree(z,x)}}
 else if(view==='auth'){add(root,'h2',t('مرکز ورود مفید','Mofid authentication center'));add(root,'p',t('موتور اصلی مفید حفظ شده است. رمز و OTP در لاگ ذخیره نمی‌شوند.','The existing authentication engine is retained. Passwords and OTPs are not logged.'));action(root,t('شروع ورود / اتصال مجدد','Start authentication / reconnect'),'start_auth');button(root,t('بررسی وضعیت','Check status'),()=>render());try{let d=await api('auth-status');card(root,'Authentication',d.status);if(d.status==='AUTHENTICATED'){button(root,t('فعال‌سازی جمع‌آوری خودکار داده','Enable automatic data collection'),async()=>{if(confirm(t('تایمرهای جمع‌آوری فعال شوند؟','Enable collection timers?'))){let r=await perform('collection',{action:'enable'});if(r)output(root,r)}})}if(d.status==='OTP_REQUIRED'&&d.challenge){formAction(root,t('تأیید کد پیامک','Confirm SMS code'),[['otp','password',t('کد OTP','OTP code')]],'otp',x=>({...x,challenge:d.challenge}),()=>render())}else if(d.status==='CREDENTIALS_UNAVAILABLE'){button(root,t('تنظیم رمز مفید','Configure broker credentials'),()=>navigate('settings'))}}catch(e){add(root,'p',e.message,'danger')}}
 else if(view==='users'){let users=await api('users');for(let u of users){let r=add(root,'div',undefined,'row');add(r,'span',u.name);add(r,'span',u.role+(u.mfa_enabled?' · MFA':''));button(r,t('تغییر رمز/نقش','Rotate password/role'),()=>{let f=add(root,'form');add(f,'h3',u.name);field(f,'new_password','password',t('رمز جدید','New password'),4);select(f,'role',['viewer','analyst','operator','admin']).value=u.role;add(f,'button',t('ذخیره','Save'));f.onsubmit=async e=>{e.preventDefault();try{await perform('rotate-user',{name:u.name,...Object.fromEntries(new FormData(f))});if(u.name===me.name)location.reload();else render()}catch(e){notice(e.message,'danger')}}})}let f=add(root,'form');add(f,'h3',t('کاربر جدید','New user'));field(f,'name');field(f,'password','password',t('رمز جدید','New password'),4);select(f,'role',['viewer','analyst','operator','admin']);let mf=add(f,'label',t('ورود دومرحله‌ای (اختیاری)','Two-factor authentication (optional)'));let mc=add(mf,'input');mc.type='checkbox';add(f,'button',t('ساخت کاربر','Create user'));f.onsubmit=async e=>{e.preventDefault();let password=await reauth();if(!password)return;try{let r=await api('users',{...Object.fromEntries(new FormData(f)),admin_password:password,mfa_enabled:mc.checked});if(r.mfa_setup_secret)setupMFA(r.mfa_setup_secret);f.reset();render()}catch(e){notice(e.message,'danger')}}}
 else if(view==='settings'){let d=await api('settings');output(root,d);for(let [k,v] of Object.entries(d.values)){let f=add(root,'form');add(f,'h3',k);let i=field(f,'value','number');i.value=v;add(f,'button',t('ذخیره','Save'));f.onsubmit=async e=>{e.preventDefault();try{await perform('settings',{key:k,value:Number(i.value)});render()}catch(e){notice(e.message,'danger')}}}formAction(root,t('تعویض اطلاعات ورود مفید','Rotate Mofid credentials'),[['broker_username','text','Mofid username'],['broker_password','password','Mofid password']],'credentials',null,()=>render());let keys=d.managed_configuration?.tunnel_secret_keys||[];if(keys.length){let f=add(root,'form');add(f,'h3',t('تعویض Token تونل','Rotate tunnel token'));select(f,'key',keys);field(f,'secret','password',t('Token جدید','New token'));add(f,'button',t('اعتبارسنجی و تعویض','Validate and rotate'));f.onsubmit=async e=>{e.preventDefault();try{await perform('tunnel-secret',Object.fromEntries(new FormData(f)));f.reset()}catch(e){notice(e.message,'danger')}}}add(root,'p',t('تغییر گواهی، آدرس عمومی، کلید SSH و ثبت مجدد Tunnel از عملیات امن مدیریتی میزبان است.','TLS certificate, public origin, SSH keys and tunnel enrollment are controlled host operations.'),'muted')}
 else if(view==='account'){formAction(root,t('تغییر رمز پنل','Change panel password'),[['new_password','password',t('رمز جدید','New password'),4]],'password',null,()=>location.reload())}
 else if(view==='audit'||view==='errors'){let d=await api(view);button(root,t('دانلود JSON','Download JSON'),()=>{let url=URL.createObjectURL(new Blob([JSON.stringify(d,null,2)],{type:'application/json'}));let a=el('a');a.href=url;a.download=view+'.json';a.click();URL.revokeObjectURL(url)});for(let x of d){let r=add(root,'div',undefined,'unit');let g=add(r,'div');add(g,'strong',new Date(x.at*1000).toLocaleString());tree(g,x)}}
 else if(view==='search'){let q=$('search').value,n=q.toLowerCase();let groups=add(root,'div',undefined,'chart-toolbar');for(let b of $('nav').querySelectorAll('button[data-view]'))if(q&&(b.textContent.includes(q)||b.dataset.view.includes(n)))button(groups,b.textContent,()=>navigate(b.dataset.view));let d=await api('search?q='+encodeURIComponent(q)+'&offset='+searchOffset);let g=add(root,'div',undefined,'atlas-grid'),x=panel(g,t('نمادها','Market explorer'),`${fmt(d.total)} ${t('نماد','symbols')}`,12);for(let service of d.services||[])button(x.tools,service,()=>navigate('services'));table(x.c,d.items,[[t('نماد','Symbol'),symbolLink],['ISIN',s=>s.isin||s.key],[t('نوع دارایی','Asset group'),s=>s.asset_group],[t('نام','Name'),s=>s.name||s.company_name||'—']]);let nav=add(x.c,'div',undefined,'chart-toolbar');if(searchOffset>0)button(nav,t('قبلی','Previous'),()=>{searchOffset=Math.max(0,searchOffset-(d.items.length||100));render()});if(searchOffset+d.items.length<d.total)button(nav,t('بعدی','Next'),()=>{searchOffset+=d.items.length;render()})}
 else {data=await api('overview');showMeta(data.meta);if(view==='overview'){overviewVisual(root,data)}else if(view==='market'){let g=add(root,'div',undefined,'atlas-grid');let x=panel(g,t('پوشش بازار','Market coverage'),t('داده آخرین Snapshot','Latest snapshot'),5);let z=add(x.c,'div');z.dataset.coverage='1';coverageContent(z,data.sections.market||{});scannerPanel(g,7);heatPanel(g,'30',12);if(['admin','operator'].includes(me.role))jobsPanel(g,12);output(root,data.sections.market||{})}else{detailVisual(root,view,data.sections[view]||{})}}
 if(id===seq){c.replaceChildren(root);if(['overview','market'].includes(view))livePoll();if(['overview','market','services'].includes(view))pollInfrastructure()}
 }catch(e){if(id===seq){c.replaceChildren();add(c,'p',e.message,'danger');button(c,t('تلاش مجدد','Retry'),()=>render())}}finally{if(id===seq)c.setAttribute('aria-busy','false')}}
function setLanguage(){document.documentElement.lang=lang;document.documentElement.dir=lang==='fa'?'rtl':'ltr';localStorage.setItem('cc-lang',lang);$('search').placeholder=t('جستجوی نماد، ISIN، بخش‌ها · Ctrl+K','Search symbols, ISIN, modules · Ctrl+K');$('logout').textContent=t('خروج','Logout');$('theme').textContent=t('تم','Theme');if(me){nav();render()}}
async function enter(){try{me=await api('me');$('login').hidden=true;$('shell').hidden=false;$('identity').textContent=me.name+' · '+me.role;setLanguage();navigate('overview');clearInterval(refreshTimer);refreshTimer=setInterval(()=>{if(me&&!document.querySelector('dialog[open]')){if(['overview','market'].includes(view))pollOverview();if(['overview','market','services'].includes(view))pollInfrastructure()}},1000*(me.refresh_seconds||15))}catch{me=null;$('login').hidden=false;$('shell').hidden=true}}
$('loginform').onsubmit=async e=>{e.preventDefault();try{await api('login',Object.fromEntries(new FormData(e.target)));e.target.reset();enter()}catch(e){$('loginerror').textContent=e.message}};
$('logout').onclick=async()=>{try{await api('logout',{})}finally{location.reload()}};
$('theme').onclick=()=>{document.body.classList.toggle('light');localStorage.setItem('cc-theme',document.body.classList.contains('light')?'light':'dark')};if(localStorage.getItem('cc-theme')==='light')document.body.classList.add('light');$('language').onclick=()=>{lang=lang==='fa'?'en':'fa';setLanguage()};
let timer;$('search').oninput=()=>{clearTimeout(timer);searchOffset=0;timer=setTimeout(()=>navigate('search'),250)};document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();$('search').focus()}});$('menu-toggle').onclick=()=>document.body.classList.toggle('menu-open');$('refresh-now').onclick=()=>render();setLanguage();enter();
CC_EMBED_6_END
cat > test.py <<'CC_EMBED_7_END'
"""Synthetic, isolated integration tests. No connection to the real broker."""
import sqlite3,os,tempfile,subprocess,sys,time,json,urllib.request,urllib.error,http.cookiejar,socket,socketserver,threading,ssl,shutil,hashlib,stat
from pathlib import Path
BASE=Path(__file__).parent
class Mock(socketserver.StreamRequestHandler):
 def handle(self):
  raw=self.rfile.readline(8192);d=json.loads(raw);a=d.get('action')
  if a=='candles':r=broker.candles(d.get('isin'),d.get('limit'))
  elif a=='status':r={'status':'OTP_REQUIRED','form_token':'synthetic-challenge'}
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
 broker.MARKET_DB=p/'market.db'
 with sqlite3.connect(broker.MARKET_DB) as c:
  c.execute('CREATE TABLE daily_candles(isin TEXT,candle_time INTEGER,adjusted INTEGER,open REAL,high REAL,low REAL,close REAL,volume REAL)')
  for i in range(160):
   price=1000+i*4+(i%11)*8;c.execute('INSERT INTO daily_candles VALUES(?,?,?,?,?,?,?,?)',('IRTEST000001',1700000000+86400*i,1,price,price+40,price-30,price+12,100000+i*300))
  c.execute('INSERT INTO daily_candles VALUES(?,?,?,?,?,?,?,?)',('IRTEST000001',1800000000,1,0,1,0,0,0))
 assert len(broker.candles('IRTEST000001',120)['candles'])==119
 try:broker.candles("' OR 1=1 --",120)
 except ValueError:pass
 else:raise AssertionError('Invalid candle query accepted')
 snap=p/'latest.json';snap.write_text(json.dumps({'version':'1.31.0','generated_epoch':time.time(),'generated_at':'TEST','status':'OK','sections':{'market':{'status':'OK','universe_symbols':2,'history_ready':1,'stored_adjusted_candles':120},'health':{'status':'OK'}},'symbols':{'IRTEST000001':{'symbol':'كيان','isin':'IRTEST000001','asset_group':'EQUITY','research':{'candle_count':160,'last_candle_date':'2026-12-09','return_statistics':{'windows':{'30':{'status':'VALID','observations':30,'cumulative_return_percent':13.5,'positive_days':21,'negative_days':8,'flat_days':1},'90':{'status':'VALID','observations':90,'cumulative_return_percent':26.5}}}}},'IRTEST2':{'symbol':'نمونه','isin':'IRTEST2'}},'operational_trade_levels':{}}))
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
  req('/api/login',{'name':'viewer','password':pw});v=req('/api/me');assert v['role']=='viewer';assert 'health' not in req('/api/overview')['sections'];assert req('/api/search?q=%DA%A9%DB%8C%D8%A7%D9%86')['items'][0]['key']=='IRTEST000001';assert req('/api/search')['total']==2
  assert req('/api/market-map?window=30')['items'][0]['return_percent']==13.5;assert len(req('/api/candles?key=IRTEST000001&limit=120')['candles'])==119;req('/api/candles?key=IRTEST000001&limit=999',expected=400);req('/api/candles?key=IRTEST000002',expected=400);print('REAL_SQLITE_READ_ONLY_CANDLE_AND_MAP_FIXTURE: PASS')
  for path in ('services','users','portfolio','auth-status','mcp-tools','settings','errors','audit'):req('/api/'+path,expected=403)
  req('/api/browser',{'action':'start_auth','password':pw},v['csrf'],expected=403);req('/api/service',{'action':'restart','unit':'portfolio-mcp.service'},v['csrf'],expected=403);req('/api/logout',{},v['csrf']);req('/api/me',expected=401)
  code=server.totp(seed,int(time.time()//30));req('/api/login',{'name':'admin','password':pw,'mfa':code});a=req('/api/me');csrf=a['csrf'];req('/api/login',{'name':'admin','password':pw,'mfa':code},expected=401,client=opener())
  req('/api/users',{'name':'analyst','password':pw,'role':'analyst'},expected=403);req('/api/users',{'name':'analyst','password':pw,'role':'analyst'},csrf,expected=403);req('/api/users',{'name':'analyst','password':pw,'role':'analyst','admin_password':pw},csrf,expected=201)
  req('/api/users',{'name':'simpleoperator','password':'a1B2','role':'operator','admin_password':pw},csrf,expected=201);cl=opener();req('/api/login',{'name':'simpleoperator','password':'a1B2'},client=cl);assert req('/api/me',client=cl)['role']=='operator'
  req('/api/service',{'unit':'bad.service','action':'restart','confirm':'bad.service','password':pw},csrf,expected=400)
  assert req('/api/symbol?key=IRTEST000001')['research']['isin']=='IRTEST000001';assert req('/api/settings')['managed_configuration']['tunnel_secret_keys']==['TUNNEL_TOKEN']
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
    browser=playwright.chromium.launch(executable_path='/usr/lib/chromium/chromium' if Path('/usr/lib/chromium/chromium').exists() else shutil.which('chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu','--no-zygote','--single-process']);page=browser.new_page(viewport={'width':1280,'height':900});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.goto(origin);page.locator('input[name=name]').fill('browseradmin');page.locator('input[name=password]').fill(pw);page.locator('details summary').click();page.locator('input[name=mfa]').fill(server.totp(seed2,int(time.time()//30)));page.locator('#loginform button').click();page.locator('#shell').wait_for(state='visible');page.locator('#content .card').first.wait_for();page.locator('.heat-cell').first.wait_for();page.locator('svg .candle').first.wait_for();page.screenshot(path=os.environ.get('CC_DASHBOARD_SCREENSHOT','/tmp/cc-modern-dashboard-test.png'));page.locator('#search').fill('کیان');page.get_by_text('كيان',exact=True).first.wait_for();page.get_by_text('كيان',exact=True).first.click();page.locator('svg .candle').first.wait_for();page.screenshot(path=os.environ.get('CC_SYMBOL_SCREENSHOT','/tmp/cc-modern-symbol-test.png'));page.locator('nav button[data-view=auth]').click();page.get_by_text('OTP_REQUIRED',exact=True).wait_for();page.locator('nav button[data-view=settings]').click();page.get_by_text('refresh_seconds',exact=True).first.wait_for();page.locator('#language').click();assert page.locator('html').get_attribute('dir')=='ltr';page.locator('nav button[data-view=overview]').click();page.locator('#content .card').first.wait_for();page.locator('#theme').click();assert page.locator('body').get_attribute('class')=='light';page.locator('#theme').click();page.screenshot(path=os.environ.get('CC_SCREENSHOT','/tmp/cc-browser-test.png'));assert not errors,errors;browser.close()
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
if [[ ${1:-} == --upgrade || ( $# -eq 0 && ${CC_RECOVER_PRE_ENROLL:-0} != 1 && -f /etc/portfolio-control-center/migration.json && -f /opt/portfolio-control-center/server.py ) ]]; then
 PHASE=UPGRADE_PREFLIGHT
 [[ $EUID -eq 0 && -t 0 ]] || { echo 'Run as root in an interactive terminal'; exit 1; }
 source /etc/os-release
 [[ $ID == ubuntu && $(ps -p 1 -o comm=) == systemd ]]
 APP=/opt/portfolio-control-center; CFG=/etc/portfolio-control-center; STATE=/var/lib/portfolio-control-center
 BACK=/var/backups/portfolio-control-center; LOGDIR=/var/log/portfolio-control-center
 NEW=(portfolio-control-center.service portfolio-control-broker.service portfolio-auth-bridge.service portfolio-control-gateway.service)
 for u in "${NEW[@]}"; do systemctl is-active --quiet "$u"; done
 [[ $(systemctl is-active mofid-auth-web.service || true) != active ]]
 for p in "$APP" "$CFG" "$STATE" "$BACK" "$LOGDIR" /usr/local/sbin/portfolio-control-admin; do [[ -e $p && ! -L $p ]]; done
 for f in server.py broker.py bridge.py admin.py index.html style.css app.js test.py; do [[ -f $APP/$f && ! -L $APP/$f ]]; done
 HOST=$(sed 's|^https://||;s|/$||' "$CFG/origin")
 echo "Existing Control Center detected. Only Control Center API and restricted Broker will restart. Core, MCP, tunnel, TLS, users and data are preserved."
 read -rp 'Type YES to upgrade the existing UI: ' consent
 [[ $consent == YES ]] || exit 1
 /usr/bin/python3 -m py_compile *.py
 /usr/bin/python3 test.py
 if command -v node >/dev/null; then node --check app.js; fi
 PHASE=UPGRADE_BACKUP
 install -d -m 700 "$BACK" "$LOGDIR"
 B=$(mktemp -d "$BACK/atlas-upgrade-XXXXXX"); chmod 700 "$B"
 LOG="$LOGDIR/upgrade-$(date -u +%Y%m%dT%H%M%SZ).log"; install -m 600 /dev/null "$LOG"
 exec > >(tee -a "$LOG") 2>&1
 echo "UPGRADE_BACKUP: $B"
 for f in server.py broker.py bridge.py admin.py index.html style.css app.js test.py; do cp -a -- "$APP/$f" "$B/$f"; done
 cp -a /usr/local/sbin/portfolio-control-admin "$B/admin-command"
 /usr/bin/python3 - "$STATE/users.db" "$B/users.db" <<'PYBACK'
import sqlite3,sys,os
from pathlib import Path
src,dst=map(Path,sys.argv[1:]);assert src.is_file()
with sqlite3.connect(src.as_uri()+'?mode=ro',uri=True) as a,sqlite3.connect(dst) as b:
 a.backup(b);assert b.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
os.chmod(dst,0o600)
PYBACK
 restore_ui(){
  local rc=$1
  trap - ERR INT TERM;set +e
  echo "ATLAS_UPGRADE_FAILED phase=$PHASE rc=$rc log=$LOG; restoring previous UI files"
  journalctl -u portfolio-control-center.service -u portfolio-control-broker.service -n 40 --no-pager
  systemctl stop portfolio-control-center.service portfolio-control-broker.service
  for f in server.py broker.py bridge.py admin.py index.html style.css app.js test.py; do cp -a -- "$B/$f" "$APP/$f"; done
  cp -a "$B/admin-command" /usr/local/sbin/portfolio-control-admin
  rm -rf -- "$APP/__pycache__"
  systemctl start portfolio-control-broker.service portfolio-control-center.service
  systemctl is-active --quiet portfolio-control-center.service && echo 'UI_ROLLBACK: PASS' || echo 'UI_ROLLBACK: CHECK SERVICES'
  exit "$rc"
 }
 trap 'restore_ui $?' ERR
 trap 'restore_ui 130' INT TERM
 PHASE=UPGRADE_FILES
 systemctl stop portfolio-control-center.service portfolio-control-broker.service
 for f in server.py broker.py bridge.py admin.py index.html style.css app.js test.py; do install -m 644 "$f" "$APP/$f"; done
 install -m 755 admin.py /usr/local/sbin/portfolio-control-admin
 rm -rf -- "$APP/__pycache__"
 systemctl start portfolio-control-broker.service portfolio-control-center.service
 PHASE=UPGRADE_ACCEPTANCE
 for i in $(seq 1 30); do if curl -fsS --max-time 2 -H "Host: $HOST" http://127.0.0.1:8765/healthz >/dev/null 2>&1; then break; fi; sleep 1; done
 for u in "${NEW[@]}"; do systemctl is-active --quiet "$u"; done
 /usr/bin/python3 - "$HOST" "$APP" <<'PYTLS'
import sys
sys.path.insert(0,sys.argv[2]);import admin
admin.wait_probe(sys.argv[1],admin.TLS/'server.crt');print('ATLAS_HTTPS_ACCEPTANCE: PASS')
PYTLS
 runuser -u portfolio-ui -g portfolio-ui -G portfolio-mcp -G mofid-browser -- /usr/bin/python3 - "$APP" "$HOST" <<'PYREAL'
import sys,json,ssl,secrets
sys.path.insert(0,sys.argv[1]);import server,admin
host=sys.argv[2];s=server.snapshot();print('ATLAS_REAL_SNAPSHOT: PASS',len(s['symbols']))
assert server.browser_call('status').get('status')=='OK';print('ATLAS_BROWSER_IPC: PASS')
assert server.auth_state().get('status') not in ('UNKNOWN','AUTH_IPC_UNAVAILABLE');print('ATLAS_AUTH_IPC: PASS')
assert server.broker_request({'action':'invalid'})['ok'] is False
name='atlas-smoke-'+secrets.token_hex(4);pw=secrets.token_urlsafe(32);server.init();server.useradd(name,pw,'viewer')
try:
 ctx=ssl.create_default_context(cafile='/etc/portfolio-control-center/public.crt')
 def req(method,path,body=None,cookie=None):
  c=admin.LocalTLS(host,443,context=ctx,timeout=20);headers={'Origin':'https://'+host}
  if body is not None:headers['Content-Type']='application/json'
  if cookie:headers['Cookie']=cookie
  try:
   c.request(method,path,body=json.dumps(body) if body is not None else None,headers=headers);r=c.getresponse();raw=r.read();return r.status,(json.loads(raw) if r.getheader('Content-Type','').startswith('application/json') else raw),r.getheader('Set-Cookie')
  finally:c.close()
 assert req('GET','/api/overview')[0]==401
 assert req('GET','/api/market-map')[0]==401
 status,d,cookie=req('POST','/api/login',{'name':name,'password':pw});assert status==200 and cookie and 'Secure' in cookie and 'HttpOnly' in cookie;cookie=cookie.split(';',1)[0]
 assert req('GET','/api/portfolio',cookie=cookie)[0]==403
 assert req('GET','/api/overview',cookie=cookie)[0]==200
 status,m,_=req('GET','/api/market-map?window=30',cookie=cookie);assert status==200 and isinstance(m['items'],list);print('ATLAS_REAL_HEATMAP: PASS',len(m['items']))
 pick=next((k for k,v in s['symbols'].items() if v.get('historical_available')),None)
 if pick:
  status,d,_=req('GET','/api/candles?key='+pick+'&limit=90',cookie=cookie);assert status==200 and d['candles'],(status,d.get('status') if isinstance(d,dict) else None);print('ATLAS_REAL_CANDLES: PASS',pick,len(d['candles']))
 else:print('ATLAS_REAL_CANDLES: NO_HISTORY_YET')
 assert b'Portfolio Monitor | Atlas' in req('GET','/')[1]
 assert b'Atlas: all charts' in req('GET','/app.js')[1]
 print('ATLAS_HTTPS_LOGIN_RBAC_ASSETS: PASS')
finally:
 with server.db() as c:c.execute('DELETE FROM sessions WHERE name=?',(name,));c.execute('DELETE FROM users WHERE name=?',(name,))
PYREAL
 trap - ERR INT TERM
 echo "CONTROL_CENTER_ATLAS_UPGRADE: PASS"
 echo "HTTPS: https://$HOST/"
 echo "BACKUP: $B"
 echo "LOG: $LOG"
 echo 'Reload browser. Actual browser rendering and provider sessions remain separate acceptance checks.'
 exit 0
fi
[[ $# -eq 0 ]] || { echo 'Usage: bash installer.sh [--upgrade|--self-test|--extract /absolute/path]'; exit 2; }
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
if [[ ! -d /opt/mofid-agent && ! -d /opt/portfolio-mcp && ! -e /usr/local/bin/portfolio ]]; then
 PHASE=FRESH_PREREQUISITES
 apt-get update
 DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l apt-get install -y ca-certificates curl git python3 iproute2 openssl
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
 NEEDRESTART_MODE=l bash /usr/local/src/mofid-mcp/install.sh
 # A fresh host has no market history yet. Ask the real status publisher to build its first snapshot.
 for _ in $(seq 1 30); do
  [[ -f /var/lib/portfolio-status/latest.json && -S /run/mofid-browser/browser.sock && -S /run/mofid-auth/auth.sock ]] && break
  if [[ $(systemctl show -p ActiveState --value portfolio-status.service) != activating ]]; then systemctl start --no-block portfolio-status.service || true; fi
  sleep 3
 done
 [[ -f /var/lib/portfolio-status/latest.json ]] || { journalctl -u portfolio-status.service -n 30 --no-pager; echo 'Fresh core installed but first snapshot unavailable; see status publisher diagnostics.'; exit 1; }
 echo 'FRESH_CORE_SNAPSHOT: PASS'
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
  if ! DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l apt-get install -y nginx python3-cryptography; then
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
runuser -u portfolio-ui -g portfolio-ui -G portfolio-mcp -G mofid-browser -- /usr/bin/python3 - "$APP" "$HOST" <<'PY'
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
 status,d,_=req('GET','/api/market-map?window=30',cookie=cookie);assert status==200 and isinstance(d['items'],list);print('REAL_HEATMAP_API: PASS',len(d['items']))
 snap=server.snapshot();pick=next((k for k,v in snap['symbols'].items() if v.get('historical_available')),None)
 if pick:
  status,d,_=req('GET','/api/candles?key='+pick+'&limit=90',cookie=cookie);assert status==200 and d['candles'];print('REAL_CANDLE_API: PASS',len(d['candles']))
 else:print('REAL_CANDLE_API: NO_HISTORY_YET')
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
echo 'Fresh host: sign in to panel, Settings > Mofid credentials, Mofid login, complete OTP if requested, then enable automatic collection. External tunnel requires authorized enrollment.'
)
