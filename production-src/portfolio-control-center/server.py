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
PANEL_ORIGINS={HOST.lower(): ORIGIN, '192.0.2.1': 'https://192.0.2.1', 'atlas.example.com': 'https://atlas.example.com'}
PANEL_ORIGINS[HOST.lower()]=ORIGIN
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
def final_decision_view(d,now):
    import datetime as dt
    reasons=set("ACTUAL_FEES_UNVERIFIED ASSUMED_ROUND_TRIP_COST_EXCEEDS_LOSS_LIMIT CAPITAL_LOSS_LIMIT_NOT_ESTABLISHED EXECUTION_UNVERIFIED FORECAST_UNCALIBRATED FUNDAMENTAL_SCORING_UNVALIDATED INDEPENDENT_HOLDOUT_UNVERIFIED MONEY_FLOW_FINALITY_UNVERIFIED MONTHLY_FINAL_OUTCOMES_UNRESOLVED MONTHLY_SAMPLE_FLOOR_NOT_MET NO_VALID_MONEY_FLOW_OBSERVATIONS NO_VERIFIED_RAW_CANDLE_SERIES OFFICIAL_MARKET_REGIME_UNVERIFIED POINT_IN_TIME_UNIVERSE_UNVERIFIED MARKET_ASOF_MISMATCH STALE_RESEARCH_INPUT".split())
    locals_allowed=set("EXECUTION_PRICE_EVIDENCE_INCOMPLETE FIVE_SESSION_FLOW_INCOMPLETE ENTRY_GEOMETRY_UNAVAILABLE TECHNICAL_FEATURES_UNAVAILABLE".split())
    def check(v):
        if not v:raise ValueError("INVALID_FINAL_EVIDENCE")
    def count(v,limit=100000000):
        check(type(v) is int and 0<=v<=limit);return v
    def timestamp(v):
        x=dt.datetime.fromisoformat(v);check(x.tzinfo is not None);return x
    check(d["schema_version"] in ("capital.final-decision.1","capital.final-decision-public.1"))
    check(d["status"]=="RESEARCH_ONLY" and d["decision"]=="NO_TRADE" and d["forecast_status"]=="UNKNOWN" and d["trade_actions_available"] is False and d["ranking_eligible"] is False and d["strategy_approved"] is False and d["independent_holdout_verified"] is False)
    check(count(d["validated_candidates"])==0 and d["final_ranking"]==[])
    generated=timestamp(d["generated_at"])
    check(generated<=now)
    if d["schema_version"]=="capital.final-decision.1":
        sources=d["source_meta"]
        check(set(sources)=={"downside","context","readiness","entry","replay","fundamental"})
        times=[timestamp(x["generated_at"]) for x in sources.values()]
        check(all(x<=generated for x in times))
        oldest=min(times)
    else:oldest=timestamp(d["oldest_source_at"])
    check(oldest<=generated)
    if (now-oldest).total_seconds()>48*3600:
        return {"schema_version":"capital.final-decision-public.1","status":"STALE","decision":"NO_TRADE","forecast_status":"UNKNOWN","trade_actions_available":False}
    n=count(d["universe"],10000);check(n>0)
    check(d["market_asof_aligned"] is True)
    day=dt.date.fromisoformat(d["market_asof"])
    check(day<=now.astimezone(dt.timezone(dt.timedelta(hours=3,minutes=30))).date())
    b=d["blocking_reasons"];check(isinstance(b,list) and 0<len(b)<=len(reasons) and len(set(b))==len(b) and set(b)<=reasons)
    lc=d["local_blocker_counts"];check(isinstance(lc,dict) and set(lc)<=locals_allowed)
    lc={k:count(v,n) for k,v in lc.items()}
    rep={}
    check(set(d["replay"])=={"5","10","15","20","22"})
    for h,v in d["replay"].items():
        total=count(v["blocks"],3000);parts=v["split"]
        check(isinstance(parts,list) and len(parts)==3 and sum(count(x,3000) for x in parts)==total and type(v["sample_floor_met"]) is bool)
        final={}
        for name in ("BASE_COST","HIGH_COST"):
            s=v["final"][name];z={k:count(s[k],3000) for k in ("resolved","unresolved","loss_gt_1","above_10")}
            check(z["resolved"]+z["unresolved"]==parts[2] and z["loss_gt_1"]+z["above_10"]<=z["resolved"])
            final[name]=z
        rep[h]={"blocks":total,"split":parts,"sample_floor_met":v["sample_floor_met"],"final":final}
    check(count(d["fundamental_scoring_eligible"])==0)
    return {"schema_version":"capital.final-decision-public.1","status":"RESEARCH_ONLY","decision":"NO_TRADE","forecast_status":"UNKNOWN",
        "trade_actions_available":False,"ranking_eligible":False,"strategy_approved":False,"independent_holdout_verified":False,
        "generated_at":generated.isoformat(),"oldest_source_at":oldest.isoformat(),"market_asof":day.isoformat(),"market_asof_aligned":True,
        "universe":n,"validated_candidates":0,"final_ranking":[],"blocking_reasons":sorted(b),"local_blocker_counts":lc,
        "fundamental_reports":count(d["fundamental_reports"]),"fundamental_scoring_eligible":0,
        "raw_candle_rows":count(d["raw_candle_rows"]),"valid_money_flow_observations":count(d["valid_money_flow_observations"]),"replay":rep}

