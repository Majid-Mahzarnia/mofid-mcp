#!/usr/bin/env python3
# PORTFOLIO_CLI_V8

import argparse
import base64
import datetime
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.request
import urllib.error

VERSION = "2.0.0-rc.1"
MCP_URL = "http://127.0.0.1:8000/mcp"
TUNNEL_HEALTH = "http://127.0.0.1:8080/health?details=true"

ALIASES = {
    "plan": "get_action_plan",
    "operational": "get_operational_status",
    "analysis": "get_portfolio_analysis",
    "risk": "get_portfolio_risk",
    "position-size": "get_position_size",
    "strategies": "get_strategy_status",

    "test": "test_connection",
    "holdings": "get_portfolio",
    "browser-status": "browser_status",
    "browser-open": "browser_open",
    "login-status": "get_login_status",
    "browser-inspect": "browser_inspect",
    "browser-screenshot": "browser_screenshot",
    "browser-session": "browser_session_status",
    "report": "get_mofid_report",
    "refresh": "refresh_mofid_report",
    "refresh-status": "get_mofid_refresh_status",
    "login": "request_mofid_login",
    "auth": "get_mofid_auth_status",
    "opportunities": "get_market_opportunities",
    "scan": "refresh_market_scan",
    "status": "get_market_scan_status",
    "progress": "get_market_scan_status",
}

REQUIRED = set(ALIASES.values())

SERVICES = [
    "mofid-market.timer",
    "mofid-market.service",
    "mofid-browser.service",
    "mofid-refresh.service",
    "mofid-auth-web.service",
    "portfolio-mcp.service",
    "portfolio-tunnel.service",
]

IRAN = datetime.timezone(
    datetime.timedelta(hours=3, minutes=30)
)

class MCPError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):

    def redirect_request(
        self, req, fp, code, msg,
        headers, newurl
    ):
        return None


HTTP = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    NoRedirect()
)


def iran_time(value=None):

    try:

        if value is None:
            dt = datetime.datetime.now(IRAN)
        else:
            dt = datetime.datetime.fromisoformat(
                str(value).replace("Z", "+00:00")
            )

        if dt.tzinfo is None:
            dt = dt.replace(
                tzinfo=datetime.timezone.utc
            )

        return dt.astimezone(IRAN).strftime(
            "%Y-%m-%d %H:%M:%S"
        )

    except Exception:

        return str(value or "-")


def pretty(data):

    return json.dumps(
        data,
        ensure_ascii=False,
        indent=2
    )


def emit(data, output=None):

    value = pretty(data)

    if output:

        path = pathlib.Path(output).expanduser()

        fd = os.open(
            path,
            os.O_WRONLY |
            os.O_CREAT |
            os.O_EXCL |
            os.O_NOFOLLOW,
            0o600
        )

        with os.fdopen(
            fd, "w", encoding="utf-8"
        ) as f:

            f.write(value + "\n")

        print("SAVED:", path)

    else:

        print(value)


