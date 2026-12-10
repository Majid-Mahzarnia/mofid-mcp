import os
import re
import sys
import json
import time
import fcntl
import pathlib
import subprocess

os.umask(0o077)

STATE = pathlib.Path(
    "/var/lib/portfolio-universe"
)

SCRIPT = pathlib.Path(
    "/opt/portfolio-research/universe_normalization.py"
)

KEEP_REPORTS = 24
MAX_AGE = 86400

with (STATE / "automation.lock").open("a") as lock:

    try:
        fcntl.flock(
            lock,
            fcntl.LOCK_EX | fcntl.LOCK_NB
        )
    except BlockingIOError:
        print("UNIVERSE_BUSY")
        sys.exit(0)

    started = time.monotonic()

    # UNIVERSE_BOUNDED_RETRY
    for attempt in range(3):

        remaining = 120 - (time.monotonic() - started)

        if remaining <= 1:
            raise RuntimeError("UNIVERSE_DEADLINE")

        result = subprocess.run(
            ["/usr/bin/python3", str(SCRIPT)],
            stdout=subprocess.DEVNULL,
            stderr=None,
            timeout=remaining
        )

        if result.returncode == 0:
            break

        print(
            "UNIVERSE_RETRY:",
            attempt + 1,
            result.returncode,
            flush=True
        )

        if attempt < 2:
            time.sleep(3 if attempt == 0 else 10)

    if result.returncode:
        raise RuntimeError(
            "UNIVERSE_EXIT_" + str(result.returncode)
        )

    latest = STATE / "latest.json"

    data = json.loads(
        latest.read_text(encoding="utf-8")
    )

    summary = data["summary"]

    if summary["status"] != "SUCCESS":
        raise RuntimeError("INVALID_UNIVERSE_STATUS")

    if summary["external_api_requests"] != 0:
        raise RuntimeError("UNEXPECTED_API_REQUESTS")

    if summary["market_database_modified"]:
        raise RuntimeError("UNEXPECTED_DATABASE_CHANGE")

    age = time.time() - latest.stat().st_mtime

    if not 0 <= age < 180:
        raise RuntimeError("STALE_UNIVERSE_REPORT")

    reports = sorted(
        (
            p for p in STATE.iterdir()
            if p.is_file()
            and not p.is_symlink()
            and re.fullmatch(
                r"universe-v92-\d{8}-\d{6}-\d{6}\.json",
                p.name
            )
        ),
        key=lambda p: p.stat().st_mtime,
        reverse=True
    )

    removed = 0

    for index, path in enumerate(reports):

        if index == 0:
            continue

        age = time.time() - path.stat().st_mtime

        if (
            index >= KEEP_REPORTS
            and age > MAX_AGE
        ):
            path.unlink()
            removed += 1

    print(json.dumps({
        "status": "SUCCESS",
        "automation_version": "9.3.0",
        "raw_coverage": summary["raw_coverage"],
        "normalized_scenario": summary[
            "high_confidence_scenario"
        ],
        "official_relationships_verified": False,
        "removed_old_reports": removed,
        "duration_seconds": round(
            time.monotonic() - started, 2
        ),
        "external_api_requests": 0
    }, ensure_ascii=False))
