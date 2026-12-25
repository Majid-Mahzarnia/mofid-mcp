"""Allowlisted projection of root-published run evidence; no live collector access."""
from ledger import fresh
from run_performance import measure
import uuid

def project(feed, now):
    if not isinstance(feed,dict) or not fresh(feed.get('generated_at'),now,180):return []
    runs=feed.get('runs')
    if not isinstance(runs,list) or len(runs)>100:return []
    out=[];seen=set()
    for r in runs:
        try:
            if (r['engine'],r['unit']) not in {('Portfolio Export','export'),('History Export','export'),('Report Build','report'),('TSETMC','stage'),('CODAL','page')}:continue
            b=r['current'];a=r.get('previous');rid=uuid.UUID(b['run_id']).hex
            if rid in seen:return []
            seen.add(rid)
            if not fresh(r['observed_at'],now,180):continue
            n,t,e=b['processed'],b.get('total'),b['elapsed_ns']
            if type(n) is not int or not 0<=n<=10**12 or type(e) is not int or not 0<=e<=10**18:continue
            if t is not None and (type(t) is not int or not n<=t<=10**12):continue
            if b['status'] not in ('RUNNING','FAILED','COMPLETED','INTERRUPTED'):continue
            metrics=measure(a,b) if isinstance(a,dict) and (a.get('total') is None or type(a.get('total')) is int and type(a.get('processed')) is int and 0<=a['processed']<=a['total']<=10**12) else dict(rate_per_second=None,eta_seconds=None,performance_status='UNKNOWN')
            out.append(dict(engine=r['engine'],run_id=rid,work_unit=r['unit'],status=b['status'],asof=r['observed_at'],processed=n,total=t,current_elapsed_seconds=e/1e9,**metrics))
        except (KeyError,ValueError,TypeError,AttributeError):continue
    return out