class MCP:

    def __init__(self):

        self.session = None
        self.protocol = None
        self.sequence = 0
        self.server = {}
        self.tools = {}

        self.initialize()


    def rpc(self, method, params=None, notify=False):

        self.sequence += 1

        request_id = self.sequence

        payload = {
            "jsonrpc": "2.0",
            "method": method
        }

        if not notify:
            payload["id"] = request_id

        if params is not None:
            payload["params"] = params

        headers = {
            "Content-Type": "application/json",
            "Accept": (
                "application/json, "
                "text/event-stream"
            )
        }

        if self.session:
            headers["Mcp-Session-Id"] = self.session

        if self.protocol:
            headers["MCP-Protocol-Version"] = self.protocol

        request = urllib.request.Request(
            MCP_URL,
            data=json.dumps(payload).encode(),
            headers=headers,
            method="POST"
        )

        try:

            with HTTP.open(
                request, timeout=60
            ) as response:

                session = response.headers.get(
                    "Mcp-Session-Id"
                )

                if session:
                    self.session = session

                if notify and response.status == 202:
                    return {}

                content_type = response.headers.get(
                    "Content-Type", ""
                ).lower()

                message = None

                if "text/event-stream" in content_type:

                    chunks = []
                    total = 0

                    for line in response:

                        total += len(line)

                        if total > 64 * 1024 * 1024:
                            raise MCPError(
                                "SSE response too large"
                            )

                        line = line.decode(
                            "utf-8",
                            errors="replace"
                        ).rstrip("\r\n")

                        if line.startswith("data:"):

                            chunks.append(
                                line[5:].lstrip(" ")
                            )

                        elif not line and chunks:

                            raw = "\n".join(chunks)
                            chunks = []

                            try:
                                candidate = json.loads(raw)
                            except ValueError:
                                continue

                            if (
                                isinstance(candidate, dict)
                                and candidate.get("id")
                                == request_id
                            ):

                                message = candidate
                                break

                else:

                    raw = response.read(
                        64 * 1024 * 1024 + 1
                    )

                    if len(raw) > 64 * 1024 * 1024:

                        raise MCPError(
                            "Response too large"
                        )

                    if raw.strip():
                        message = json.loads(raw)

                if notify:

                    if (
                        isinstance(message, dict)
                        and "error" in message
                    ):
                        raise MCPError(
                            pretty(message["error"])
                        )

                    return {}

                if not isinstance(message, dict):

                    raise MCPError(
                        "Missing JSON-RPC response"
                    )

                if message.get("id") != request_id:

                    raise MCPError(
                        "JSON-RPC response ID mismatch"
                    )

                if "error" in message:

                    raise MCPError(
                        pretty(message["error"])
                    )

                if "result" not in message:

                    raise MCPError(
                        "Missing JSON-RPC result"
                    )

                return message["result"]

        except urllib.error.HTTPError as e:

            raise MCPError(
                f"HTTP {e.code}: {method}"
            ) from e

        except urllib.error.URLError as e:

            raise MCPError(
                f"Local MCP unavailable: {e.reason}"
            ) from e


    def initialize(self):

        result = self.rpc(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {
                    "name": "Portfolio CLI",
                    "version": VERSION
                }
            }
        )

        self.protocol = result.get(
            "protocolVersion"
        )

        self.server = result.get(
            "serverInfo", {}
        )

        self.rpc(
            "notifications/initialized",
            notify=True
        )

        self.discover()


    def discover(self):

        tools = {}
        cursor = None
        seen = set()

        while True:

            params = {}

            if cursor:
                params["cursor"] = cursor

            result = self.rpc(
                "tools/list",
                params
            )

            for tool in result.get("tools", []):

                tools[tool["name"]] = tool

            cursor = result.get("nextCursor")

            if not cursor:
                break

            if cursor in seen:

                raise MCPError(
                    "Invalid pagination cursor"
                )

            seen.add(cursor)

        self.tools = tools

        return tools


    def call(self, name, arguments=None):

        if name not in self.tools:

            raise MCPError(
                f"Unknown tool: {name}"
            )

        result = self.rpc(
            "tools/call",
            {
                "name": name,
                "arguments": (
                    arguments
                    if arguments is not None
                    else {}
                )
            }
        )

        if result.get("isError"):

            raise MCPError(
                pretty(result)
            )

        return result


def unwrap(result):

    structured = result.get(
        "structuredContent"
    )

    if structured is not None:
        return structured

    content = result.get("content", [])

    if len(content) == 1:

        item = content[0]

        if item.get("type") == "text":

            value = item.get("text", "")

            try:
                return json.loads(value)
            except ValueError:
                return value

    return result


def run_command(args, timeout=15):

    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=timeout
    )


def service_health():

    result = {}

    for name in SERVICES:

        try:

            p = run_command([
                "systemctl", "show", name,
                "-p", "LoadState",
                "-p", "ActiveState",
                "-p", "SubState",
                "-p", "Result"
            ])

            values = dict(
                line.split("=", 1)
                for line in p.stdout.splitlines()
                if "=" in line
            )

            result[name] = values

        except Exception as e:

            result[name] = {
                "error": type(e).__name__
            }

    return result


def tunnel_health():

    try:

        with HTTP.open(
            TUNNEL_HEALTH,
            timeout=3
        ) as response:

            health = json.load(response)

        cp = health.get(
            "components", {}
        ).get("control-plane", {})

        d = cp.get("details", {})

        return {
            "live": health.get("live"),
            "ready": health.get("ready"),
            "control_plane_status": cp.get("status"),
            "control_plane_state": cp.get("state"),
            "http_status": d.get("http_status"),
            "consecutive_failures": d.get(
                "consecutive_failures"
            ),
            "last_success": d.get("last_success")
        }

    except Exception as e:

        return {
            "status": "UNAVAILABLE",
            "error": type(e).__name__
        }


