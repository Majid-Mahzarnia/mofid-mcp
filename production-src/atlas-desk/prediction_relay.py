"""Publish only validated research summaries, never raw worker records."""
import os, stat, json, tempfile
from pathlib import Path
from datetime import datetime, timezone
from prediction_integration import status_rows

def unique(pairs):
    d=dict(pairs)
    if len(d)!=len(pairs): raise ValueError('DUPLICATE_KEY')
    return d

def relay(spool,destination,worker_uid,now=None):
    now=now or datetime.now(timezone.utc)
    dest=Path(destination); m=dest.lstat()
    if not stat.S_ISDIR(m.st_mode) or m.st_uid!=os.getuid() or m.st_mode&0o022:
        raise PermissionError('DESTINATION')
    payload=dict(schema='atlas.prediction-summary.1',decision='NO_TRADE',status='UNAVAILABLE')
    try:
        fd=os.open(spool,os.O_DIRECTORY|os.O_NOFOLLOW|os.O_RDONLY)
        try:
            m=os.fstat(fd)
            if m.st_uid!=worker_uid or m.st_mode&0o077: raise PermissionError('SPOOL')
            with os.fdopen(os.open('prediction-summary.json',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd),'rb') as f:
                m=os.fstat(f.fileno())
                if not stat.S_ISREG(m.st_mode) or m.st_uid!=worker_uid or m.st_mode&0o077 or m.st_nlink!=1: raise PermissionError('FILE')
                raw=f.read(65537)
                if len(raw)>65536: raise ValueError('SIZE')
            data=json.loads(raw,object_pairs_hook=unique)
            rows=status_rows(data,now)
            if len(rows)==2:
                payload=dict(schema='atlas.prediction-summary.1',decision='NO_TRADE',generated_at=rows[0]['asof'],rows=[dict(mode=r['mode'],n=r['n'],target_rate_pct=r['target_rate_pct'],mae_irr=r['mae_irr'],evidence='UNVERIFIED_RESEARCH_ONLY',decision='NO_TRADE') for r in rows],path_counts={r['mode']:r['path_counts'] for r in rows})
        finally: os.close(fd)
    except (OSError,ValueError,TypeError): pass
    fd,name=tempfile.mkstemp(prefix='.prediction-',dir=dest)
    try:
        with os.fdopen(fd,'w') as f:
            os.fchmod(f.fileno(),0o644);json.dump(payload,f,allow_nan=False);f.flush();os.fsync(f.fileno())
        os.replace(name,dest/'prediction-summary.json')
        d=os.open(dest,os.O_DIRECTORY|os.O_RDONLY)
        try: os.fsync(d)
        finally: os.close(d)
    finally:
        if os.path.exists(name): os.unlink(name)
    return payload

if __name__=='__main__':
    import pwd
    if os.getuid()!=0: raise SystemExit('ROOT_REQUIRED')
    relay('/var/lib/atlas-prediction-private','/var/lib/atlas-desk-input',pwd.getpwnam('mofid-agent').pw_uid)
