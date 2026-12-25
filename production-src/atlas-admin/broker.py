import file_manager
import os
import pwd
import json
import socket
import struct
import subprocess
import hashlib
import time
import uuid
import stat
from pathlib import Path

STATE = Path("/var/lib/atlas-admin")
REQUESTS = STATE / "requests"
SOCK = "/run/atlas-admin/control.sock"

SERVICES = frozenset({
    "portfolio-backtest",
    "portfolio-research",
    "portfolio-universe",
    "portfolio-fundamental",
    "portfolio-quality",
    "portfolio-status",
    "portfolio-capital-engine",
    "portfolio-capital-publish",
    "portfolio-codal-collector",
    "portfolio-codal-progress",
    "portfolio-codal-identity-refresh",
    "portfolio-tsetmc-bootstrap",
    "portfolio-tsetmc-progress",
})

SOURCE = Path(
    "/var/lib/portfolio-capital-audit/"
    "tsetmc-collector-v1/code"
)

FILES = frozenset({
    "tsetmc_collector.py",
    "tsetmc_catalog_refresh.py",
    "tsetmc_combined_bootstrap.py",
    "tsetmc_bootstrap.py",
    "tsetmc_progress.py",
    "tsetmc_flow_queue.py",
    "tsetmc_evidence_audit.py",
    "tsetmc_quarantine_recovery.py",
})

def audit(action, **fields):
    print(json.dumps({
        "timestamp": time.time(),
        "action": action,
        **fields
    }, ensure_ascii=False), flush=True)

def execute(argv):
    p = subprocess.run(
        argv,
        capture_output=True,
        text=True,
        timeout=20,
        shell=False,
        env={
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "SYSTEMD_PAGER": "cat"
        }
    )
    return {
        "status": "OK" if p.returncode == 0 else "ERROR",
        "exit_code": p.returncode,
        "output": p.stdout[:120000]
    }