def safe_call(client, tool):

    try:

        result = unwrap(client.call(tool))

        if isinstance(result, dict):
            return result

        return {"result": result}

    except Exception as e:

        return {
            "status": "ERROR",
            "error": str(e)
        }


def health():

    result = {
        "version": VERSION,
        "time_iran": iran_time(),
        "services": service_health(),
        "tunnel": tunnel_health()
    }

    try:

        client = MCP()

        result["local_mcp"] = {
            "status": "PASS",
            "server": client.server,
            "tool_count": len(client.tools),
            "missing_tools": sorted(
                REQUIRED - set(client.tools)
            )
        }

        result["scanner"] = safe_call(
            client,
            "get_market_scan_status"
        )

        result["authentication"] = safe_call(
            client,
            "get_mofid_auth_status"
        )

        result["financial_refresh"] = safe_call(
            client,
            "get_mofid_refresh_status"
        )

    except Exception as e:

        result["local_mcp"] = {
            "status": "FAILED",
            "error": str(e)
        }

    return result


def number(value):

    try:
        return f"{int(value):,}"
    except Exception:
        return "-"


def bar(label, value, total):

    if value is None or total is None:
        print(f"{label:<24} DATA_UNAVAILABLE")
        return

    try:

        value = int(value)
        total = int(total)

        if total <= 0:
            raise ValueError()

        percent = value / total * 100

        filled = min(
            32,
            max(0, round(percent / 100 * 32))
        )

        graphic = "#" * filled
        graphic += "-" * (32 - filled)

        print(
            f"{label:<24} "
            f"[{graphic}] "
            f"{percent:6.2f}% "
            f"{value:,}/{total:,}"
        )

    except Exception:

        print(
            f"{label:<24} DATA_UNAVAILABLE"
        )


def dashboard(interval=10, once=False):

    client = None

    while True:

        if sys.stdout.isatty():

            print(
                "\033[2J\033[H",
                end=""
            )

        print("=" * 78)
        print(
            f"PORTFOLIO MONITOR V{VERSION}"
            " | STANDALONE CLI"
        )
        print("IRAN TIME:", iran_time())
        print("=" * 78)

        try:

            if client is None:
                client = MCP()

            scan = safe_call(
                client,
                "get_market_scan_status"
            )

            auth = safe_call(
                client,
                "get_mofid_auth_status"
            )

            refresh = safe_call(
                client,
                "get_mofid_refresh_status"
            )

            if any(
                data.get("status") == "ERROR"
                for data in [scan, auth, refresh]
            ):
                client = None

            tunnel = tunnel_health()

            print(
                "LOCAL MCP:",
                "CONNECTED"
            )

            print(
                "TUNNEL CONTROL PLANE:",
                tunnel.get(
                    "control_plane_status",
                    "UNKNOWN"
                ),
                "| HTTP:",
                tunnel.get("http_status")
            )

            print(
                "AUTHENTICATION:",
                auth.get("status", "UNKNOWN")
            )

            print(
                "FINANCIAL REFRESH:",
                refresh.get("status", "UNKNOWN")
            )

            print(
                "SCANNER:",
                scan.get("status", "UNKNOWN"),
                "| STAGE:",
                scan.get("stage", "-")
            )

            print(
                "LAST SCAN SUCCESS:",
                iran_time(
                    scan["last_success_at"]
                )
                if scan.get("last_success_at")
                else "-"
            )

            print("-" * 78)
            print("MARKET COVERAGE")
            print("-" * 78)

            p = scan.get("live_progress") or {}

            total = p.get("universe_symbols")

            bar(
                "History coverage",
                p.get("history_symbols"),
                total
            )

            bar(
                "Standard analysis",
                p.get("standard_analyzed_symbols"),
                total
            )

            bar(
                "Total processed",
                p.get("universe_processed"),
                total
            )

            print("-" * 78)

            for label, key in [
                ("Universe", "universe_symbols"),
                ("Daily candles", "stored_daily_candles"),
                ("Extended processed",
                 "extended_processed_symbols"),
                ("Without history",
                 "remaining_without_history"),
                ("Unprocessed",
                 "remaining_unprocessed")
            ]:

                print(
                    f"{label:<25}",
                    number(p.get(key))
                )

            print(
                "Database size (MB)       ",
                p.get("database_size_mb", "-")
            )

            print(
                "Elapsed seconds          ",
                scan.get("elapsed_seconds", "-")
            )

            print(
                "Report age (seconds)     ",
                scan.get("report_age_seconds", "-")
            )

            print("-" * 78)

            if scan.get("error"):

                print(
                    "SCANNER ERROR:",
                    scan["error"]
                )

            if auth.get("error"):

                print(
                    "AUTH ERROR:",
                    auth["error"]
                )

            if refresh.get("error"):

                print(
                    "REFRESH ERROR:",
                    refresh["error"]
                )

            if tunnel.get(
                "control_plane_status"
            ) == "degraded":

                print(
                    "NOTICE: External tunnel degraded."
                )

                print(
                    "Local portfolio operations "
                    "remain independent."
                )

        except Exception as e:

            client = None

            print("LOCAL MCP ERROR:", str(e))

        if once:
            return

        print(
            f"\nRefresh: {interval}s | Ctrl+C to exit",
            flush=True
        )

        time.sleep(interval)


