"""Latest systemd main-process evidence, not collector success history."""
from datetime import datetime,timezone,timedelta
from zoneinfo import ZoneInfo

def timestamp(value):
    if not isinstance(value,str):return None
    try:
        weekday,day,clock,zone=value.split()
        if zone not in ('UTC','GMT','+0330','+03:30'):return None
        dt=datetime.strptime(day+' '+clock,'%Y-%m-%d %H:%M:%S')
        if dt.strftime('%a')!=weekday:return None
        return dt.replace(tzinfo=timezone.utc if zone in ('UTC','GMT') else ZoneInfo('Asia/Tehran')).astimezone(timezone.utc)
    except (ValueError,OverflowError):return None

def execution(row,now):
    start,end,nxt=(timestamp(row.get(k)) for k in ('started','ended','next_run'))
    out=dict(run_duration_seconds=None,current_elapsed_seconds=None,last_process_success=None,last_process_failure=None,next_run_at=None,execution_evidence='UNKNOWN')
    if row.get('timer')=='active' and nxt and nxt>now:out['next_run_at']=nxt.isoformat()
    if not start or start>now:return out
    if row.get('status')=='RUNNING' and (not end or end<start):
        out.update(current_elapsed_seconds=(now-start).total_seconds(),execution_evidence='MAIN_PROCESS_RUNNING');return out
    if not end or not start<=end<=now or row.get('status') not in ('COMPLETED','FAILED','STOPPED'):return out
    out.update(run_duration_seconds=(end-start).total_seconds(),execution_evidence='MAIN_PROCESS_EXIT')
    if row.get('result')=='success' and row.get('exit_status')=='0':out['last_process_success']=end.isoformat()
    elif row.get('result') not in (None,'','success'):out['last_process_failure']=end.isoformat()
    return out
