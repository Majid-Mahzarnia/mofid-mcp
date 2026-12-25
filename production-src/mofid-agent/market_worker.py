import os
import time
import uuid
import fcntl
import subprocess

# AUTH_GUARD_V10
from auth_guard import (
    guard_status,
    record_block,
    classify_scanner_error
)

from market_manager import (
    CONTROL,
    REPORT,
    STATE,
    REQUEST,
    QUEUE_LOCK,
    INTERVAL,
    HORIZONS,
    now,
    read_json,
    atomic_json,
    age_seconds
)

from market_storage import (
    connect as storage_connect,
    import_scan,
    import_portfolio
)

SCANNER = "/opt/mofid-agent/scan_market.py"
PYTHON = "/opt/mofid-agent/venv/bin/python"

WORKER_LOCK = CONTROL / "market-worker.lock"

def log(event, **fields):

    print(
        now(),
        event,
        fields,
        flush=True
    )

def run():

    with WORKER_LOCK.open("a") as worker:

        try:
            fcntl.flock(
                worker,
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )

        except BlockingIOError:
            return

        with QUEUE_LOCK.open("a") as queue:

            fcntl.flock(queue, fcntl.LOCK_EX)

            request = read_json(REQUEST, None)
            state = read_json(STATE, {})
            previous = read_json(REPORT, {})

            guard = guard_status()

            if guard.get("blocked"):

                reason = guard["reason"]

                status = (
                    "WAITING_FOR_AUTH"
                    if reason == "AUTH_REQUIRED"
                    else "WAITING_FOR_SESSION_CHECK"
                    if reason == "SESSION_CHECK_REQUIRED"
                    else "API_COOLDOWN"
                )

                if (
                    state.get("status") != status
                    or state.get("guard_reason") != reason
                ):

                    state.update({
                        "status": status,
                        "stage": status,
                        "guard_reason": reason,
                        "authentication_required":
                            guard.get(
                                "authentication_required"
                            ),
                        "error": None
                    })

                    atomic_json(STATE, state)

                    log(
                        "MARKET_SCAN_PAUSED",
                        reason=reason
                    )

                return

            if request is None:

                last_attempt = state.get(
                    "last_attempt_epoch",
                    0
                )

                elapsed = time.time() - last_attempt

                if last_attempt and elapsed < INTERVAL:
                    return

                if not last_attempt:

                    report_age = age_seconds(
                        previous.get("generated_at")
                    )

                    if (
                        report_age is not None
                        and report_age < INTERVAL
                    ):
                        return

                request = {
                    "request_id": str(uuid.uuid4()),
                    "trigger": "SCHEDULED"
                }

            started = time.monotonic()

            current = {
                "status": "RUNNING",
                "stage": "MARKET_SCAN",
                "request_id": request["request_id"],
                "trigger": request["trigger"],
                "started_at": now(),
                "last_attempt_epoch": time.time(),
                "completed_at": None,
                "error": None,
                "last_success_at": state.get(
                    "last_success_at"
                )
            }

            atomic_json(STATE, current)

            REQUEST.unlink(missing_ok=True)

        log(
            "MARKET_SCAN_START",
            request_id=current["request_id"]
        )

        try:

            process = subprocess.run(
                [PYTHON, SCANNER],
                cwd="/home/mofid-agent",
                timeout=900,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                check=False
            )

            stderr = process.stderr or ""

            # Only known scanner diagnostics are logged.
            allowed = (
                "ATLAS_MAP_INPUT:",
                "ATLAS_MAP_SOURCE:",
                "ATLAS_BATCH_INPUT:",
                "ATLAS_BATCH_COVERAGE:",
                "COVERAGE_OPTIMIZATION:",
                "INDEPENDENT_FINANCIAL_DISABLED:",
                "STANDARD_QUOTE_GATE:",
                "STANDARD_VALIDATION_SKIP:",
                "HISTORY_ONLY_SAVED:",
                "LIMITED_HISTORY_STORED ",
                "HISTORY_REPLACEMENT_BLOCKED ",
                "HISTORY_SYNC ",
                "HISTORY_COOLDOWN_SKIP:",
                "PRIMARY_HISTORY_RESERVED:",
                "V95_HISTORY_RESERVED:",
                "V96_FINANCIAL_PRIORITY:",
                "V96_FINANCIAL_OPERATION:",
                "STANDARD_PRIORITY_V4:",
                "INDEPENDENT_FINANCIAL_ATTEMPT:",
                "INDEPENDENT_FINANCIAL_SUCCESS:",
                "INDEPENDENT_FINANCIAL_SKIP:"
            )

            import re

            for line in stderr.splitlines():

                if (
                    line.startswith(allowed)
                    and len(line) <= 400
                    and re.fullmatch(
                        r"[A-Za-z0-9_: .-]+",
                        line
                    )
                ):

                    print(line, flush=True)

            if process.returncode != 0:
                # Never publish exception messages, source lines or raw stderr.
                frames = []
                for line in stderr.splitlines():
                    match = re.fullmatch(r'  File "(/opt/mofid-agent/[A-Za-z0-9_]+\.py)", line ([0-9]{1,7})(?:, in [A-Za-z0-9_<>]+)?', line)
                    if match:
                        frames.append((os.path.basename(match.group(1)), int(match.group(2))))
                terminal = stderr.strip().splitlines()[-1:]
                kind = "UNKNOWN"
                if terminal:
                    match = re.match(r'^([A-Za-z_][A-Za-z0-9_.]{0,100})(?::|$)', terminal[0])
                    if match and match.group(1).split('.')[-1] in {
                        'RuntimeError', 'ValueError', 'TypeError', 'KeyError',
                        'IndexError', 'AttributeError', 'NameError', 'UnboundLocalError',
                        'FileNotFoundError', 'PermissionError', 'OSError', 'TimeoutError',
                        'JSONDecodeError', 'OperationalError', 'IntegrityError', 'Error',
                        'ImportError', 'ModuleNotFoundError', 'ZeroDivisionError', 'StopIteration',
                        'AssertionError', 'OverflowError', 'TargetClosedError'
                    }:
                        kind = match.group(1).split('.')[-1]
                current['scanner_diagnostic'] = {
                    'returncode': process.returncode, 'exception_type': kind,
                    'frames': frames[-8:]
                }
                log('MARKET_SCANNER_DIAGNOSTIC', **current['scanner_diagnostic'])


                reason = classify_scanner_error(
                    stderr
                )

                if reason:

                    record_block(reason, "MARKET")

                    status = (
                        "WAITING_FOR_AUTH"
                        if reason == "AUTH_REQUIRED"
                        else "WAITING_FOR_SESSION_CHECK"
                        if reason == "SESSION_CHECK_REQUIRED"
                        else "API_COOLDOWN"
                    )

                    current.update({
                        "status": status,
                        "stage": status,
                        "guard_reason": reason,
                        "completed_at": now(),
                        "authentication_required":
                            reason == "AUTH_REQUIRED",
                        "duration_seconds": round(
                            time.monotonic() - started,
                            2
                        ),
                        "error": reason
                    })

                    atomic_json(STATE, current)

                    log(
                        "MARKET_SCAN_PAUSED",
                        reason=reason
                    )

                    return

                # Only expose exact known terminal exception codes.
                terminal = stderr.strip().splitlines()[-1:]
                known = {"RuntimeError: " + code: code for code in (
                    "MARKET_SOURCE_EMPTY", "NO_ELIGIBLE_BATCH", "NO_ANALYZED_SYMBOLS",
                    "MARKET_MAP_FAILED", "BATCH_FAILED",
                    "INSUFFICIENT MARKET DATA", "MARKET MAP NOT VALID"
                )}
                if terminal and terminal[0] in known:
                    raise RuntimeError(known[terminal[0]])
                raise RuntimeError(
                    "Scanner exit code "
                    + str(process.returncode)
                )

            report = read_json(REPORT, None)

            if not report:
                raise RuntimeError("Report missing")

            if not report.get("run_id"):
                raise RuntimeError("Run ID missing")

            if report["run_id"] == previous.get("run_id"):
                raise RuntimeError("Report was not updated")

            rankings = report.get("rankings", {})

            if not all(
                horizon in rankings
                for horizon in HORIZONS
            ):
                raise RuntimeError("Missing horizon")

            if not report.get("analyzed", 0):
                raise RuntimeError("No analyzed instruments")

            # MARKET_TRANSACTION_FIX_V3

            current["stage"] = "FLOW_ENRICHMENT"
            atomic_json(STATE, current)

            try:
                from market_flow_integration import (
                    read_report as flow_read_report,
                    enrich as flow_enrich,
                    write_report as flow_write_report
                )

                subprocess.run(
                    [
                        PYTHON,
                        "/opt/mofid-agent/collect_symbol_flow.py"
                    ],
                    timeout=120,
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )

                flow_report = flow_read_report(REPORT)
                flow_report = flow_enrich(flow_report)
                flow_write_report(flow_report, REPORT)

            except Exception as flow_error:
                log(
                    "OPTIONAL_FLOW_ERROR",
                    error=type(flow_error).__name__
                )

            current["stage"] = "DATABASE_IMPORT"
            atomic_json(STATE, current)

            storage = storage_connect()

            try:
                with storage:
                    import_scan(storage, REPORT)
                    import_portfolio(storage)

                storage.commit()

            finally:
                storage.close()

            log("DATABASE_IMPORT_COMPLETED")

            current["stage"] = "UNIVERSE_SYNC"
            atomic_json(STATE, current)

            from market_universe import main as sync_universe

            sync_universe()

            log("UNIVERSE_SYNC_COMPLETED")

            current["stage"] = "GLOBAL_AGGREGATION"
            atomic_json(STATE, current)

            from market_global_runtime import (
                ensure_global_consistency,
                select_report
            )

            coverage = ensure_global_consistency()

            global_report = select_report()

            if global_report.get("report_scope") != "AGGREGATED_MARKET":
                raise RuntimeError("GLOBAL_REPORT_NOT_ACTIVE")

            if global_report.get("source_latest_run_id") != report["run_id"]:
                raise RuntimeError("GLOBAL_REPORT_RUN_MISMATCH")

            log(
                "GLOBAL_AGGREGATION_COMPLETED",
                analyzed=global_report.get("analyzed"),
                coverage=coverage
            )

            current.update({
                "status": "SUCCESS",
                "stage": "COMPLETED",
                "completed_at": now(),
                "last_success_at": now(),
                "duration_seconds": round(
                    time.monotonic() - started,
                    2
                ),
                "run_id": report["run_id"],
                "analyzed": global_report["analyzed"],
                "batch_analyzed": report["analyzed"],
                "market_rows": report.get("market_rows"),
                "error": None
            })

            atomic_json(STATE, current)

            log(
                "MARKET_SCAN_SUCCESS",
                run_id=report["run_id"],
                analyzed=report["analyzed"]
            )

        except Exception as exc:

            current.update({
                "status": "FAILED",
                "failed_stage": current.get("stage"),
                "stage": "FAILED",
                "completed_at": now(),
                "error": type(exc).__name__,
                "failure_reason": str(exc) if isinstance(exc, RuntimeError) and str(exc) in ("MARKET_SOURCE_EMPTY", "NO_ELIGIBLE_BATCH", "NO_ANALYZED_SYMBOLS", "MARKET_MAP_FAILED", "BATCH_FAILED", "INSUFFICIENT MARKET DATA", "MARKET MAP NOT VALID") else "DETAIL_NOT_EXPOSED",
                "duration_seconds": round(
                    time.monotonic() - started,
                    2
                )
            })

            atomic_json(STATE, current)

            log(
                "MARKET_SCAN_FAILED",
                error=type(exc).__name__,
                error_detail=(
                    str(exc)
                    if isinstance(exc, RuntimeError)
                    and (
                        str(exc) in (
                            "MARKET_SOURCE_EMPTY", "NO_ELIGIBLE_BATCH",
                            "NO_ANALYZED_SYMBOLS",
                            "MARKET_MAP_FAILED",
                            "BATCH_FAILED",
                            "INSUFFICIENT MARKET DATA",
                            "MARKET MAP NOT VALID",
                            "Report missing",
                            "Run ID missing",
                            "Report was not updated",
                            "Missing horizon",
                            "No analyzed instruments",
                            "GLOBAL_REPORT_NOT_ACTIVE",
                            "GLOBAL_REPORT_RUN_MISMATCH"
                        )
                        or (
                            str(exc).startswith("Scanner exit code ")
                            and str(exc).split()[-1].lstrip("-").isdigit()
                        )
                    )
                    else "DETAIL_NOT_EXPOSED"
                ),
                failed_stage=current.get("failed_stage")
            )

            raise SystemExit(1)

if __name__ == "__main__":
    run()