def sha256(path):

    h = hashlib.sha256()

    with open(path, "rb") as f:

        for block in iter(
            lambda: f.read(65536),
            b""
        ):
            h.update(block)

    return h.hexdigest()


def git_export(repository, replace=False):

    repo = pathlib.Path(
        repository
    ).expanduser().resolve()

    p = run_command([
        "git", "-C", str(repo),
        "rev-parse", "--show-toplevel"
    ])

    if p.returncode != 0:

        raise MCPError(
            "Target is not an existing Git repository"
        )

    if pathlib.Path(
        p.stdout.strip()
    ).resolve() != repo:

        raise MCPError(
            "Provide the repository root directory"
        )

    source = pathlib.Path(
        __file__
    ).resolve().parent

    destination = repo / "standalone-cli"

    if destination.is_symlink():

        raise MCPError(
            "Unsafe Git export destination"
        )

    destination.mkdir(
        mode=0o755,
        exist_ok=True
    )

    files = [
        "portfolio.py",
        "README.md",
        "VERSION"
    ]

    planned = {}

    for name in files:

        src = source / name
        dst = destination / name

        if not src.is_file():

            raise MCPError(
                f"Missing source: {name}"
            )

        if dst.is_symlink():

            raise MCPError(
                f"Unsafe destination: {name}"
            )

        content = src.read_bytes()

        if (
            dst.exists()
            and dst.read_bytes() != content
            and not replace
        ):

            raise MCPError(
                f"{name} differs; review before "
                "using --replace"
            )

        planned[dst] = content

    manifest = "".join(
        f"{sha256(source / name)}  {name}\n"
        for name in files
    ).encode()

    manifest_path = destination / "SHA256SUMS"

    if manifest_path.is_symlink():

        raise MCPError(
            "Unsafe manifest destination"
        )

    if (
        manifest_path.exists()
        and manifest_path.read_bytes() != manifest
        and not replace
    ):

        raise MCPError(
            "Existing manifest differs"
        )

    planned[manifest_path] = manifest

    for path, content in planned.items():

        temp = path.with_name(
            f".{path.name}.{os.getpid()}.tmp"
        )

        try:

            with open(temp, "xb") as f:

                f.write(content)

            os.chmod(temp, 0o644)
            os.replace(temp, path)

        finally:

            if temp.exists():
                temp.unlink()

        print("EXPORTED:", path)

    p = run_command([
        "git", "-C", str(repo),
        "status", "--short",
        "--", "standalone-cli"
    ])

    print(p.stdout.strip())
    print("GIT_STAGE: NONE")
    print("GIT_COMMIT: NONE")
    print("GIT_PUSH: NONE")
    print("SECRETS_EXPORTED: NONE_BY_ALLOWLIST")
    print("DATABASE_EXPORTED: NONE")
    print("GIT_EXPORT: SUCCESS")


