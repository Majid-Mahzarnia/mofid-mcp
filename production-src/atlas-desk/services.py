"""Fixed systemd property query. Timer state never substitutes for service state."""
import subprocess,time
from execution_telemetry import execution
from datetime import datetime,timezone
UNITS=('atlas-intelligence atlas-monthly-report mofid-browser mofid-market mofid-refresh '
       'atlas-options-relay atlas-performance-relay portfolio-backtest portfolio-capital-engine portfolio-capital-publish portfolio-codal-collector '
       'portfolio-codal-identity-refresh portfolio-codal-progress portfolio-final-market portfolio-final-publish '
       'portfolio-fundamental portfolio-quality portfolio-research portfolio-status portfolio-tsetmc-bootstrap '
       'portfolio-tsetmc-progress portfolio-universe portfolio-validation portfolio-mcp portfolio-control-center atlas-desk').split()
FIELDS=('Id,LoadState,ActiveState,SubState,Result,NRestarts,ExecMainStatus,Type,'
        'ExecMainStartTimestamp,ExecMainExitTimestamp,LastTriggerUSec,NextElapseUSecRealtime')
def parse(text,now):
    blocks={}
    for block in text.split('\n\n'):
        d=dict(v.split('=',1) for v in block.splitlines() if '=' in v)
        if 'Id' in d:blocks[d['Id']]=d
    result=[]
    for u in UNITS:
        a=blocks.get(u+'.service',{});b=blocks.get(u+'.timer',{})
        state=a.get('ActiveState');sub=a.get('SubState')
        if a.get('LoadState')!='loaded':status='UNAVAILABLE'
        elif state=='failed':status='FAILED'
        elif state=='active' and sub=='running':status='RUNNING'
        elif state=='activating' and sub=='start':status='STARTING'
        elif state=='active' and sub=='exited' and a.get('Result')=='success':status='COMPLETED'
        elif state=='inactive' and a.get('Type')=='oneshot' and a.get('Result')=='success' and a.get('ExecMainExitTimestamp') not in ('','n/a',None):status='COMPLETED'
        elif state=='inactive':status='STOPPED'
        elif state in ('activating','deactivating','reloading'):status='TRANSITION'
        else:status='UNKNOWN'
        timer=b.get('ActiveState') if b.get('LoadState')=='loaded' else None
        result.append(dict(engine=u,status=status,asof=now.isoformat(),service=state,substate=sub,
             timer=timer,last_trigger=b.get('LastTriggerUSec') if timer else None,
             next_run=b.get('NextElapseUSecRealtime') if timer=='active' else None,
             result=a.get('Result'),exit_status=a.get('ExecMainStatus'),restarts=a.get('NRestarts'),
             started=a.get('ExecMainStartTimestamp'),ended=a.get('ExecMainExitTimestamp')))
    for row in result:row.update(execution(row,now))
    return result
_cached=None
def snapshot():
    global _cached
    stamp=time.monotonic()
    if _cached and stamp-_cached[0]<10:return _cached[1]
    units=[u+suffix for u in UNITS for suffix in ('.service','.timer')]
    try:
        proc=subprocess.run(['/usr/bin/systemctl','show','--no-pager','-p',FIELDS,*units],
             stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
             text=True,timeout=2,env={'LC_ALL':'C','TZ':'UTC','PATH':'/usr/bin:/bin'})
        text=proc.stdout if len(proc.stdout)<=250000 else ''
    except (OSError,ValueError,subprocess.TimeoutExpired):text=''
    rows=parse(text,datetime.now(timezone.utc))
    _cached=(stamp,rows)
    return rows

