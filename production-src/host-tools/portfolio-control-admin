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
