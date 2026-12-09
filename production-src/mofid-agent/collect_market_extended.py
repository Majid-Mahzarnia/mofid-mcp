import os
import re
import json
import fcntl
import uuid
import hashlib

from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlsplit, parse_qsl
from collections import Counter
from playwright.sync_api import sync_playwright

os.umask(0o077)

HOME = Path.home()
BASE = "https://tg.mofidonline.com"
PROFILE = HOME / "snap/chromium/common/mofid-auth"
MARKET = HOME / "market"
RAW = MARKET / "raw"

RUN_ID = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S"
)

RUN_DIR = RAW / RUN_ID

ALLOWED = {
    "/apigateway/api/v1/Rlc/MarketMap":
        "market_map",
    "/apigateway/api/v1/charts/history":
        "chart_history",
    "/apigateway/api/v1/charts/symbols":
        "chart_symbols",
    "/apigateway/api/v1/charts/marks":
        "chart_marks",
    "/apigateway/api/v1/Symbols/SymbolNames":
        "symbol_names",
    "/apigateway/api/v1/Rlc/MarketIndex":
        "market_index",
    "/apigateway/api/v1/Rlc/sectors":
        "sectors",
    "/apigateway/api/v1/Rlc/SymbolSummery":
        "symbol_summary",
    "/apigateway/api/v1/Rlc/FinancialStats":
        "financial_stats",
    "/apigateway/api/v1/Rlc/PriceHistory":
        "price_history",
    "/apigateway/api/v1/Symbols/SymbolCommissions":
        "symbol_commissions",
    "/apigateway/api/v1/Symbols/SymbolManner":
        "symbol_manner"
}

captured = []
observed = {}
seen = set()
errors = Counter()

def now():
    return datetime.now(timezone.utc).isoformat()

def log(event, **fields):

    print(json.dumps({
        "timestamp": now(),
        "service": "mofid-market",
        "event": event,
        **fields
    }, ensure_ascii=False), flush=True)

def write_json(path, data):

    temporary = path.with_name(
        path.name + "." + uuid.uuid4().hex + ".tmp"
    )

    temporary.write_text(
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2,
            allow_nan=False
        ),
        encoding="utf-8"
    )

    temporary.chmod(0o600)
    temporary.replace(path)

def schema(value, depth=0):

    if depth >= 5:
        return {"type": type(value).__name__}

    if isinstance(value, dict):

        return {
            "type": "object",
            "field_count": len(value),
            "fields": {
                str(key): schema(item, depth + 1)
                for key, item in list(value.items())[:80]
            }
        }

    if isinstance(value, list):

        return {
            "type": "array",
            "count": len(value),
            "sample_schema": (
                schema(value[0], depth + 1)
                if value else None
            )
        }

    return {"type": type(value).__name__}

def array_counts(value, path="$", depth=0):

    result = []

    if depth >= 5:
        return result

    if isinstance(value, list):

        result.append({
            "path": path,
            "count": len(value)
        })

    elif isinstance(value, dict):

        for key, item in list(value.items())[:80]:

            result.extend(
                array_counts(
                    item,
                    path + "." + str(key),
                    depth + 1
                )
            )

    return result

def source_name(path):

    if path in ALLOWED:
        return ALLOWED[path]

    if re.fullmatch(
        r"/apigateway/api/v1/Rlc/FullInfo/[A-Z0-9]{12}",
        path
    ):
        return "symbol_full_info"

    return None


def request_metadata(request, location, name):

    allowed_keys = {
        "symbolisin",
        "symbol",
        "beforedays",
        "outtype",
        "resolution",
        "adjusted",
        "countback",
        "from",
        "to",
        "sector",
        "type"
    }

    query = {
        key: value
        for key, value in parse_qsl(
            location.query,
            keep_blank_values=True
        )
        if key.lower() in allowed_keys
        and len(value) <= 64
    }

    result = {"query": query}

    if name == "symbol_summary":

        try:

            payload = request.post_data_json

            def describe(value):

                if isinstance(value, dict):

                    return {
                        "type": "object",
                        "fields": {
                            str(k): describe(v)
                            for k, v in value.items()
                        }
                    }

                if isinstance(value, list):

                    return {
                        "type": "array",
                        "count": len(value),
                        "sample": (
                            describe(value[0])
                            if value else None
                        )
                    }

                if isinstance(value, str):

                    if re.fullmatch(
                        r"[A-Z0-9]{12}", value
                    ):
                        return {
                            "type": "string",
                            "format": "ISIN",
                            "example": value
                        }

                return {
                    "type": type(value).__name__
                }

            result["post_structure"] = describe(
                payload
            )

        except Exception as exc:

            result["post_structure_error"] = (
                type(exc).__name__
            )

    return result


