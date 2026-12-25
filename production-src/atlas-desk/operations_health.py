"""Read-only operational evidence; service activity is not data health."""
from ledger import fresh

def count(v):
    return v if type(v) is int and 0 <= v <= 10**12 else None

def project(rows,now):
    out=[]
    for r in rows:
        state=r.get('status','UNKNOWN')
        if state not in {'RUNNING','IDLE','STOPPED','FAILED','DEGRADED','STALE','WAITING','BLOCKED','COMPLETED','UNAVAILABLE','UNKNOWN','FRESH','SNAPSHOT'}:
            state='UNKNOWN'
        ts=r.get('asof')
        valid=fresh(ts,now,180)
        n,t=count(r.get('processed')),count(r.get('total'))
        progress=round(100*n/t,2) if valid and n is not None and t and n<=t else None
        if not valid and state not in {'FAILED','STOPPED','BLOCKED','UNAVAILABLE','DEGRADED'}:
            state='STALE' if ts else 'UNKNOWN'
        out.append(dict(engine=r['engine'],status=state,asof=ts,data_freshness='FRESH_SNAPSHOT' if valid else 'STALE_OR_UNAVAILABLE',last_valid_data=None,last_success=None,error_count=None,processed=n,total=t,progress_pct=progress,rate_per_second=None,eta_seconds=None,reason='SNAPSHOT_ONLY' if valid else 'NO_FRESH_SNAPSHOT'))
        for k in ('snapshot_ttl_seconds','snapshot_age_seconds','coverage_basis','queue_counts','failed_attempts'):
            out[-1][k]=r.get(k) if valid else None
    return out

def service_health(rows):
    return [dict(r,health='FAILED' if r['status']=='FAILED' else 'STOPPED' if r['status']=='STOPPED' else 'UNVERIFIED',last_valid_data=None,last_success=None,error_count=None,progress_pct=None,rate_per_second=None,eta_seconds=None) for r in rows]
