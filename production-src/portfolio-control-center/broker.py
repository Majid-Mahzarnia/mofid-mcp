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
