import os
import sys
import json
import time
import uuid
import fcntl
import shutil
import subprocess

# AUTH_GUARD_V10
from auth_guard import guard_status, record_block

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
    from run_telemetry import Run
    spool=CONTROL / "performance"
    spool.mkdir(mode=0o700,exist_ok=True)
    engines={"portfolio_final.py":"Portfolio Export", "export_history.py":"History Export", "build_report.py":"Report Build"}
    run=Run(spool,engine=engines[script])
    # The report subprocess can outlive its parent; parent death is not proof.
    if script=="build_report.py":run.owner=None
    if script=="build_report.py":run.sample(0,1)
    try:
        _run_stage(name,script,timeout,run.id)
    except BaseException:
        # Child may already have published progress; do not overwrite it.
        if script=="build_report.py":run.sample(0,1,"FAILED")
        raise
    if script=="build_report.py":run.sample(1,1,"COMPLETED")

def _run_stage(name, script, timeout, run_id):

    update_state(stage=name)

    log(
        "STAGE_START",
        stage=name
    )

    started = time.monotonic()

    env = dict(os.environ)
    env["ATLAS_RUN_ID"] = run_id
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
        cwd=str(HOME), env=env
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

        # REFRESH_SAFE_DIAGNOSTICS_V94
        safe_errors = {
            "INVALID XLSX": "INVALID_XLSX",
            "REPORT HAS NO HEADERS": "REPORT_NO_HEADERS",
            "DATE COLUMN MISSING": "DATE_COLUMN_MISSING",
            "DATE FILTER NOT UNIQUE": "DATE_FILTER_NOT_UNIQUE",
            "DATE FILTER REJECTED": "DATE_FILTER_REJECTED",
            "SEARCH BUTTON NOT UNIQUE": "SEARCH_BUTTON_NOT_UNIQUE",
            "SEARCH BUTTON DISABLED": "SEARCH_BUTTON_DISABLED",
            "START DATE CHANGED": "START_DATE_CHANGED",
            "END DATE CHANGED": "END_DATE_CHANGED",
            "EXPORT BUTTON NOT UNIQUE": "EXPORT_BUTTON_NOT_UNIQUE",
            "EXPORT BUTTON DISABLED": "EXPORT_BUTTON_DISABLED",
            "DOWNLOAD FAILED": "DOWNLOAD_FAILED",
            "DOWNLOADED FILE NOT FOUND": "DOWNLOAD_FILE_NOT_FOUND",
            "INVALID DOWNLOAD FORMAT": "INVALID_DOWNLOAD_FORMAT"
        }

        categories = {
            "TRANSACTIONS",
            "TRADES"
        }

        safe_exception_types = {
            "TimeoutError",
            "RuntimeError",
            "Error",
            "TargetClosedError",
            "FileNotFoundError",
            "PermissionError",
            "BadZipFile",
            "InvalidFileException",
            "ValueError",
            "KeyError",
            "IndexError",
            "OSError"
        }

        events = []
        category = "UNKNOWN"
        checkpoint = "UNKNOWN"

        for raw_line in output.splitlines():

            line = raw_line.strip()

            for candidate in categories:

                if line == "========== " + candidate + " ==========":

                    category = candidate
                    checkpoint = "CATEGORY_START"

                    events.append({
                        "category": category,
                        "event": checkpoint
                    })

            if line == "========== APPLY DATE FILTER ==========":

                checkpoint = "APPLY_DATE_FILTER"

            elif line == "DATE FILTER: ACCEPTED BY UI":

                checkpoint = "DATE_FILTER_ACCEPTED"

            elif line == "========== DOWNLOAD HISTORY ==========":

                checkpoint = "DOWNLOAD_STARTED"

            elif line.startswith("SAVED FILE:"):

                checkpoint = "DOWNLOAD_SAVED"

            elif line == "HISTORY EXPORT: PASS":

                checkpoint = "EXPORT_COMPLETED"

                events.append({
                    "category": category,
                    "event": checkpoint
                })

            elif line.startswith("ERROR TYPE:"):

                error_type = line.split(":", 1)[1].strip()

                events.append({
                    "category": category,
                    "checkpoint": checkpoint,
                    "error_type": (
                        error_type
                        if error_type in safe_exception_types
                        else "OTHER_EXCEPTION"
                    )
                })

            elif line.startswith("ERROR:"):

                error_text = line.split(":", 1)[1].strip()

                events.append({
                    "category": category,
                    "checkpoint": checkpoint,
                    "reason": safe_errors.get(
                        error_text,
                        "UNCLASSIFIED_ERROR"
                    )
                })

            elif line in {
                "TRANSACTIONS: PASS",
                "TRANSACTIONS: FAIL",
                "TRADES: PASS",
                "TRADES: FAIL"
            }:

                events.append({
                    "event": line
                })

        log(
            "STAGE_SAFE_DIAGNOSTICS",
            stage=name,
            last_category=category,
            last_checkpoint=checkpoint,
            events=events[-40:],
            raw_output_logged=False
        )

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

def options_refresh_status(open_tabs=None):
    # No authorized options page is available in this worker yet.
    # Invalidate previous UI evidence, never infer an empty account.
    try:
        from options_browser_bridge import capture_authorized_tabs
        capture_authorized_tabs(open_tabs, CONTROL, owner=os.geteuid())
    except Exception as exc:
        log("OPTIONS_STATUS_FAILED", error_type=type(exc).__name__)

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

    from run_retention import recover
    recover(CONTROL / "performance")
    state = read_json(STATE)

    guard = guard_status()

    if guard.get("blocked"):

        options_refresh_status()

        reason = guard["reason"]

        status = (
            "AUTH_REQUIRED"
            if reason == "AUTH_REQUIRED"
            else "WAITING_FOR_SESSION_CHECK"
            if reason == "SESSION_CHECK_REQUIRED"
            else "API_COOLDOWN"
        )

        if (
            state.get("status") != status
            or state.get("guard_reason") != reason
        ):

            update_state(
                status=status,
                stage=status,
                guard_reason=reason,
                authentication_required=guard.get(
                    "authentication_required"
                )
            )

            log(
                "REFRESH_PAUSED",
                reason=reason
            )

        sys.exit(0)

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

    options_refresh_status()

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
            error_type=None,
            guard_reason=None,
            authentication_required=False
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

        if str(exc) == "AUTH_REQUIRED":

            # The existing refresh error may indicate
            # authentication or location failure.
            record_block(
                "SESSION_CHECK_REQUIRED",
                "REFRESH"
            )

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
