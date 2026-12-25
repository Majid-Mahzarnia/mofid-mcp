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
