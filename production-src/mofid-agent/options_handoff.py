"""Status-only handoff; no browser, network or operational defaults."""
import os, stat, json, tempfile
from datetime import datetime, timezone
from pathlib import Path
from options_ui_status import status_rows

def envelope(payload, now):
    grids = {}
    for row in status_rows(payload, now):
        state = row['status']
        grids[row['kind']] = dict(status=state,
            observed_at=row['asof'], source_status='UNKNOWN', complete=False)
    return dict(schema='atlas.options-ui.1', verified=False, complete=False, grids=grids, published_at=now.isoformat())

def publish(directory, payload, *, owner, now=None):
    """Caller must be trusted publisher; directory must already exist."""
    now = now or datetime.now(timezone.utc)
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    name = None
    try:
        info = os.fstat(fd)
        if info.st_uid != owner or info.st_mode & 0o022 or os.geteuid() != owner:
            raise PermissionError('UNTRUSTED_DIRECTORY_OR_WRITER')
        raw = json.dumps(envelope(payload, now), allow_nan=False).encode()
        import secrets
        name = '.options-ui-' + secrets.token_hex(16)
        out = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o640, dir_fd=fd)
        with os.fdopen(out, 'wb') as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        os.replace(name, 'options-ui.json', src_dir_fd=fd, dst_dir_fd=fd)
        name = None
        os.fsync(fd)
    finally:
        if name is not None:
            try: os.unlink(name, dir_fd=fd)
            except FileNotFoundError: pass
        os.close(fd)

def refresh_status(capture, directory, *, owner, now=None):
    """Development hook: capture callback returns current-cycle evidence only."""
    try: payload = capture()
    except Exception: payload = None
    publish(directory, payload, owner=owner, now=now)