def read_final_decision(path=None,now=None,required_uid=0):
    import datetime as dt,json,os,stat
    from pathlib import Path
    path=Path(path) if path is not None else Path("/var/lib/portfolio-capital-public/final-decision.json")
    unavailable={"schema_version":"capital.final-decision-public.1","status":"UNAVAILABLE","decision":"NO_TRADE","forecast_status":"UNKNOWN","trade_actions_available":False}
    try:
        s=path.parent.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid!=required_uid or s.st_mode&0o022:return unavailable
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as f:
            s=os.fstat(f.fileno())
            if not stat.S_ISREG(s.st_mode) or s.st_uid!=required_uid or s.st_mode&0o022 or not 0<s.st_size<=65536:return unavailable
            raw=f.read(65537)
        if len(raw)>65536:return unavailable
        d=json.loads(raw)
        if d["schema_version"]!="capital.final-decision-public.1":return unavailable
        return final_decision_view(d,now or dt.datetime.now(dt.timezone.utc))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):return unavailable

def tsetmc_progress_view(d,now):
    import datetime as dt,math
    schema="capital.tsetmc.progress.1"
    def check(ok):
        if not ok:raise ValueError("INVALID_TSETMC_PROGRESS")
    def count(v,limit):
        check(type(v) is int and 0<=v<=limit);return v
    def ts(v):
        x=dt.datetime.fromisoformat(v);check(x.tzinfo is not None);return x
    safe={"schema_version":schema,"status":"UNAVAILABLE","decision":"NO_TRADE","ranking_eligible":False,
        "raw_basis_verified":False,"flow_finality_verified":False,"trade_actions_available":False}
    check(d["schema_version"]==schema and d["decision"]=="NO_TRADE" and all(d[k] is False for k in ("ranking_eligible","raw_basis_verified","flow_finality_verified","trade_actions_available")))
    generated=ts(d["generated_at"]);expires=ts(d["expires_at"])
    check(generated<=now and expires-generated==dt.timedelta(seconds=180))
    if now>expires:return {**safe,"status":"STALE"}
    status=d["status"]
    check(status in ("UNAVAILABLE","SNAPSHOT_TRANSITION","BLOCKED_REVIEW","CATALOG_STALE","RUNNING_OR_INTERRUPTED","HOLD_REVIEW_REQUIRED","TRANSITION_REVIEW","FLOW_LEDGER_REVIEW","INITIAL_QUEUE_EXHAUSTED","STATE_REVIEW","PENDING","CATALOG_PROOF_REVIEW"))
    out={**safe,"status":status,"generated_at":generated.isoformat(),"expires_at":expires.isoformat()}
    if status in ("UNAVAILABLE","SNAPSHOT_TRANSITION"):return out
    check(count(d["universe"],609)==609 and count(d["mapped"],600)==600 and count(d["missing_mapping"],9)==9)
    p=d["price"]
    price={k:count(p[k],600) for k in ("completed","quarantined","pending","running","blocked")}
    check(sum(price.values())==600 and price["running"]<=1)
    price["candidate_days"]=count(p["candidate_days"],600*190)
    check(price["candidate_days"]<=price["completed"]*190)
    for k in ("requests_total","requests_captured","requests_in_flight"):price[k]=count(p[k],3000)
    check(price["requests_captured"]+price["requests_in_flight"]<=price["requests_total"] and price["requests_in_flight"]<=1)
    pct=round(100*(price["completed"]+price["quarantined"])/600,4)
    check(type(p["processed_percent"]) in (int,float) and math.isfinite(p["processed_percent"]) and abs(p["processed_percent"]-pct)<=0.00005)
    price["processed_percent"]=pct
    flow=None
    if d["flow"] is not None:
        f=d["flow"];flow={k:count(f[k],600) for k in ("completed","review","pending")}
        check(sum(flow.values())==price["completed"] and flow["completed"]>=3)
        flow["matched_days"]=count(f["matched_days"],600*190)
        check(flow["matched_days"]<=(flow["completed"]+flow["review"])*190)
        flow["network_requests"]=count(f["network_requests"],1200)
        check(flow["network_requests"]==2*(flow["completed"]+flow["review"]-3))
        flow["archive_bytes"]=count(f["archive_bytes"],6*1024**3)
    c=d["catalog"];captured=ts(c["captured_at"]);age=(generated-captured).total_seconds()
    check(age>=0 and count(c["age_seconds"],10**10)==int(age) and type(c["fresh"]) is bool and c["fresh"]==(age<=172800))
    seq=c["refresh_sequence_verified"]
    if seq is not None:count(seq,8)
    hold=d["hold"];check(hold in ("NONE","RUN_OR_INTERRUPTION","EXHAUSTED","REVIEW"))
    return {**out,"universe":609,"mapped":600,"missing_mapping":9,"price":price,"flow":flow,
        "catalog":{"captured_at":captured.isoformat(),"age_seconds":int(age),"refresh_sequence_verified":seq,"fresh":c["fresh"]},"hold":hold}

