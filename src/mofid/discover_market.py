import os
import re
import json
import fcntl

from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

os.umask(0o077)

HOME = Path.home()
BASE = "https://tg.mofidonline.com"
PROFILE = HOME / "snap/chromium/common/mofid-auth"
MARKET = HOME / "market"

KEYWORDS = (
    "بازار",
    "دیده",
    "نماد",
    "فیلتر",
    "صنایع",
    "صندوق",
    "بنیادی",
    "تکنیکال",
    "نقشه",
    "تابلو",
    "جریان",
    "حقیقی",
    "حقوقی",
    "بیشترین",
    "اطلاعات",
    "اکسل"
)

def output(label, data):

    print(
        label,
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2
        ),
        flush=True
    )

def safe_path(url):

    parsed = urlsplit(url)

    path = parsed.path

    path = re.sub(
        r"/[0-9]{5,}",
        "/[id]",
        path
    )

    path = re.sub(
        r"/[0-9a-fA-F-]{32,}",
        "/[id]",
        path
    )

    return {
        "host": parsed.hostname,
        "path": path
    }

def allowed_host(host):

    return bool(host) and (
        host == "mofidonline.com"
        or host.endswith(".mofidonline.com")
        or host == "emofid.com"
        or host.endswith(".emofid.com")
    )

def normalize(value):

    return str(value or "").strip().translate(
        str.maketrans("يك", "یک")
    )

network = {}

def on_response(response):

    try:

        request = response.request

        if request.resource_type not in (
            "xhr", "fetch"
        ):
            return

        location = safe_path(response.url)

        if not allowed_host(location["host"]):
            return

        key = (
            request.method,
            location["host"],
            location["path"]
        )

        network[key] = {
            "method": request.method,
            "host": location["host"],
            "path": location["path"],
            "status": response.status,
            "content_type": response.headers.get(
                "content-type", ""
            ).split(";")[0]
        }

    except Exception:
        pass

def inspect_page(page):

    return page.evaluate("""
    () => {
        const keywords = [
            "بازار", "دیده", "نماد", "فیلتر",
            "صنایع", "صندوق", "بنیادی",
            "تکنیکال", "نقشه", "تابلو",
            "جریان", "حقیقی", "حقوقی",
            "بیشترین", "اکسل"
        ];

        const visible = e =>
            !!e.getClientRects().length;

        const matches = text =>
            keywords.some(k => text.includes(k));

        const safeText = e => (
            e.getAttribute("aria-label") ||
            e.getAttribute("title") ||
            e.innerText ||
            ""
        ).trim().slice(0, 100);

        const controls = [
            ...document.querySelectorAll(
                'nav a, a, button, [role="tab"], [role="menuitem"]'
            )
        ]
        .filter(visible)
        .map(e => ({
            tag: e.tagName,
            role: e.getAttribute("role"),
            text: safeText(e),
            href: e.tagName === "A"
                ? new URL(e.href, location.href).pathname
                : null,
            disabled: e.disabled === true
        }))
        .filter(e => matches(e.text));

        const headers = [
            ...document.querySelectorAll(
                'th, [role="columnheader"]'
            )
        ]
        .filter(visible)
        .map(e => safeText(e))
        .filter(Boolean);

        const grids = [
            ...document.querySelectorAll(
                'table, [role="grid"], [role="table"]'
            )
        ]
        .filter(visible)
        .map(e => ({
            tag: e.tagName,
            role: e.getAttribute("role"),
            rows: e.querySelectorAll(
                'tr, [role="row"]'
            ).length
        }));

        const inputs = [
            ...document.querySelectorAll("input")
        ]
        .filter(visible)
        .map(e => ({
            id: e.id,
            type: e.type,
            placeholder: e.placeholder,
            label: [...(e.labels || [])]
                .map(l => l.innerText)
                .join(" ")
        }));

        return {
            controls,
            headers: [...new Set(headers)],
            grids,
            inputs,
            canvas_count:
                document.querySelectorAll("canvas").length,
            svg_count:
                document.querySelectorAll("svg").length
        };
    }
    """)

lock_path = HOME / "refresh/worker.lock"

with lock_path.open("a") as lock:

    try:

        fcntl.flock(
            lock,
            fcntl.LOCK_EX | fcntl.LOCK_NB
        )

    except BlockingIOError:

        print("STATUS: BUSY")
        print("Refresh worker is active")
        raise SystemExit(2)

    with sync_playwright() as p:

        context = p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE),
            executable_path="/snap/bin/chromium",
            headless=True,
            chromium_sandbox=True,
            ignore_https_errors=False,
            accept_downloads=False,
            viewport={
                "width": 1920,
                "height": 1080
            },
            timeout=60000
        )

        try:

            page = (
                context.pages[0]
                if context.pages
                else context.new_page()
            )

            page.on("response", on_response)

            print("========== OPEN MOFID MARKET ==========")

            response = page.goto(
                BASE + "/",
                wait_until="domcontentloaded",
                timeout=60000
            )

            page.wait_for_timeout(8000)

            location = urlsplit(page.url)

            if (
                location.scheme != "https"
                or location.hostname != "tg.mofidonline.com"
                or location.port not in (None, 443)
            ):

                print("STATUS: AUTH_REQUIRED")
                raise SystemExit(3)

            print(
                "HTTP:",
                response.status if response else None
            )

            print("PAGE TITLE:", page.title())

            structure = inspect_page(page)

            output(
                "MARKET NAVIGATION:",
                structure["controls"]
            )

            output(
                "MARKET TABLE HEADERS:",
                structure["headers"]
            )

            output(
                "MARKET GRIDS:",
                structure["grids"]
            )

            output(
                "SEARCH AND FILTER INPUTS:",
                structure["inputs"]
            )

            print(
                "CANVAS COUNT:",
                structure["canvas_count"]
            )

            print(
                "SVG COUNT:",
                structure["svg_count"]
            )

            output(
                "OBSERVED DATA ENDPOINTS:",
                list(network.values())
            )

            result = {
                "provider": "MOFID",
                "mode": "READ_ONLY_DISCOVERY",
                "generated_at": datetime.now(
                    timezone.utc
                ).isoformat(),
                "location": safe_path(page.url),
                "structure": structure,
                "network": list(network.values())
            }

            destination = MARKET / "discovery.json"

            temporary = destination.with_suffix(".tmp")

            temporary.write_text(
                json.dumps(
                    result,
                    ensure_ascii=False,
                    indent=2
                ),
                encoding="utf-8"
            )

            temporary.chmod(0o600)
            temporary.replace(destination)

            print("DISCOVERY FILE:", destination)
            print("STATUS: SUCCESS")

        finally:

            context.close()
