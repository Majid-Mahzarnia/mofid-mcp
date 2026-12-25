"""Linux process incarnation evidence; unknown is never death."""
from pathlib import Path
import os

def boot():return Path('/proc/sys/kernel/random/boot_id').read_text().strip()
def proc(pid):
    fields=Path('/proc/%d/stat'%pid).read_text().rsplit(')',1)[1].split()
    return fields[0],int(fields[19])
def identity():
    return dict(boot=boot(),pid=os.getpid(),start=proc(os.getpid())[1],namespace=os.readlink("/proc/self/ns/pid"))
def state(owner):
    try:
        pid=owner['pid']; start=owner['start']; bid=owner['boot']
        if type(pid) is not int or pid<=0 or type(start) is not int or start<=0 or not isinstance(bid,str):return 'UNKNOWN'
        import uuid
        uuid.UUID(bid)
        if bid!=boot():return 'DEAD'
        if owner.get('namespace')!=os.readlink('/proc/self/ns/pid'):return 'UNKNOWN'
        try:s,t=proc(pid)
        except FileNotFoundError:
            # /proc visibility must be established, not inferred from missing PID.
            try:os.kill(pid,0)
            except ProcessLookupError:return 'DEAD'
            return 'UNKNOWN'
        return 'DEAD' if t!=start or s in ('Z','X') else 'LIVE'
    except (OSError,ValueError,TypeError,KeyError,IndexError):return 'UNKNOWN'