def read_tsetmc_progress(path=None,now=None,required_uid=0):
    import datetime as dt,json,os,stat
    from pathlib import Path
    path=Path(path) if path is not None else Path("/var/lib/portfolio-tsetmc-public/latest.json")
    unavailable={"schema_version":"capital.tsetmc.progress.1","status":"UNAVAILABLE","decision":"NO_TRADE",
        "ranking_eligible":False,"raw_basis_verified":False,"flow_finality_verified":False,"trade_actions_available":False}
    try:
        s=path.parent.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid!=required_uid or s.st_mode&0o022:return unavailable
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as f:
            s=os.fstat(f.fileno())
            if not stat.S_ISREG(s.st_mode) or s.st_uid!=required_uid or s.st_mode&0o022 or not 0<s.st_size<=16384:return unavailable
            raw=f.read(16385)
        if len(raw)>16384:return unavailable
        return tsetmc_progress_view(json.loads(raw),now or dt.datetime.now(dt.timezone.utc))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):return unavailable

def capital_dashboard():
 import datetime,stat
 unavailable={'schema_version':'capital.dashboard.1','status':'UNAVAILABLE','decision':'NO_TRADE','forecast_status':'UNKNOWN','trade_actions_available':False}
 progress=read_tsetmc_progress()
 unavailable['tsetmc_progress']=progress
 path=Path(os.environ.get('CC_CAPITAL_TEST_SUMMARY','/var/lib/portfolio-capital-public/latest.json')) if TEST else Path('/var/lib/portfolio-capital-public/latest.json')
 try:
  fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
  with os.fdopen(fd,'rb') as f:
   info=os.fstat(f.fileno())
   if not stat.S_ISREG(info.st_mode) or info.st_size>8*1024*1024 or info.st_mode&0o022 or (not TEST and info.st_uid!=0):return unavailable
   raw=f.read(8*1024*1024+1)
  if len(raw)>8*1024*1024:return unavailable
  d=json.loads(raw)
  if d.get('schema_version')!='capital.dashboard.1' or d.get('status')!='RESEARCH_ONLY' or d.get('model_version')!='0.3.0-research' or d.get('decision')!='NO_TRADE' or d.get('trade_actions_available') is not False or d.get('forecast_status')!='UNKNOWN':return unavailable
  stamp=datetime.datetime.fromisoformat(d['generated_at'])
  age=(datetime.datetime.now(datetime.timezone.utc)-stamp).total_seconds()
  if not 0<=age<=3600:return {**unavailable,'status':'STALE'}
  if not isinstance(d.get('rows'),list) or not 1<=len(d['rows'])<=10000:return unavailable
  d['final_decision']=read_final_decision()
  d['tsetmc_progress']=progress
  return d
 except (OSError,ValueError,TypeError,KeyError,AttributeError):return unavailable

