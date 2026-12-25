"""Archived publisher schema; coverage is not run throughput."""
from ledger import fresh
from datetime import datetime

def count(v):
    return v if type(v) is int and 0<=v<=10**12 else None

def telemetry(name,d,now):
    ttl=180 if name in ('TSETMC','CODAL') else None
    out=dict(snapshot_ttl_seconds=ttl,snapshot_age_seconds=None,coverage_basis=None,queue_counts=None,failed_attempts=None)
    if ttl is None or not fresh(d.get('generated_at'),now,ttl) or d.get('decision')!='NO_TRADE' or d.get('status') in ('UNAVAILABLE','SNAPSHOT_TRANSITION'):return out
    out['snapshot_age_seconds']=round((now-datetime.fromisoformat(d['generated_at'].replace('Z','+00:00'))).total_seconds(),2)
    if name=='TSETMC':
        p=d.get('price');total=count(d.get('mapped'))
        if not isinstance(p,dict) or total is None:return out
        keys=('completed','quarantined','pending','deferred','running','blocked')
        q={k:count(p.get(k)) for k in keys}
        if any(v is None for v in q.values()) or sum(q.values())!=total:return out
        out.update(queue_counts=q,coverage_basis='MAPPED_PRICE_QUEUE',processed=q['completed'],total=total)
        f=d.get('flow')
        if isinstance(f,dict):out['failed_attempts']=count(f.get('failed_attempts'))
    return out
