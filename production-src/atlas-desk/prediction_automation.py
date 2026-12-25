"""Offline batch consumer. No network, broker, or operational DB access."""
import fcntl, json, os, stat, tempfile
from pathlib import Path
from datetime import datetime, timezone
from prediction_integration import run_batch


def cycle(private_directory, batch, clock=lambda: datetime.now(timezone.utc)):
    p = Path(private_directory)
    m = p.lstat()
    if not stat.S_ISDIR(m.st_mode) or m.st_uid != os.getuid() or m.st_mode & 0o077:
        raise ValueError('PRIVATE_DIRECTORY_REQUIRED')
    fd = os.open(p/'cycle.lock', os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK, 0o600)
    try:
        m = os.fstat(fd)
        if not stat.S_ISREG(m.st_mode) or m.st_uid != os.getuid() or m.st_mode & 0o077 or m.st_nlink != 1:
            raise ValueError('PRIVATE_LOCK_REQUIRED')
        fcntl.flock(fd, fcntl.LOCK_EX|fcntl.LOCK_NB)
        # Invalidate the previous summary before processing; failures stay unavailable.
        publish(p, {'schema':'atlas.prediction-summary.1','decision':'NO_TRADE','status':'UNAVAILABLE'})
        result = run_batch(p, batch() if callable(batch) else batch, clock)
        publish(p, result)
        return result
    finally:
        os.close(fd)


def publish(p, data):
    fd, name = tempfile.mkstemp(prefix='.summary-', dir=p)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, allow_nan=False); f.flush(); os.fsync(f.fileno())
        os.replace(name, p/'prediction-summary.json')
        d = os.open(p, os.O_DIRECTORY|os.O_RDONLY)
        try: os.fsync(d)
        finally: os.close(d)
    finally:
        if os.path.exists(name): os.unlink(name)

if __name__ == '__main__':
    import argparse
    a = argparse.ArgumentParser(); a.add_argument('private_directory'); a.add_argument('batch_json'); args=a.parse_args()
    def load():
        with open(args.batch_json, 'r', encoding='utf-8') as f:
            raw=f.read(8000001)
        if len(raw)>8000000: raise ValueError('BATCH_LIMIT')
        def unique(pairs):
            d=dict(pairs)
            if len(d)!=len(pairs): raise ValueError('DUPLICATE_KEY')
            return d
        return json.loads(raw, object_pairs_hook=unique)
    cycle(args.private_directory, load)
