"""Worker-owned retention. Call only under existing exclusive worker lock.
Never resume or retry an interrupted financial collector automatically.
"""
import os, stat, json, time, uuid, tempfile
from pathlib import Path
from run_owner import state

def recover(directory, now=None, retention=86400):
    now=time.time() if now is None else now
    directory=Path(directory)
    if not directory.exists():return (0,0)
    m=directory.lstat()
    if not stat.S_ISDIR(m.st_mode) or m.st_uid!=os.geteuid() or m.st_mode&0o077:raise PermissionError('SPOOL')
    recovered=removed=0
    for p in directory.iterdir():
        try:
            if p.name!='run-'+uuid.UUID(p.name[4:-5]).hex+'.json':continue
            m=p.lstat()
            if not stat.S_ISREG(m.st_mode) or m.st_uid!=os.geteuid() or m.st_mode&0o077 or m.st_nlink!=1 or m.st_size>16384:continue
            with os.fdopen(os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'r') as f:
                if os.fstat(f.fileno()).st_ino!=m.st_ino:continue
                data=json.load(f)
            b=data['current']
            if b['run_id']!=p.name[4:-5]:continue
            age=now-m.st_mtime
            if age<0:continue
            if age>=retention and b['status'] in ('COMPLETED','FAILED','INTERRUPTED'):
                p.unlink();removed+=1
            elif b['status']=='RUNNING' and state(data.get('owner'))=='DEAD':
                data['previous']=dict(b)
                data['current']=dict(b,status='INTERRUPTED')
                fd,tmp=tempfile.mkstemp(dir=directory,prefix='.recover-')
                try:
                    with os.fdopen(fd,'w') as f:json.dump(data,f);f.flush();os.fsync(f.fileno())
                    if p.lstat().st_ino==m.st_ino:
                        os.replace(tmp,p);recovered+=1
                finally:
                    if os.path.exists(tmp):os.unlink(tmp)
        except (OSError,ValueError,TypeError,KeyError,AttributeError):continue
    return recovered,removed
