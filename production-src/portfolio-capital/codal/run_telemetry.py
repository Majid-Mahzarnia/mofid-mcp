"""Per-invocation progress, measured in completed work units, never coverage."""
import time, uuid, json, os, tempfile, stat
from pathlib import Path
from run_owner import identity

class Run:
    def __init__(self, directory, run_id=None, clock=time.monotonic_ns, engine="Portfolio Export"):
        self.id=uuid.UUID(run_id).hex if run_id else uuid.uuid4().hex
        self.directory=Path(directory); self.clock=clock; self.start=clock()
        self.owner=identity(); self.previous=None; self.processed=0; self.engine=engine
        m=self.directory.lstat()
        if not stat.S_ISDIR(m.st_mode) or m.st_uid!=os.geteuid() or m.st_mode&0o077:raise PermissionError("SPOOL")
    def sample(self, processed, total=None, status='RUNNING'):
        if type(processed) is not int or processed<self.processed or (total is not None and (type(total) is not int or total<processed)):
            raise ValueError('COUNTER')
        current=dict(run_id=self.id,elapsed_ns=self.clock()-self.start,processed=processed,total=total,status=status)
        if status not in ("RUNNING","FAILED","COMPLETED") or current["elapsed_ns"]<0 or (self.previous and (self.previous["status"]!="RUNNING" or current["elapsed_ns"]<=self.previous["elapsed_ns"])):raise ValueError("SAMPLE")
        payload=dict(owner=self.owner,engine=self.engine,previous=self.previous,current=current)
        fd,path=tempfile.mkstemp(dir=self.directory,prefix='.run-')
        try:
            with os.fdopen(fd,'w') as f:json.dump(payload,f);f.flush();os.fsync(f.fileno())
            os.replace(path,self.directory/('run-'+self.id+'.json'))
        finally:
            if os.path.exists(path):os.unlink(path)
        self.previous=current;self.processed=processed
        return payload
