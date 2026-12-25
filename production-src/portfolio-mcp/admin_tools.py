"""ATLAS restricted administration interface."""

import subprocess
import shutil
import os

SERVICES = frozenset({
    "portfolio-mcp",
    "portfolio-tunnel",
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
    "portfolio-control-center",
    "portfolio-control-gateway",
    "mofid-browser",
    "mofid-market",
    "mofid-refresh",
})

def run(argv):
    try:
        p = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=15,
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
            "output": p.stdout[:65536],
            "error": p.stderr[:4096]
        }
    except Exception as exc:
        return {
            "status": "ERROR",
            "error_type": type(exc).__name__
        }

def register_admin_tools(mcp, audited):

    @mcp.tool()
    @audited
    def admin_capabilities() -> dict:
        """Return restricted ATLAS administration capabilities."""
        return {
            "status": "OK",
            "version": "1.0.0",
            "mode": "READ_ONLY",
            "services": sorted(SERVICES),
            "arbitrary_shell": False,
            "root_access": False,
            "file_write": False,
            "service_control": False
        }

    @mcp.tool()
    @audited
    def admin_service_status(service: str) -> dict:
        """Inspect an allowlisted ATLAS systemd service."""
        if service not in SERVICES:
            return {"status": "ERROR", "reason": "NOT_ALLOWED"}

        return run([
            "/usr/bin/systemctl", "show",
            service + ".service",
            "--no-pager",
            "-p", "LoadState",
            "-p", "ActiveState",
            "-p", "SubState",
            "-p", "Result",
            "-p", "MainPID",
            "-p", "NRestarts",
            "-p", "ExecMainStatus",
            "-p", "ExecMainStartTimestamp",
            "-p", "ExecMainExitTimestamp"
        ])

    @mcp.tool()
    @audited
    def admin_timer_status() -> dict:
        """Inspect allowlisted ATLAS timers."""
        result = run([
            "/usr/bin/systemctl",
            "list-timers", "--all", "--no-pager",
            "--no-legend"
        ])

        result["output"] = "\n".join(
            line for line in result["output"].splitlines()
            if any(
                name + ".timer" in line.split()
                for name in SERVICES
            )
        )
        return result

    @mcp.tool()
    @audited
    def admin_resource_status() -> dict:
        """Read server CPU, memory, uptime and disk usage."""
        disk = shutil.disk_usage("/")
        with open("/proc/meminfo") as f:
            memory = dict(
                line.split(":", 1)
                for line in f
                if ":" in line
            )

        with open("/proc/uptime") as f:
            uptime = float(f.read().split()[0])

        return {
            "status": "OK",
            "cpu_count": os.cpu_count(),
            "load_average": list(os.getloadavg()),
            "uptime_seconds": uptime,
            "memory_total": memory["MemTotal"].strip(),
            "memory_available": memory["MemAvailable"].strip(),
            "disk_total_bytes": disk.total,
            "disk_used_bytes": disk.used,
            "disk_free_bytes": disk.free
        }
