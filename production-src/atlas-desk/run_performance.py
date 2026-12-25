"""Validate two samples from one invocation; no cross-run estimates."""
import uuid

def measure(a,b):
    out=dict(rate_per_second=None,eta_seconds=None,performance_status='UNKNOWN')
    try:
        if uuid.UUID(a['run_id'])!=uuid.UUID(b['run_id']):return out
        x,y=a['elapsed_ns'],b['elapsed_ns']; n,m=a['processed'],b['processed']
        if any(type(v) is not int or not 0<=v<=10**18 for v in (x,y,n,m)) or y<=x or m<n:return out
        if a['status']!='RUNNING' or b['status']!='RUNNING':return out
        if m==n:out['performance_status']='NO_PROGRESS';return out
        rate=(m-n)*1e9/(y-x);out.update(rate_per_second=rate,performance_status='MEASURED')
        t=b.get('total')
        if type(t) is int and m<=t<=10**12 and a.get('total')==t:out['eta_seconds']=(t-m)/rate
    except (KeyError,TypeError,ValueError,AttributeError):pass
    return out
