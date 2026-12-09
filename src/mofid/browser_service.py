import os
import json
import base64
import socketserver
import tempfile

from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeout

os.umask(0o077)

SOCKET_PATH = "/run/mofid-browser/browser.sock"
TARGET = "https://tg.mofidonline.com/"

def timestamp():
    return datetime.now(timezone.utc).isoformat()

def public_url(url):
    p = urlsplit(url)
    return f"{p.scheme}://{p.hostname}{p.path}"

def browser_probe(mode):

    base = Path.home() / "snap/chromium/common"
    base.mkdir(parents=True, exist_ok=True)

    errors = []

    with tempfile.TemporaryDirectory(
        prefix="mofid-probe-", dir=base
    ) as profile:

        with sync_playwright() as p:

            context = p.chromium.launch_persistent_context(
                user_data_dir=profile,
                executable_path="/snap/bin/chromium",
                headless=True,
                chromium_sandbox=True,
                ignore_https_errors=False,
                accept_downloads=False,
                viewport={"width": 1366, "height": 900},
                timeout=30000
            )

            try:
                page = (
                    context.pages[0]
                    if context.pages
                    else context.new_page()
                )

                page.on(
                    "pageerror",
                    lambda error: errors.append(
                        str(error)[:200]
                    ) if len(errors) < 10 else None
                )

                response = page.goto(
                    TARGET,
                    wait_until="domcontentloaded",
                    timeout=30000
                )

                try:
                    page.locator(
                        "input:visible, button:visible"
                    ).first.wait_for(
                        state="visible",
                        timeout=10000
                    )

                    ui_ready = True

                except PlaywrightTimeout:
                    ui_ready = False

                result = {
                    "status": (
                        "OK"
                        if response and response.ok
                        else "ERROR"
                    ),
                    "mode": "PUBLIC_TEST",
                    "browser": "Chromium",
                    "target": TARGET,
                    "final_url": public_url(page.url),
                    "http_status": (
                        response.status if response else None
                    ),
                    "title": page.title()[:200],
                    "ui_ready": ui_ready,
                    "ready_state": page.evaluate(
                        "document.readyState"
                    ),
                    "time": timestamp()
                }

                if mode == "inspect":

                    result["page"] = page.evaluate("""
                    () => {
                        const visible = el =>
                            !!(
                                el.offsetWidth ||
                                el.offsetHeight ||
                                el.getClientRects().length
                            );

                        const clean = s =>
                            (s || "").trim().slice(0, 200);

                        const inputs = [
                            ...document.querySelectorAll(
                                'input, select, textarea'
                            )
                        ].filter(visible).slice(0, 40);

                        const buttons = [
                            ...document.querySelectorAll(
                                'button, [role="button"], input[type="submit"]'
                            )
                        ].filter(visible).slice(0, 40);

                        return {
                            language:
                                document.documentElement.lang,

                            body_text: (
                                document.body?.innerText || ""
                            ).slice(0, 6000),

                            form_count:
                                document.forms.length,

                            fields: inputs.map(e => ({
                                tag: e.tagName,
                                type: e.type || "",
                                id: clean(e.id),
                                name: clean(e.name),
                                placeholder:
                                    clean(e.placeholder),
                                label: clean(
                                    [...(e.labels || [])]
                                    .map(l => l.innerText)
                                    .join(" ")
                                ),
                                required: !!e.required,
                                disabled: !!e.disabled
                            })),

                            buttons: buttons.map(e => ({
                                text: clean(
                                    e.innerText ||
                                    e.getAttribute("aria-label") ||
                                    e.getAttribute("title") ||
                                    e.getAttribute("value")
                                ),
                                disabled: !!e.disabled
                            })),

                            iframe_count:
                                document.querySelectorAll(
                                    "iframe"
                                ).length
                        };
                    }
                    """)

                    result["frames"] = [
                        public_url(frame.url)
                        for frame in page.frames
                    ][:20]

                    result["javascript_error_count"] = len(errors)

                elif mode == "screenshot":

                    data = page.screenshot(
                        type="jpeg",
                        quality=75,
                        full_page=False,
                        animations="disabled",
                        timeout=15000
                    )

                    if len(data) > 1500000:
                        raise RuntimeError(
                            "Screenshot size exceeded"
                        )

                    result["image"] = (
                        base64.b64encode(data).decode("ascii")
                    )

                return result

            finally:
                context.close()


def get_mofid_report():

    from datetime import timedelta

    report_file = Path.home() / "reports/mofid-report.json"

    if not report_file.is_file():
        return {
            "status": "ERROR",
            "message": "Financial report not available"
        }

    with report_file.open(encoding="utf-8") as stream:
        report = json.load(stream)

    if (
        report.get("provider") != "MOFID"
        or report.get("currency") != "IRR"
    ):
        raise RuntimeError("Invalid report source")

    generated = datetime.fromisoformat(
        report["generated_at"]
    )

    age = datetime.now(timezone.utc) - generated

    summary_keys = (
        "currency",
        "portfolio_rows",
        "market_value",
        "net_sale_value",
        "realized_profit",
        "unrealized_profit",
        "total_profit",
        "transaction_records",
        "order_records",
        "completed_order_records",
        "positive_alerts",
        "negative_alerts"
    )

    item_keys = (
        "symbol",
        "quantity",
        "reported_cost_price",
        "average_price",
        "market_price",
        "market_value",
        "net_sale_value",
        "break_even_price",
        "realized_profit",
        "last_dividend",
        "unrealized_profit",
        "unrealized_profit_percent",
        "total_profit",
        "return_percent",
        "portfolio_weight_percent",
        "alert"
    )

    return {
        "status": "OK",
        "provider": "MOFID",
        "mode": "REAL_CACHED_REPORT",
        "currency": "IRR",
        "generated_at": report["generated_at"],
        "sources": report["sources"],
        "age_minutes": round(
            age.total_seconds() / 60, 2
        ),
        "freshness": (
            "STALE"
            if age > timedelta(hours=24)
            else "RECENT"
        ),
        "summary": {
            key: report["summary"].get(key)
            for key in summary_keys
        },
        "portfolio": [
            {
                key: item.get(key)
                for key in item_keys
            }
            for item in report["portfolio"]
        ],
        "validation": report["validation"]
    }