def on_response(response):

    try:

        request = response.request
        location = urlsplit(response.url)

        if request.resource_type not in (
            "xhr", "fetch"
        ):
            return

        if (
            location.scheme != "https"
            or location.hostname != "mofidonline.com"
            or location.port not in (None, 443)
        ):
            return

        path = location.path

        content_type = response.headers.get(
            "content-type", ""
        )

        query_keys = sorted(set(
            key for key, value in parse_qsl(
                location.query,
                keep_blank_values=True
            )
        ))

        key = (request.method, path)

        observed[key] = {
            "method": request.method,
            "path": path,
            "status": response.status,
            "content_type": content_type.split(";")[0],
            "query_parameter_names": query_keys
        }

        name = source_name(path)

        if name is None:
            return

        if response.status != 200:
            return

        if "json" not in content_type.lower():
            return

        body = response.body()

        if len(body) > 25 * 1024 * 1024:

            log(
                "SOURCE_SKIPPED",
                source=name,
                reason="BODY_TOO_LARGE"
            )

            return

        digest = hashlib.sha256(body).hexdigest()

        if (name, digest, location.query) in seen:
            return

        data = json.loads(body)

        seen.add((name, digest, location.query))

        index = len(captured) + 1

        destination = RUN_DIR / (
            f"{index:03d}-{name}.json"
        )

        write_json(destination, data)

        record = {
            "source": name,
            "path": path,
            "method": request.method,
            "query_parameter_names": query_keys,
            "file": destination.name,
            "bytes": destination.stat().st_size,
            "captured_at": now(),
            "request_metadata": request_metadata(
                request, location, name
            ),
            "arrays": array_counts(data),
            "schema": schema(data)
        }

        captured.append(record)

        log(
            "SOURCE_CAPTURED",
            source=name,
            file=destination.name,
            size=destination.stat().st_size,
            arrays=record["arrays"]
        )

    except Exception as exc:

        errors[type(exc).__name__] += 1

        log(
            "CAPTURE_ERROR",
            error_type=type(exc).__name__
        )

def inspect_structure(page):

    return page.evaluate("""
    () => {
        const visible = e =>
            !!e.getClientRects().length;

        const keywords = [
            "بازار", "صندوق", "صنایع",
            "نماد", "ارزش", "حجم",
            "حقیقی", "حقوقی", "فیلتر",
            "تکنیکال", "بنیادی", "اکسل",
            "دیده بان", "دیده‌بان",
            "بازه", "شاخص"
        ];

        const controls = [
            ...document.querySelectorAll(
                'a, button, [role="tab"], [role="menuitem"]'
            )
        ]
        .filter(visible)
        .map(e => ({
            tag: e.tagName,
            text: (
                e.getAttribute("aria-label") ||
                e.getAttribute("title") ||
                e.innerText || ""
            ).trim().slice(0, 100),
            disabled: e.disabled === true
        }))
        .filter(e =>
            keywords.some(k => e.text.includes(k))
        );

        return {
            controls,
            table_count:
                document.querySelectorAll("table").length,
            canvas_count:
                document.querySelectorAll("canvas").length,
            grid_count:
                document.querySelectorAll('[role="grid"]').length,
            column_headers: [
                ...document.querySelectorAll(
                    'th, [role="columnheader"]'
                )
            ]
            .filter(visible)
            .map(e => e.innerText.trim())
            .filter(Boolean)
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

        log(
            "MARKET_DISCOVERY_END",
            status="BUSY"
        )

        raise SystemExit(2)

    RUN_DIR.mkdir(
        mode=0o700,
        parents=True,
        exist_ok=False
    )

    page_results = []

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

            targets = [
                ("HOME", "/"),
                ("MARKET_MAP", "/market"),
                (
                    "TECHNICAL_CHART",
                    "/trading-chart/IRT3AVNF0001"
                )
            ]

            for name, path in targets:

                log(
                    "PAGE_START",
                    page=name,
                    path=path
                )

                response = page.goto(
                    BASE + path,
                    wait_until="domcontentloaded",
                    timeout=60000
                )

                page.wait_for_timeout(10000)

                location = urlsplit(page.url)

                if (
                    location.scheme != "https"
                    or location.hostname != "tg.mofidonline.com"
                    or location.port not in (None, 443)
                ):

                    log(
                        "PAGE_ERROR",
                        page=name,
                        status="AUTH_REQUIRED"
                    )

                    raise RuntimeError(
                        "AUTHENTICATION REQUIRED"
                    )

                structure = inspect_structure(page)

                result = {
                    "page": name,
                    "path": location.path,
                    "http": (
                        response.status
                        if response else None
                    ),
                    "structure": structure
                }

                page_results.append(result)

                log(
                    "PAGE_END",
                    page=name,
                    http=result["http"],
                    controls=len(
                        structure["controls"]
                    )
                )

        finally:

            context.close()

    manifest = {
        "provider": "MOFID",
        "mode": "READ_ONLY_MARKET_COLLECTION",
        "generated_at": now(),
        "run_id": RUN_ID,
        "pages": page_results,
        "sources": captured,
        "observed_endpoints": list(
            observed.values()
        ),
        "capture_errors": dict(errors)
    }

    write_json(
        RUN_DIR / "manifest.json",
        manifest
    )

    write_json(
        MARKET / "latest-discovery.json",
        manifest
    )

    print("\n========== MARKET SOURCE SCHEMAS ==========")

    for item in captured:

        print("\nSOURCE:", item["source"])

        print("PATH:", item["path"])

        print("QUERY KEYS:", json.dumps(
            item["query_parameter_names"],
            ensure_ascii=False
        ))

        print("ARRAY COUNTS:", json.dumps(
            item["arrays"],
            ensure_ascii=False
        ))

        print("SCHEMA:", json.dumps(
            item["schema"],
            ensure_ascii=False
        ))

    print("\n========== MARKET PAGE STRUCTURE ==========")

    for result in page_results:

        print(json.dumps(
            result,
            ensure_ascii=False,
            indent=2
        ))

    print("\n========== OBSERVED ENDPOINTS ==========")

    for item in observed.values():

        print(json.dumps(
            item,
            ensure_ascii=False
        ))

    print("\n========== FINAL RESULT ==========")

    counts = Counter(
        item["source"]
        for item in captured
    )

    for name, count in counts.items():
        print(name.upper() + ":", count)

    print("CAPTURED FILES:", len(captured))
    print("CAPTURE ERRORS:", dict(errors))
    print("DATA DIRECTORY:", RUN_DIR)

    if not captured:
        raise RuntimeError(
            "NO MARKET DATA CAPTURED"
        )

    print("STATUS: SUCCESS")