def handle(d):
    action = d.get("action")

    if action in (
        "file_inventory",
        "backup_create",
        "backup_list",
        "patch_prepare",
        "patch_apply",
        "patch_rollback"
    ):
        result = file_manager.handle(d)
        audit(
            "FILE_ADMIN",
            operation=action,
            name=result.get("name"),
            id=result.get("id"),
            status=result.get("status")
        )
        return result

    if action == "capabilities":
        return {
            "status": "OK",
            "version": "3.2.0",
            "services": sorted(SERVICES),
            "source_files": sorted(FILES),
            "arbitrary_shell": False,
            "credentials_access": False,
            "service_changes_require_local_approval": False,
            "direct_service_operations": True,
            "direct_timer_operations": True,
            "file_management": True,
            "transactional_patch": True,
            "automatic_service_restart": False
        }

    if action == "source_inventory":
        return {
            "status": "OK",
            "files": sorted(
                p.name for p in SOURCE.glob("*.py")
                if p.name in FILES
                and not p.is_symlink()
            )
        }

    if action == "source_read":
        name = d.get("name")
        if name not in FILES:
            raise PermissionError()

        p = SOURCE / name

        if p.resolve() != p:
            raise PermissionError()

        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode):
                raise PermissionError()
            if st.st_size > 262144:
                raise ValueError("FILE_TOO_LARGE")
            data = f.read(262145)

        content = data.decode("utf-8")
        offset = d.get("offset", 0)
        limit = d.get("limit", 3000)

        if type(offset) is not int or not 0 <= offset <= len(content):
            raise ValueError("INVALID_OFFSET")

        if type(limit) is not int or not 1 <= limit <= 3000:
            raise ValueError("INVALID_LIMIT")

        end = min(offset + limit, len(content))

        return {
            "status": "OK",
            "name": name,
            "sha256": hashlib.sha256(data).hexdigest(),
            "offset": offset,
            "next_offset": end,
            "total_chars": len(content),
            "eof": end == len(content),
            "content": content[offset:end]
        }

    if action == "journal_summary":
        service = d.get("service")
        if service not in SERVICES:
            raise PermissionError()

        import re

        p = execute([
            "/usr/bin/journalctl",
            "--no-pager",
            "-u", service + ".service",
            "-n", "200",
            "-o", "cat"
        ])

        patterns = {
            "NETWORK": r"URLError|connection reset|network unreachable",
            "TIMEOUT": r"timeout|timed out",
            "CATALOG_AGE": r"CATALOG_AGE",
            "MAPPING_CONFLICT": r"MAPPING_CONFLICT",
            "SOURCE_REVIEW": r"SOURCE_REVIEW",
            "DATABASE": r"database is locked|sqlite.*error",
            "PROCESS_ERROR": r"Traceback|ValueError|failed"
        }

        return {
            "status": p["status"],
            "service": service,
            "categories": {
                k: len(re.findall(v, p["output"], re.I))
                for k, v in patterns.items()
            },
            "raw_messages_exposed": False
        }

    if action == "unit_manage":
        service = d.get("service")
        operation = d.get("operation")
        kind = d.get("kind", "service")

        if service not in SERVICES:
            raise PermissionError("SERVICE_SCOPE")

        if kind not in ("service", "timer"):
            raise PermissionError("UNIT_SCOPE")

        if operation not in (
            "start", "stop", "restart", "reset-failed"
        ):
            raise PermissionError("OPERATION_SCOPE")

        unit = service + "." + kind

        if operation in ("start", "restart") and kind == "service":
            current = execute([
                "/usr/bin/systemctl",
                "show", unit,
                "--property=ActiveState",
                "--value"
            ])

            if current["output"].strip() in (
                "activating", "deactivating"
            ):
                return {
                    "status": "BUSY",
                    "unit": unit,
                    "operation": operation
                }

        audit(
            "ROOT_OPERATION_REQUEST",
            unit=unit,
            operation=operation
        )

        result = execute([
            "/usr/bin/systemctl",
            "--no-ask-password",
            "--no-block",
            operation,
            unit
        ])

        audit(
            "ROOT_OPERATION_RESULT",
            unit=unit,
            operation=operation,
            exit_code=result["exit_code"]
        )

        return {
            "status": (
                "QUEUED"
                if result["exit_code"] == 0
                else "ERROR"
            ),
            "unit": unit,
            "operation": operation,
            "exit_code": result["exit_code"]
        }

    if action == "prepare":
        service = d.get("service")
        operation = d.get("operation")

        if service not in SERVICES:
            raise PermissionError()

        if operation not in ("start", "stop", "restart"):
            raise PermissionError()

        pending = list(REQUESTS.glob("*.json"))
        if len(pending) >= 100:
            raise ValueError("REQUEST_LIMIT")

        rid = uuid.uuid4().hex

        request = {
            "id": rid,
            "service": service,
            "operation": operation,
            "created": time.time(),
            "status": "PENDING_LOCAL_APPROVAL"
        }

        with (REQUESTS / (rid + ".json")).open("x") as f:
            json.dump(request, f)
            f.flush()
            os.fsync(f.fileno())

        audit("CHANGE_PREPARED", **request)
        return request

    if action == "change_status":
        rid = d.get("id")

        if not isinstance(rid, str) or len(rid) != 32:
            raise ValueError()

        if any(c not in "0123456789abcdef" for c in rid):
            raise ValueError()

        return json.loads(
            (REQUESTS / (rid + ".json")).read_text()
        )

    raise PermissionError()

if __name__ == "__main__":
    account = pwd.getpwnam("portfolio-mcp")

    if os.path.exists(SOCK):
        os.unlink(SOCK)

    with socket.socket(socket.AF_UNIX) as s:
        s.bind(SOCK)
        os.chown(SOCK, 0, account.pw_gid)
        os.chmod(SOCK, 0o660)
        s.listen(8)

        audit("BROKER_READY")

        while True:
            c, _ = s.accept()

            with c:
                try:
                    c.settimeout(10)

                    peer = struct.unpack(
                        "3i",
                        c.getsockopt(
                            socket.SOL_SOCKET,
                            socket.SO_PEERCRED,
                            12
                        )
                    )[1]

                    if peer != account.pw_uid:
                        raise PermissionError()

                    raw = c.makefile("rb").readline(65537)

                    if not raw or len(raw) > 65536:
                        raise ValueError()

                    request = json.loads(raw)
                    result = handle(request)

                    audit(
                        "REQUEST",
                        operation=request.get("action"),
                        status=result.get("status")
                    )

                except Exception as exc:
                    result = {
                        "status": "ERROR",
                        "error_type": type(exc).__name__
                    }

                try:
                    c.sendall(
                        json.dumps(
                            result,
                            ensure_ascii=False
                        ).encode() + b"\n"
                    )
                except OSError:
                    pass
