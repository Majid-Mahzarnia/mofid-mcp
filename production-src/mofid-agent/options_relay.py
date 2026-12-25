"""Offline-testable status relay; explicit paths and owners, no service installation."""
import os, stat, json
from datetime import datetime, timezone
from options_handoff import publish

def read_spool(directory, owner):
    fd=os.open(directory, os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        d=os.fstat(fd)
        if d.st_uid!=owner or d.st_mode&0o022: raise PermissionError('SPOOL_DIRECTORY')
        f=os.open('options-ui.json',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        with os.fdopen(f,'rb') as stream:
            s=os.fstat(stream.fileno())
            if not stat.S_ISREG(s.st_mode) or s.st_uid!=owner or s.st_mode&0o022 or s.st_size>16384: raise PermissionError('SPOOL_FILE')
            raw=stream.read(16385)
            if len(raw)>16384: raise ValueError('SIZE')
        def unique(pairs):
            result=dict(pairs)
            if len(result)!=len(pairs): raise ValueError('DUPLICATE')
            return result
        return json.loads(raw,object_pairs_hook=unique)
    finally: os.close(fd)

def relay(spool,destination,*,worker_owner,publisher_owner,now=None):
    now=now or datetime.now(timezone.utc)
    try: payload=read_spool(spool,worker_owner)
    except (OSError,ValueError): payload=None
    publish(destination,payload,owner=publisher_owner,now=now)

def capture_cycle(pages,spool,*,owner,now=None):
    from options_pipeline import OptionsCapture
    from options_handoff import refresh_status
    def capture():
        c=OptionsCapture()
        for kind in ('trades','positions'):
            if kind in pages: c.observe(pages[kind],kind)
        return c.result()
    refresh_status(capture,spool,owner=owner,now=now)
