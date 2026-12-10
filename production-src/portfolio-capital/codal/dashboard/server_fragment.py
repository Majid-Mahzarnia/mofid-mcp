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
