import os
import json
import time
import uuid
import logging
import functools
import inspect

from datetime import datetime, timezone
from logging.handlers import WatchedFileHandler

LOGGER = logging.getLogger("portfolio.audit")
LOGGER.setLevel(logging.INFO)
LOGGER.propagate = False

if not LOGGER.handlers:

    handler = WatchedFileHandler(
        "/var/log/portfolio-agent/audit.log",
        encoding="utf-8"
    )

    handler.setFormatter(
        logging.Formatter("%(message)s")
    )

    LOGGER.addHandler(handler)

def record(event, **fields):

    entry = {
        "timestamp": datetime.now().astimezone().isoformat(),
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "service": "portfolio-mcp",
        "pid": os.getpid(),
        "event": event,
        **fields
    }

    LOGGER.info(
        json.dumps(
            entry,
            ensure_ascii=False
        )
    )

def result_status(result):

    if isinstance(result, dict):

        status = str(
            result.get("status", "")
        ).upper()

        if status in (
            "ERROR",
            "FAIL",
            "FAILED",
            "TIMEOUT",
            "AUTH_REQUIRED",
            "CAPTCHA_REQUIRED"
        ):
            return status

    return "RETURNED"

def audited(function):

    @functools.wraps(function)
    def wrapper(*args, **kwargs):

        request_id = str(uuid.uuid4())
        start = time.monotonic()

        record(
            "TOOL_START",
            request_id=request_id,
            tool=function.__name__
        )

        try:

            result = function(*args, **kwargs)

            record(
                "TOOL_END",
                request_id=request_id,
                tool=function.__name__,
                status=result_status(result),
                duration_ms=round(
                    (time.monotonic() - start) * 1000
                ),
                result_type=type(result).__name__
            )

            return result

        except Exception as exc:

            record(
                "TOOL_ERROR",
                request_id=request_id,
                tool=function.__name__,
                error_type=type(exc).__name__,
                duration_ms=round(
                    (time.monotonic() - start) * 1000
                )
            )

            raise

    if inspect.iscoroutinefunction(function):
        raise RuntimeError(
            "Async audit wrapper not configured"
        )

    return wrapper