def codal_progress():
 import datetime,pwd,stat
 unavailable={'schema_version':'capital.codal.progress.1','status':'UNAVAILABLE','decision':'NO_TRADE','ranking_eligible':False,'complete_six_month_coverage':False,'financial_values_verified':False,'trade_actions_available':False}
 path=Path(os.environ.get('CC_CODAL_TEST_SUMMARY','/var/lib/portfolio-codal-public/latest.json')) if TEST else Path('/var/lib/portfolio-codal-public/latest.json')
 try:
  owner=os.geteuid() if TEST else pwd.getpwnam('portfolio-codal').pw_uid
  directory=path.parent.lstat()
  if not stat.S_ISDIR(directory.st_mode) or directory.st_uid!=owner or directory.st_mode&0o022:return unavailable
  fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
  with os.fdopen(fd,'rb') as f:
   info=os.fstat(f.fileno())
   if not stat.S_ISREG(info.st_mode) or not 0<info.st_size<=16384 or info.st_uid!=owner or info.st_mode&0o022:return unavailable
   raw=f.read(16385)
  if len(raw)>16384:return unavailable
  d=json.loads(raw)
  if not isinstance(d,dict) or any(d.get(k)!=v for k,v in unavailable.items() if k!='status'):return unavailable
  for k in ('ranking_eligible','complete_six_month_coverage','financial_values_verified','trade_actions_available'):
   if d[k] is not False:return unavailable
  if d['status']=='UNAVAILABLE':return unavailable
  now=datetime.datetime.now(datetime.timezone.utc)
  def stamp(x):
   v=datetime.datetime.fromisoformat(x)
   if v.tzinfo is None or v>now:raise ValueError('TIMESTAMP')
   return v
  generated=stamp(d['generated_at'])
  if (now-generated).total_seconds()>180:return {**unavailable,'status':'STALE'}
  keys=('queue_total','boundary_checked','pending','running','blocked','budget_review','runs','requests_total','requests_committed','requests_stopped','requests_in_flight','versions','active_versions_at_stored_cutoff','sightings')
  if any(type(d.get(k)) is not int or not 0<=d[k]<=100000000 for k in keys):return unavailable
  n={k:d[k] for k in keys}
  total=n['queue_total']
  if not 1<=total<=10000 or n['running']>1 or sum(n[k] for k in ('boundary_checked','pending','running','blocked','budget_review'))!=total:return unavailable
  if sum(n[k] for k in ('requests_committed','requests_stopped','requests_in_flight'))!=n['requests_total'] or n['active_versions_at_stored_cutoff']>n['versions'] or n['versions']>n['sightings']:return unavailable
  queue=d['queue_status_counts']
  groups={'boundary_checked':('BOUNDARY_RECHECK_PASS','EMPTY_HEAD_RECHECK_PASS'),'pending':('PENDING',),'running':('RUNNING',),'blocked':('BLOCKED_SOURCE_REVIEW','BLOCKED_INTERRUPTED'),'budget_review':('BUDGET_REVIEW_REQUIRED','BUDGET_CHECKPOINT')}
  allowed={v for a in groups.values() for v in a}
  if not isinstance(queue,dict) or not set(queue)<=allowed or any(type(v) is not int or v<0 for v in queue.values()):return unavailable
  if any(sum(queue.get(v,0) for v in a)!=n[k] for k,a in groups.items()):return unavailable
  dates={k:stamp(d[k]) for k in ('market_export_at','catalog_discovery_at')}
  map_status='STALE' if max((now-v).total_seconds() for v in dates.values())>7*86400 else 'FRESH'
  if d['identity_map_status'] not in ('FRESH','STALE'):return unavailable
  status=('BLOCKED_REVIEW' if n['blocked'] else 'MAP_STALE' if map_status=='STALE' else 'RUNNING' if n['running'] else 'PENDING' if n['pending'] else 'BUDGET_REVIEW' if n['budget_review'] else 'FIRST_PASS_IDLE')
  published_status=('BLOCKED_REVIEW' if n['blocked'] else 'MAP_STALE' if d['identity_map_status']=='STALE' else 'RUNNING' if n['running'] else 'PENDING' if n['pending'] else 'BUDGET_REVIEW' if n['budget_review'] else 'FIRST_PASS_IDLE')
  if d['status']!=published_status:return unavailable
  last=d['last_run'];last_info=None
  if last is not None:
   if not isinstance(last,dict) or type(last.get('id')) is not int or last['id']<1 or last.get('status') not in allowed:return unavailable
   start=stamp(last['started_at']);end=stamp(last['ended_at']) if last['ended_at'] is not None else None
   if end is not None and end<start:return unavailable
   last_info={'id':last['id'],'started_at':start.isoformat(),'ended_at':end.isoformat() if end else None,'status':last['status']}
  cutoff=datetime.date.fromisoformat(d['stored_cutoff'])
  if cutoff>now.date():return unavailable
  return {**unavailable,**n,'status':status,'generated_at':generated.isoformat(),'progress_percent':round(100*n['boundary_checked']/total,4),'queue_status_counts':queue,'last_run':last_info,'stored_cutoff':cutoff.isoformat(),'identity_map_status':map_status,**{k:v.isoformat() for k,v in dates.items()}}
 except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):return unavailable

