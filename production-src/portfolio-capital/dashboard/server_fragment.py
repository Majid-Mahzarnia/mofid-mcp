def capital_dashboard():
 import datetime,stat
 unavailable={'schema_version':'capital.dashboard.1','status':'UNAVAILABLE','decision':'NO_TRADE','forecast_status':'UNKNOWN','trade_actions_available':False}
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
  return d
 except (OSError,ValueError,TypeError,KeyError,AttributeError):return unavailable
