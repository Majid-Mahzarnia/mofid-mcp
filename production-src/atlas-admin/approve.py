import os
import sys
import json
import time
import re
import subprocess
import fcntl
from pathlib import Path
from broker import SERVICES, REQUESTS

if os.geteuid() != 0:
    raise SystemExit("ROOT_REQUIRED")

if len(sys.argv) != 2:
    raise SystemExit("Usage: approve.py REQUEST_ID")

rid = sys.argv[1]

if not re.fullmatch(r"[a-f0-9]{32}", rid):
    raise SystemExit("INVALID_ID")

p = REQUESTS / (rid + ".json")

with open("/var/lib/atlas-admin/approval.lock", "a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)

    d = json.loads(p.read_text())

    if d["status"] != "PENDING_LOCAL_APPROVAL":
        raise SystemExit("INVALID_STATUS")

    if not 0 <= time.time() - d["created"] <= 3600:
        raise SystemExit("REQUEST_EXPIRED")

    if d["service"] not in SERVICES:
        raise SystemExit("SERVICE_DENIED")

    if d["operation"] not in ("start", "stop", "restart"):
        raise SystemExit("OPERATION_DENIED")

    print(json.dumps(d, indent=2))

    if input("Type APPROVE to execute: ") != "APPROVE":
        raise SystemExit("CANCELLED")

    def save():
        tmp = p.with_suffix(".tmp")
        with tmp.open("w") as f:
            json.dump(d, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)

    d["status"] = "EXECUTING"
    d["approved_at"] = time.time()
    save()

    try:
        result = subprocess.run([
            "/usr/bin/systemctl",
            "--no-ask-password",
            "--no-block",
            d["operation"],
            d["service"] + ".service"
        ], timeout=20)

        d["status"] = (
            "QUEUED" if result.returncode == 0 else "FAILED"
        )
        d["exit_code"] = result.returncode

    except Exception as exc:
        d["status"] = "FAILED"
        d["error_type"] = type(exc).__name__

    d["finished_at"] = time.time()
    save()

    print(json.dumps(d, indent=2))