def mofid_refresh_status():

    from pathlib import Path
    import json

    directory = Path.home() / "refresh"
    state = directory / "state.json"
    request = directory / "request.json"

    result = {}

    if state.is_file():

        with state.open(encoding="utf-8") as stream:
            result = json.load(stream)

    if request.is_file():

        result["request_pending"] = True

        if result.get("status") != "RUNNING":
            result["status"] = "QUEUED"

    else:

        result["request_pending"] = False

    result.setdefault("status", "IDLE")

    return result


def request_mofid_refresh():

    import uuid
    import json
    from pathlib import Path
    from datetime import datetime, timezone

    state = mofid_refresh_status()

    if state.get("status") in ("RUNNING", "QUEUED"):
        return state

    directory = Path.home() / "refresh"

    request = directory / "request.json"

    request_id = str(uuid.uuid4())

    temporary = directory / (
        request_id + ".tmp"
    )

    temporary.write_text(
        json.dumps({
            "request_id": request_id,
            "requested_at": datetime.now(
                timezone.utc
            ).isoformat()
        }),
        encoding="utf-8"
    )

    temporary.chmod(0o600)

    try:

        import os

        os.link(temporary, request)

    except FileExistsError:

        return mofid_refresh_status()

    finally:

        temporary.unlink(missing_ok=True)

    return {
        "status": "QUEUED",
        "request_id": request_id,
        "message": "Financial report refresh requested"
    }

class Handler(socketserver.StreamRequestHandler):

    def handle(self):

        self.request.settimeout(5)

        try:
            command = (
                self.rfile.readline(128)
                .decode()
                .strip()
            )

            if command == "status":

                result = {
                    "status": "OK",
                    "service": "mofid-browser",
                    "mode": "PUBLIC_TEST",
                    "time": timestamp()
                }

            elif command == "refresh_mofid":

                result = request_mofid_refresh()

            elif command == "refresh_status":

                result = mofid_refresh_status()

            elif command == "mofid_report":

                result = get_mofid_report()

            elif command in (
                "open", "inspect", "screenshot"
            ):

                result = browser_probe(command)

            elif command == "start_auth":

                from auth_manager import start_authentication

                result = start_authentication(
                    request_mofid_refresh
                )

            elif command == "auth_status":

                from auth_manager import auth_result

                result = auth_result()

            elif command == "market_opportunities":

                from market_manager import get_market_opportunities

                result = get_market_opportunities()

            elif command == "market_refresh":

                from market_manager import request_market_scan

                result = request_market_scan()

            elif command == "market_status":

                from market_manager import get_market_scan_status

                result = get_market_scan_status()

            elif command == "login_status":

                from auth_manager import (
                    get_auth_status,
                    verify_live_session
                )

                live = verify_live_session()
                auth = get_auth_status()
                refresh = mofid_refresh_status()

                result = {
                    "status": live.get("status", "UNKNOWN"),
                    "authenticated": live.get("authenticated"),
                    "credential_ready": auth.get("credential_ready", False),
                    "profile_exists": auth.get("profile_exists", False),
                    "authentication_required": (
                        live.get("status") == "AUTH_REQUIRED"
                    ),
                    "session_verified_live": (
                        live.get("status") in (
                            "AUTHENTICATED",
                            "AUTH_REQUIRED"
                        )
                    ),
                    "last_success_at": refresh.get("last_success_at"),
                    "refresh_status": refresh.get("status"),
                    "error": live.get("error"),
                    "mode": "REAL_ACCOUNT_STATUS",
                    "time": timestamp()
                }

            elif command == "session_status":

                result = {
                    "status": "NOT_CONFIGURED",
                    "authenticated": False,
                    "persistent_session": False,
                    "profile_mode": "TEMPORARY",
                    "mode": "PUBLIC_TEST"
                }

            else:

                result = {
                    "status": "ERROR",
                    "message": "Unsupported command"
                }

        except Exception as exc:

            print(type(exc).__name__, flush=True)

            result = {
                "status": "ERROR",
                "error_type": type(exc).__name__
            }

        try:
            self.wfile.write(
                json.dumps(
                    result,
                    ensure_ascii=False
                ).encode() + b"\n"
            )

        except (BrokenPipeError, ConnectionResetError):
            pass

from auth_manager import start_auth_ipc

auth_ipc_server = start_auth_ipc()

if os.path.exists(SOCKET_PATH):
    os.unlink(SOCKET_PATH)

with socketserver.UnixStreamServer(
    SOCKET_PATH, Handler
) as server:

    os.chmod(SOCKET_PATH, 0o660)

    print("BROWSER IPC READY", flush=True)

    server.serve_forever()
