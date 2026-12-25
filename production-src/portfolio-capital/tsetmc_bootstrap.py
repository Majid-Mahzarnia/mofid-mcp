#!/usr/bin/env python3
"""Crash-latched bootstrap scheduler for the existing TSETMC candidate queue."""
from contextlib import closing
import json
import os
from pathlib import Path
import stat
import time
import tsetmc_collector as w

HOLD="bootstrap-hold.json"
ENABLED="bootstrap-enabled.json"
PENDING=("IDENTITY_READY","PENDING_IDENTITY")
KNOWN=set(PENDING)|{"DAILY_CANDIDATES_ONLY","MISSING_MAPPING","QUARANTINED_GEOMETRY","BLOCKED_SOURCE_REVIEW"}
def fsync_dir(root):
    fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
def exists(path):
    # Broken symlinks must block as well.
    return os.path.lexists(path)
def enabled(root):
    path=root/ENABLED
    s=path.lstat()
    w.require(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o077 and 0<s.st_size<=4096,"ENABLE_MARKER")
def hold(root,why):
    w.save_new(root/HOLD,w.encoded({"schema_version":"capital.tsetmc-bootstrap-hold.1",
        "started_at":w.stamp(),"reason":why,"automatic_retry":False}))
def finish_hold(root,why):
    # Replacement is atomic. If it fails, the original stop marker remains.
    tmp=root/("bootstrap-hold-"+str(time.time_ns())+".tmp")
    w.save_new(tmp,w.encoded({"schema_version":"capital.tsetmc-bootstrap-hold.1",
        "recorded_at":w.stamp(),"reason":why,"automatic_retry":False}))
    os.replace(tmp,root/HOLD);fsync_dir(root)
def counts(db):
    isolated=w.isolated_http_failures(db)
    q=dict(db.execute("SELECT status,COUNT(*) FROM queue GROUP BY status"))
    w.require(set(q)<=KNOWN and sum(q.values())==609,"QUEUE_STATUS_REVIEW")
    excluded=w.catalog_excluded(db)
    pending=sum(
        x[0] not in excluded for x in db.execute(
            "SELECT isin FROM queue WHERE status IN ('IDENTITY_READY','PENDING_IDENTITY')"
        )
    )
    return {"pending":pending,"completed":q.get("DAILY_CANDIDATES_ONLY",0),
        "quarantined":q.get("QUARANTINED_GEOMETRY",0),"isolated_http":len(isolated),"requests":db.execute("SELECT COUNT(*) FROM requests").fetchone()[0]}
def progress(before,after):
    done=after["completed"]-before["completed"]
    quarantined=after.get("quarantined",0)-before.get("quarantined",0)
    used=after["requests"]-before["requests"]
    isolated=after.get("isolated_http",0)-before.get("isolated_http",0)
    resolved=done+quarantined+isolated
    return (done>=0 and quarantined>=0 and isolated>=0
            and 0<resolved<=2
            and 3*done+quarantined+isolated<=used<=w.MAX_REQUESTS
            and before["pending"]-after["pending"]==resolved)
def execute(root):
    enabled(root)
    with w.locked(root):
        if exists(root/HOLD):
            print("BOOTSTRAP_STOP: DURABLE_HOLD_PRESENT",flush=True);return 2
        hold(root,"RUN_IN_PROGRESS_OR_INTERRUPTED")
        try:
            w.require((root/"queue.db").is_file() and not (root/"queue.db").is_symlink(),"QUEUE_MISSING")
            with closing(w.connect(root/"queue.db")) as db:
                w.gate(db);before=counts(db)
            if before["pending"]==0:
                finish_hold(root,"INITIAL_QUEUE_EXHAUSTED")
                print("BOOTSTRAP_COMPLETE: NO_PENDING_MAPPED_SYMBOLS",flush=True);return 0
            rc=w.work(root,False)
            w.require(rc==0,"WORKER_SOURCE_REVIEW")
            with closing(w.connect(root/"queue.db")) as db:
                w.gate(db);after=counts(db)
            w.require(progress(before,after),"NO_VALID_QUEUE_PROGRESS")
            print("BOOTSTRAP_PROGRESS:",json.dumps(after),flush=True)
            if after["pending"]==0:
                finish_hold(root,"INITIAL_QUEUE_EXHAUSTED")
                print("BOOTSTRAP_COMPLETE: NO_PENDING_MAPPED_SYMBOLS",flush=True)
            else:
                (root/HOLD).unlink();fsync_dir(root)
            return 0
        except Exception as exc:
            why=w.reason(exc)
            try:finish_hold(root,why)
            except Exception:pass
            print("BOOTSTRAP_STOP:",why,flush=True)
            return 2
def main():
    w.require(os.geteuid()==0,"ROOT_REQUIRED")
    raise SystemExit(execute(w.ROOT))
if __name__=="__main__":
    try:main()
    except Exception as exc:
        print("BOOTSTRAP_STOP:",w.reason(exc),flush=True);raise SystemExit(2)
