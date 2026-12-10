
# AUTH_GUARD_V10

import os
import json
import time
import fcntl
import tempfile

from pathlib import Path
from datetime import datetime, timezone

HOME = Path.home()

AUTH_STATE = HOME / "auth/state.json"

GUARD_STATE = HOME / "auth/guard.json"

GUARD_LOCK = HOME / "auth/guard.lock"

COOLDOWNS = {
    "AUTH_REQUIRED": 900,
    "SESSION_CHECK_REQUIRED": 900,
    "HTTP_403": 3600,
    "HTTP_429": 1800
}

def now():
    return datetime.now(timezone.utc).isoformat()

def read(path):

    try:
        data = json.loads(
            path.read_text(encoding="utf-8")
        )

        return data if isinstance(data, dict) else {}

    except (OSError, ValueError):
        return {}

def timestamp(value):

    try:
        dt = datetime.fromisoformat(value)

        if dt.tzinfo is None:
            return 0

        return dt.timestamp()

    except (TypeError, ValueError):
        return 0

def atomic_write(data):

    fd, temporary = tempfile.mkstemp(
        prefix=".auth-guard-",
        dir=GUARD_STATE.parent
    )

    try:

        with os.fdopen(
            fd, "w", encoding="utf-8"
        ) as stream:

            json.dump(
                data, stream,
                ensure_ascii=False,
                allow_nan=False
            )

            stream.flush()
            os.fsync(stream.fileno())

        os.chmod(temporary, 0o600)
        os.replace(temporary, GUARD_STATE)

    finally:

        if os.path.exists(temporary):
            os.unlink(temporary)

def classify_scanner_error(stderr):

    lines = (stderr or "").splitlines()

    for line in reversed(lines):

        value = line.strip()

        for code in (
            "401", "403", "429"
        ):

            if value == (
                "RuntimeError: STOP_HTTP_" + code
            ):

                return (
                    "SESSION_CHECK_REQUIRED"
                    if code == "401"
                    else "HTTP_" + code
                )

        if value == "RuntimeError: AUTH_REQUIRED":
            return "SESSION_CHECK_REQUIRED"

    return None

def record_block(reason, source):

    if reason not in COOLDOWNS:
        raise ValueError("INVALID_GUARD_REASON")

    GUARD_STATE.parent.mkdir(
        mode=0o700,
        exist_ok=True
    )

    with GUARD_LOCK.open("a") as lock:

        fcntl.flock(
            lock,
            fcntl.LOCK_EX
        )

        current = read(GUARD_STATE)

        epoch = time.time()

        if (
            current.get("reason") in {
                "HTTP_403", "HTTP_429"
            }
            and current.get("retry_after_epoch", 0)
                > epoch
        ):

            return current

        data = {
            "status": "BLOCKED",
            "reason": reason,
            "source": source,
            "blocked_at": now(),
            "blocked_epoch": epoch,
            "retry_after_epoch": (
                epoch + COOLDOWNS[reason]
            )
        }

        atomic_write(data)

        return data

def guard_status():

    GUARD_STATE.parent.mkdir(
        mode=0o700,
        exist_ok=True
    )

    with GUARD_LOCK.open("a") as lock:

        fcntl.flock(
            lock,
            fcntl.LOCK_EX
        )

        state = read(GUARD_STATE)

        reason = state.get("reason")

        auth = read(AUTH_STATE)

        epoch = time.time()

        auth_updated = timestamp(
            auth.get("updated_at")
        )

        authenticated = (
            auth.get("status") == "AUTHENTICATED"
            and auth.get("authenticated") is True
        )

        if reason in (
            "AUTH_REQUIRED",
            "SESSION_CHECK_REQUIRED"
        ):

            if (
                authenticated
                and auth_updated >
                    state.get("blocked_epoch", 0)
            ):

                atomic_write({
                    "status": "CLEAR",
                    "cleared_at": now(),
                    "reason": "SESSION_VERIFIED"
                })

                return {"blocked": False}

            if (
                auth.get("status") == "AUTH_REQUIRED"
                and auth_updated >=
                    state.get("blocked_epoch", 0)
            ):

                return {
                    "blocked": True,
                    "reason": "AUTH_REQUIRED",
                    "authentication_required": True,
                    "retry_after_seconds": None
                }

        if (
            state.get("status") == "BLOCKED"
            and epoch <
                state.get("retry_after_epoch", 0)
        ):

            return {
                "blocked": True,
                "reason": reason,
                "authentication_required": (
                    reason == "AUTH_REQUIRED"
                ),
                "retry_after_seconds": round(
                    state["retry_after_epoch"] - epoch
                )
            }

        if (
            auth.get("status") == "AUTH_REQUIRED"
            and auth.get("authenticated") is False
        ):

            return {
                "blocked": True,
                "reason": "AUTH_REQUIRED",
                "authentication_required": True,
                "retry_after_seconds": None
            }

        return {"blocked": False}
