"""Instrument validated work, not request attempts or coverage. No retry."""
from contextvars import ContextVar
from pathlib import Path
from run_telemetry import Run
from run_retention import recover
active=ContextVar('collector_run',default=None)
def progress():
    r=active.get()
    if r and r.previous['status']=='RUNNING':r.sample(r.processed+1)
def failure():
    r=active.get()
    if r and r.previous['status']=='RUNNING':r.sample(r.processed,status='FAILED')
def invoke(directory,engine,fn):
    p=Path(directory)/'performance';p.mkdir(mode=0o700,exist_ok=True)
    recover(p)
    r=Run(p,engine=engine);r.sample(0);token=active.set(r)
    try:
        rc=fn()
        if r.previous['status']=='RUNNING':r.sample(r.processed,status='COMPLETED' if rc==0 else 'FAILED')
        return rc
    except BaseException:
        failure();raise
    finally:active.reset(token)
