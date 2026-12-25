"""Offline-testable, bounded, allowlisted relay. No collector invocation."""
import os, stat, json, tempfile, uuid
from pathlib import Path
from datetime import datetime, timezone
from performance_feed import project
from prediction_relay import unique

def relay(spool,destination,worker_uid,now=None,additional=()):
    now=now or datetime.now(timezone.utc)
    dest=Path(destination); m=dest.lstat()
    if not stat.S_ISDIR(m.st_mode) or m.st_uid!=os.getuid() or m.st_mode&0o022:raise PermissionError('DESTINATION')
    payload=dict(schema='atlas.performance.1',generated_at=now.isoformat(),runs=[])
    try:
        fd=os.open(spool,os.O_DIRECTORY|os.O_NOFOLLOW|os.O_RDONLY)
        try:
            m=os.fstat(fd)
            if m.st_uid!=worker_uid or m.st_mode&0o077:raise PermissionError('SPOOL')
            names=[]
            with os.scandir(fd) as entries:
                for entry in entries:
                    if len(names)>=1000:raise ValueError('SPOOL_LIMIT')
                    names.append(entry.name)
            for name in sorted(names):
                try:
                    if not name.startswith('run-') or not name.endswith('.json'):continue
                    rid=uuid.UUID(name[4:-5]).hex
                    if name != "run-"+rid+".json":continue
                    with os.fdopen(os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd),'rb') as f:
                        m=os.fstat(f.fileno())
                        if not stat.S_ISREG(m.st_mode) or m.st_uid!=worker_uid or m.st_mode&0o077 or m.st_nlink!=1:continue
                        raw=f.read(16385)
                        if len(raw)>16384:continue
                    data=json.loads(raw,object_pairs_hook=unique)
                    def sample(s):
                        if s is None:return None
                        return {k:s[k] for k in ('run_id','elapsed_ns','processed','total','status')}
                    b=sample(data['current']); a=sample(data.get('previous'))
                    if uuid.UUID(b['run_id']).hex!=rid:continue
                    if a is not None and (uuid.UUID(a["run_id"]).hex!=rid or any(type(a[k]) is not int or not 0<=a[k]<=10**18 for k in ("elapsed_ns","processed")) or a["status"] not in ("RUNNING","FAILED","COMPLETED") or (a["total"] is not None and (type(a["total"]) is not int or not a["processed"]<=a["total"]<=10**12))):continue
                    engine=data.get('engine','Portfolio Export')
                    row=dict(engine=engine,unit={'Report Build':'report','TSETMC':'stage','CODAL':'page'}.get(engine,'export'),observed_at=datetime.fromtimestamp(m.st_mtime,timezone.utc).isoformat(),previous=a,current=b)
                    if project(dict(payload,runs=[row]),now):payload['runs'].append(row)
                    if len(payload['runs'])>100:raise OverflowError('RUN_LIMIT')
                except (OSError,ValueError,TypeError,KeyError,AttributeError):continue
        finally:os.close(fd)
    except (OSError,ValueError,OverflowError):payload['runs']=[]
    for other,uid in additional:
        with tempfile.TemporaryDirectory(dir=dest) as scratch:
            payload['runs'].extend(relay(other,scratch,uid,now)['runs'])
    if len(payload['runs'])>100 or len({r['current']['run_id'] for r in payload['runs']})!=len(payload['runs']):payload['runs']=[]
    fd,name=tempfile.mkstemp(prefix='.performance-',dir=dest)
    try:
        with os.fdopen(fd,'w') as f:
            os.fchmod(f.fileno(),0o644);json.dump(payload,f,allow_nan=False);f.flush();os.fsync(f.fileno())
        os.replace(name,dest/'performance.json')
        d=os.open(dest,os.O_DIRECTORY|os.O_RDONLY)
        try:os.fsync(d)
        finally:os.close(d)
    finally:
        if os.path.exists(name):os.unlink(name)
    return payload

if __name__=='__main__':
    import pwd
    relay('/home/mofid-agent/refresh/performance','/var/lib/atlas-desk-input',pwd.getpwnam('mofid-agent').pw_uid,additional=[('/var/lib/portfolio-capital-audit/tsetmc-collector-v1/state/performance',0),('/var/lib/portfolio-codal-collector/performance',pwd.getpwnam('portfolio-codal').pw_uid)])
