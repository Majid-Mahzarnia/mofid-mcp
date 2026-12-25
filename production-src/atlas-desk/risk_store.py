"""Private persistent preference; never stores session authority or budget."""
import os, stat, json, math, tempfile
from pathlib import Path

def validate(p):
    if p is not None:
        if type(p) is not dict or set(p)!={'underlying_pct','expiry_pct'} or any(type(v) not in (int,float) or not math.isfinite(v) or not 0<v<=100 for v in p.values()):
            raise ValueError('INVALID_POLICY')
    return p

class RiskStore:
    def __init__(self,directory): self.directory=Path(directory)
    def directory_check(self):
        s=self.directory.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o700: raise ValueError('UNSAFE_DIRECTORY')
    def load(self):
        self.directory_check()
        try: fd=os.open(self.directory/'policy.json',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        except FileNotFoundError: return None
        with os.fdopen(fd,'rb') as f:
            s=os.fstat(f.fileno())
            if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o600 or s.st_nlink!=1: raise ValueError('UNSAFE_FILE')
            raw=f.read(4097)
        if len(raw)>4096: raise ValueError('OVERSIZE')
        def unique(pairs):
            d=dict(pairs)
            if len(d)!=len(pairs): raise ValueError('DUPLICATE')
            return d
        d=json.loads(raw,object_pairs_hook=unique)
        if type(d) is not dict or set(d)!={'schema','concentration'} or d['schema']!='atlas.risk.1': raise ValueError('INVALID_SCHEMA')
        return validate(d['concentration'])
    def save(self,p):
        validate(p); self.directory_check()
        fd,name=tempfile.mkstemp(dir=self.directory,prefix='.policy-')
        try:
            with os.fdopen(fd,'w') as f:
                json.dump({'schema':'atlas.risk.1','concentration':p},f,allow_nan=False);f.flush();os.fsync(f.fileno())
            os.replace(name,self.directory/'policy.json')
            d=os.open(self.directory,os.O_DIRECTORY|os.O_NOFOLLOW)
            try: os.fsync(d)
            finally: os.close(d)
        finally:
            if os.path.exists(name): os.unlink(name)
