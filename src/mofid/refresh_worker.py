import os
import sys
import json
import time
import uuid
import fcntl
import shutil
import subprocess

from pathlib import Path
from datetime import datetime, timezone

os.umask(0o077)

APP = Path("/opt/mofid-agent")
HOME = Path.home()
ROOT = HOME / "reports"
CONTROL = HOME / "refresh"

STATE = CONTROL / "state.json"
REQUEST = CONTROL / "request.json"
LOCK = CONTROL / "worker.lock"

REPORT = ROOT / "mofid-report.json"
BACKUP = CONTROL / "last-good-report.json"

INTERVAL = 1800

def now():

    return datetime.now(
        timezone.utc
    ).isoformat()

def log(event, **fields):

    print(json.dumps({
        "timestamp": now(),
        "service": "mofid-refresh",
        "event": event,
        **fields
    }, ensure_ascii=False), flush=True)

def read_json(path):

    if not path.is_file():
        return {}

    with path.open(encoding="utf-8") as stream:
        return json.load(stream)

def write_json(path, data):

    temporary = path.with_name(
        path.name + "." + uuid.uuid4().hex + ".tmp"
    )

    temporary.write_text(
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    temporary.chmod(0o600)
    temporary.replace(path)

def update_state(**fields):

    state = read_json(STATE)
    state.update(fields)
    state["updated_at"] = now()

    write_json(STATE, state)

def latest(directory, pattern):

    files = list(directory.glob(pattern))

    if not files:
        return None

    return max(
        files,
        key=lambda f: f.stat().st_mtime_ns
    ).name

def sources():

    return {
        "portfolio": latest(
            ROOT,
            "portfolio-*.html"
        ),
        "transactions": latest(
            ROOT / "history",
            "transactions-history-*.xlsx"
        ),
        "orders": latest(
            ROOT / "history",
            "trades-history-*.xlsx"
        )
    }

def run_stage(name, script, timeout):

    update_state(stage=name)

    log(
        "STAGE_START",
        stage=name
    )

    started = time.monotonic()

    result = subprocess.run(
        [
            sys.executable,
            "-u",
            str(APP / script)
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=timeout,
        cwd=str(HOME)
    )

    duration = round(
        time.monotonic() - started, 2
    )

    output = result.stdout or ""

    auth_indicators = (
        "AUTHENTICATION REQUIRED",
        "AUTHENTICATION OR LOCATION INVALID",
        "SESSION OR LOCATION INVALID"
    )

    if any(
        item in output.upper()
        for item in auth_indicators
    ):

        log(
            "STAGE_ERROR",
            stage=name,
            status="AUTH_REQUIRED",
            duration_seconds=duration
        )

        raise RuntimeError("AUTH_REQUIRED")

    if result.returncode != 0:

        log(
            "STAGE_ERROR",
            stage=name,
            exit_code=result.returncode,
            duration_seconds=duration
        )

        raise RuntimeError(
            "STAGE_FAILED_" + name
        )

    log(
        "STAGE_END",
        stage=name,
        status="PASS",
        duration_seconds=duration
    )

def restore_previous():

    if BACKUP.is_file():

        temporary = ROOT / "mofid-report.restore.tmp"

        shutil.copyfile(
            BACKUP,
            temporary
        )

        temporary.chmod(0o600)
        temporary.replace(REPORT)

        log("PREVIOUS_REPORT_RESTORED")

CONTROL.mkdir(
    mode=0o700,
    exist_ok=True
)

with LOCK.open("a") as lock:

    try:

        fcntl.flock(
            lock,
            fcntl.LOCK_EX | fcntl.LOCK_NB
        )

    except BlockingIOError:

        sys.exit(0)

    state = read_json(STATE)

    requested = REQUEST.is_file()

    last_attempt = float(
        state.get("last_attempt_epoch", 0)
    )

    due = (
        time.time() - last_attempt
        >= INTERVAL
    )

    if not requested and not due:

        sys.exit(0)

    request_id = str(uuid.uuid4())

    if requested:

        request = read_json(REQUEST)

        request_id = request.get(
            "request_id",
            request_id
        )

        REQUEST.unlink(missing_ok=True)

    trigger = (
        "MCP_REQUEST"
        if requested
        else "SCHEDULED"
    )

    update_state(
        status="RUNNING",
        request_id=request_id,
        trigger=trigger,
        stage="PRE_CHECK",
        started_at=now(),
        last_attempt_epoch=time.time(),
        completed_at=None,
        duration_seconds=None,
        error=None,
        error_type=None
    )

    log(
        "REFRESH_START",
        request_id=request_id,
        trigger=trigger
    )

    started = time.monotonic()

    try:

        if not REPORT.is_file():

            raise RuntimeError(
                "PREVIOUS_REPORT_MISSING"
            )

        shutil.copyfile(
            REPORT,
            BACKUP
        )

        BACKUP.chmod(0o600)

        previous = sources()

        run_stage(
            "PORTFOLIO",
            "portfolio_final.py",
            240
        )

        run_stage(
            "HISTORY",
            "export_history.py",
            420
        )

        current = sources()

        for key in previous:

            if (
                current[key] is None
                or current[key] == previous[key]
            ):

                raise RuntimeError(
                    "SOURCE_NOT_UPDATED_" + key
                )

        log(
            "SOURCE_VALIDATION",
            status="PASS"
        )

        run_stage(
            "REPORT_ENGINE",
            "build_report.py",
            60
        )

        report = read_json(REPORT)

        if (
            report.get("provider") != "MOFID"
            or report.get("currency") != "IRR"
            or report.get("sources") != current
        ):

            raise RuntimeError(
                "REPORT_VALIDATION_FAILED"
            )

        if "summary" not in report:

            raise RuntimeError(
                "SUMMARY_MISSING"
            )

        if "portfolio" not in report:

            raise RuntimeError(
                "PORTFOLIO_MISSING"
            )

        duration = round(
            time.monotonic() - started,
            2
        )

        update_state(
            status="SUCCESS",
            stage="COMPLETED",
            completed_at=now(),
            last_success_at=now(),
            duration_seconds=duration,
            report_generated_at=report["generated_at"],
            error=None,
            error_type=None
        )

        log(
            "REFRESH_END",
            request_id=request_id,
            status="SUCCESS",
            duration_seconds=duration,
            portfolio_rows=len(
                report["portfolio"]
            ),
            transaction_records=report[
                "summary"
            ]["transaction_records"],
            order_records=report[
                "summary"
            ]["order_records"]
        )

    except Exception as exc:

        restore_previous()

        status = (
            "AUTH_REQUIRED"
            if str(exc) == "AUTH_REQUIRED"
            else "FAILED"
        )

        update_state(
            status=status,
            stage="FAILED",
            completed_at=now(),
            error_type=type(exc).__name__,
            error=(
                str(exc)
                if isinstance(exc, RuntimeError)
                else type(exc).__name__
            )
        )

        log(
            "REFRESH_END",
            request_id=request_id,
            status=status,
            error_type=type(exc).__name__
        )

        sys.exit(1)