def main():

    parser = argparse.ArgumentParser(
        description="Standalone Portfolio CLI V8"
    )

    parser.add_argument(
        "command",
        nargs="?",
        default="dashboard",
        choices=sorted(
            set(ALIASES) | {
                "dashboard",
                "health",
                "tools",
                "schema",
                "call",
                "version",
                "git-export",
                "verify"
            }
        )
    )

    parser.add_argument(
        "target",
        nargs="?"
    )

    arguments = parser.add_mutually_exclusive_group()

    arguments.add_argument(
        "--args",
        help="Tool arguments as JSON object"
    )

    arguments.add_argument(
        "--args-file",
        help="Read JSON arguments from a file"
    )

    parser.add_argument(
        "--output",
        help="Save JSON to a new private file"
    )

    parser.add_argument(
        "--raw",
        action="store_true"
    )

    parser.add_argument(
        "--once",
        action="store_true"
    )

    parser.add_argument(
        "--interval",
        type=int,
        default=10
    )

    parser.add_argument(
        "--replace",
        action="store_true"
    )

    parser.add_argument(
        "--image",
        help="Save first MCP image to a new private file"
    )

    args = parser.parse_args()

    command = args.command

    if command == "version":

        print(
            f"Portfolio CLI {VERSION}"
        )

        return

    if command == "dashboard":

        if args.interval < 5:

            parser.error(
                "Minimum dashboard interval is 5 seconds"
            )

        dashboard(
            args.interval,
            args.once
        )

        return

    if command == "health":

        emit(
            health(),
            args.output
        )

        return

    if command == "git-export":

        if not args.target:

            parser.error(
                "Git repository path is required"
            )

        git_export(
            args.target,
            args.replace
        )

        return

    client = MCP()

    if command == "verify":

        missing = REQUIRED - set(
            client.tools
        )

        print("MCP_INITIALIZE: PASS")
        print(
            "MCP_SERVER:",
            client.server.get("name")
        )

        print(
            "DISCOVERED_TOOLS:",
            len(client.tools)
        )

        for name in sorted(REQUIRED):

            print(
                "PASS:" if name not in missing
                else "MISSING:",
                name
            )

        if missing:

            raise MCPError(
                "Required MCP tools missing"
            )

        # Only read-only validation calls.

        for name in [
            "test_connection",
            "get_market_scan_status",
            "get_mofid_auth_status",
            "get_mofid_refresh_status"
        ]:

            client.call(name)

            print("TOOL_CALL_PASS:", name)

        print("V8_VERIFICATION: PASS")
        return

    if command == "tools":

        emit(
            {
                "count": len(client.tools),
                "tools": list(
                    client.tools.values()
                )
            },
            args.output
        )

        return

    if command == "schema":

        name = ALIASES.get(
            args.target,
            args.target
        )

        if name not in client.tools:

            raise MCPError(
                "Unknown tool name"
            )

        emit(
            client.tools[name],
            args.output
        )

        return

    if command == "call":

        if not args.target:

            parser.error(
                "MCP tool name is required"
            )

        name = ALIASES.get(
            args.target,
            args.target
        )

    else:

        name = ALIASES[command]

    params = {}

    if args.args:

        params = json.loads(
            args.args
        )

    elif args.args_file:

        with open(
            args.args_file,
            encoding="utf-8"
        ) as f:

            params = json.load(f)

    if not isinstance(params, dict):

        raise MCPError(
            "Tool arguments must be a JSON object"
        )

    # No automatic retry for operational tools.

    result = client.call(
        name,
        params
    )

    if args.image:

        images = [
            item
            for item in result.get("content", [])
            if item.get("type") == "image"
        ]

        if not images:

            raise MCPError(
                "Tool did not return image content"
            )

        image_data = base64.b64decode(
            images[0]["data"],
            validate=True
        )

        fd = os.open(
            args.image,
            os.O_WRONLY |
            os.O_CREAT |
            os.O_EXCL |
            os.O_NOFOLLOW,
            0o600
        )

        with os.fdopen(fd, "wb") as f:

            f.write(image_data)

        print("IMAGE_SAVED:", args.image)

        print(
            "MIME_TYPE:",
            images[0].get("mimeType")
        )

        if not args.output:
            return

    emit(
        result if args.raw else unwrap(result),
        args.output
    )


if __name__ == "__main__":

    try:

        main()

    except KeyboardInterrupt:

        print("\nCLI stopped by user")
        sys.exit(0)

    except Exception as e:

        print(
            "ERROR:",
            str(e),
            file=sys.stderr
        )

        sys.exit(1)