from contextlib import contextmanager as _db_contextmanager

@_db_contextmanager
def db():
 c=sqlite3.connect(DB,timeout=10)
 c.row_factory=sqlite3.Row
 try:
  with c:
   yield c
 finally:
  c.close()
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
 def panel_origin(self):return PANEL_ORIGINS.get(self.headers.get('Host','').lower())
 def host_ok(self):return self.panel_origin() is not None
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
   if path in ('/api/monthly-index','/api/monthly-report'):
    if u['role']!='admin':return self.fail()
    if not rate('monthly:'+u['name'],30,60):return self.fail(429,'Request limit')
    from monthly_ui import monthly_index, monthly_read
    if path=='/api/monthly-index':return self.send(200,monthly_index())
    try:return self.send(200,monthly_read(q.get('period',[''])[0]))
    except (ValueError,FileNotFoundError):return self.fail(404,'Report unavailable')
   if path in ('/atlas-desk','/atlas-desk.js','/atlas-desk.css'):
    if u['role']!='admin':return self.fail()
    filename,content_type={'/atlas-desk':('desk.html','text/html'),'/atlas-desk.js':('desk.js','application/javascript'),'/atlas-desk.css':('desk.css','text/css')}[path]
    return self.send(200,(BASE/filename).read_bytes(),content_type+'; charset=utf-8')
   if path=='/api/atlas-desk':
    if u['role']!='admin':return self.fail()
    if not rate('desk:'+u['name'],45,60):return self.fail(429,'Request limit')
    import atlas_desk_client as adc
    try:reply=adc.query(dict(section=q.get('section',['summary'])[0],q=q.get('q',[''])[0],offset=int(q.get('offset',['0'])[0]),limit=int(q.get('limit',['40'])[0])))
    except ValueError:return self.fail(400,'Invalid page')
    if 'error' in reply:return self.fail(503,'Desk unavailable')
    return self.send(200,reply)
   if path=='/api/intelligence':
    if u['role']!='admin':return self.fail()
    if not rate('intelligence:'+u['name'],30,60):return self.fail(429,'Request limit')
    from intelligence_read import read_intelligence
    d=read_intelligence();d.pop('assets',None)
    return self.send(200,d)
   if path=='/api/capital-dashboard':
    if not rate('capital:'+u['name'],30,60):return self.fail(429,'Research request limit')
    d=capital_dashboard()
    if q.get('compact',['0'])[0]=='1':d={k:v for k,v in d.items() if k!='rows'}
    return self.send(200,d)
   if path=='/api/codal-progress':
    if not rate('codal-progress:'+u['name'],30,60):return self.fail(429,'Research request limit')
    return self.send(200,codal_progress())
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
  expected_origin=self.panel_origin()
  if expected_origin is None or self.headers.get('Origin')!=expected_origin:return self.fail()
  try:
   n=int(self.headers.get('Content-Length','0'))
   if not 0<n<=8192 or self.headers.get('Content-Type','').split(';',1)[0].strip()!='application/json':return self.fail(400,'Invalid body')
   def unique(pairs):
    result={}
    for key,value in pairs:
     if key in result:raise ValueError('Duplicate JSON key')
     result[key]=value
    return result
   def finite(value):
    import math
    number=float(value)
    if not math.isfinite(number):raise ValueError('Nonfinite JSON number')
    return number
   raw=self.rfile.read(n)
   if len(raw)!=n:return self.fail(400,'Invalid body')
   b=json.loads(raw,object_pairs_hook=unique,parse_constant=finite,parse_float=finite);path=urlsplit(self.path).path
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
   if path=='/api/atlas-desk':
    if u['role']!='admin' or 'action' not in b:return self.fail()
    if not rate('deskctrl:'+u['name'],15,60):return self.fail(429,'Request limit')
    import atlas_desk_client as adc
    reply=adc.query(b)
    audit(u['name'],'desk_session','','denied' if 'error' in reply else 'ok')
    if 'error' in reply:return self.fail(409,'Session unavailable or changed')
    return self.send(200,reply)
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
