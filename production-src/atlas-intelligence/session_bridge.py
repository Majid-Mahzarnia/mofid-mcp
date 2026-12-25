import json, os, stat
from pathlib import Path
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from execution import reconcile, entry, floor_target, depth, cost, proceeds, encode, dec, timepoint
ROOT=Path('/etc/atlas-execution')
def load(name):
    with os.fdopen(os.open(ROOT/name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)) as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022 or s.st_size>4000000: raise ValueError('FILE_POLICY')
        return json.load(f)
def enrich(d, now=None):
    now=now or datetime.now(timezone.utc); day=now.astimezone(ZoneInfo('Asia/Tehran')).date().isoformat(); e=d['execution_review']
    try: cfg=load('session.json')
    except (OSError,ValueError): cfg={}
    e['session']={'date':day,'paused':cfg.get('paused_date')==day,'budget_toman':cfg.get('budget_toman') if cfg.get('date')==day else None}
    if e['session']['paused']:
        e.update(status='SESSION_PAUSED',entry_drafts=[],exit_drafts=[]); return
    try:
        x=load('evidence.json')
        if x['session']!=day or x['source']!='MOFID_READ_ONLY_EXPORT' or not 0<=(now-timepoint(x['observed_at'])).total_seconds()<=30: raise ValueError('STALE_OR_UNVERIFIED_EXPORT')
        c=x['contracts']; r=reconcile(x['fills'],c,x['positions'],x['orders'],day)
        e['reconciliation']=json.loads(json.dumps(r,default=encode)); e['realized_irr']=e['reconciliation']['realized_irr']; e['status']=r['status']; e['source']='USER_SUPPLIED_READ_ONLY_EXPORT'; e['verified_execution_count']=None
        e['buying_power_irr']=x.get('buying_power_irr'); e['blocked_irr']=x.get('blocked_irr'); e['allocated_budget_irr']=str(dec(e['session']['budget_toman'])*10) if e['session']['budget_toman'] is not None else None
        # Imported evidence is not an authenticated live feed; never promote it to actionable drafts.
        e['missing']=['AUTHENTICATED_LIVE_FEED','DATED_FEE_SOURCE','VERIFIED_DEADLINES','FX_SERIES_AND_NEWS']; e['status']='IMPORTED_REPLAY_ONLY'
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as exc:
        e['import_status']='UNCONFIRMED'; e['import_error']=type(exc).__name__
