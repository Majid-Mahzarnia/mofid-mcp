"""Independent local pipeline file and snapshot helpers."""
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from contextlib import contextmanager

STATE=Path("/var/lib/portfolio-final-market")
ROOTSTATE=Path("/var/lib/portfolio-final-publisher")
PUBLIC=Path("/var/lib/portfolio-capital-public")
NAMES=("downside","context","readiness","entry","replay","portfolio")
CAP=96*1024*1024
def require(ok,reason):
    if not ok:raise ValueError(reason)
def directory(p,uid):
    s=p.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid==uid and not s.st_mode&0o077 and p.resolve()==p,"PRIVATE_DIRECTORY")
def read(p,uid,cap=CAP):
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        require(stat.S_ISREG(s.st_mode) and s.st_uid==uid and not s.st_mode&0o077 and 0<s.st_size<=cap,"PRIVATE_FILE")
        data=f.read(cap+1)
    require(len(data)<=cap,"INPUT_BUDGET")
    return json.loads(data),hashlib.sha256(data).hexdigest()
def atomic(p,d,mode=0o600,cap=CAP):
    data=json.dumps(d,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    require(len(data)<=cap,"OUTPUT_BUDGET")
    fd,tmp=tempfile.mkstemp(prefix=".new-",dir=p.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            os.fchmod(f.fileno(),mode);f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(tmp,p)
        fd=os.open(p.parent,os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    return hashlib.sha256(data).hexdigest()
@contextmanager
def lock(state,uid,writer):
    directory(state,uid)
    fd=os.open(state/"cycle.lock",(os.O_RDWR|os.O_CREAT if writer else os.O_RDONLY)|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    try:
        s=os.fstat(fd);require(stat.S_ISREG(s.st_mode) and s.st_uid==uid and not s.st_mode&0o077,"LOCK_FILE")
        fcntl.flock(fd,(fcntl.LOCK_EX if writer else fcntl.LOCK_SH)|fcntl.LOCK_NB)
        yield
    finally:os.close(fd)
def generation(state,uid,now):
    ptr,_=read(state/"current.json",uid,4096)
    name=ptr["generation"]
    require(isinstance(name,str) and re.fullmatch(r"cycle-[a-zA-Z0-9_]{8}",name),"GENERATION_NAME")
    path=state/name;directory(path,uid)
    manifest,_=read(path/"manifest.json",uid,4096)
    require(manifest==ptr and set(manifest["hashes"])==set(NAMES),"MANIFEST")
    stamp=dt.datetime.fromisoformat(manifest["generated_at"])
    require(stamp.tzinfo is not None and 0<=(now-stamp).total_seconds()<=1800,"GENERATION_STALE")
    reports={}
    for k in NAMES:
        reports[k],digest=read(path/(k+".json"),uid)
        require(digest==manifest["hashes"][k],"GENERATION_DIGEST")
        if k!="portfolio":require(reports[k]["generated_at"]==manifest["generated_at"],"SNAPSHOT_TIME_MISMATCH")
    return reports,manifest
