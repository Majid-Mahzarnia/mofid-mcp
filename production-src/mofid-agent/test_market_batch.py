import os
import re
import json
import time
import fcntl
import math

from pathlib import Path
from datetime import datetime, timezone
from collections import Counter, defaultdict
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

os.umask(0o077)

HOME = Path.home()
MARKET = HOME / "market"

PROFILE = HOME / "snap/chromium/common/mofid-auth"

BASE = "https://tg.mofidonline.com"
API = "https://mofidonline.com/apigateway/api/v1"

RUN_ID = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S"
)

OUTPUT = MARKET / "batch-test" / RUN_ID

manifest = json.loads(
    (MARKET / "latest-discovery.json").read_text()
)

raw = MARKET / "raw" / manifest["run_id"]

source = next(
    item for item in reversed(manifest["sources"])
    if item["source"] == "market_map"
)

market_response = json.loads(
    (raw / source["file"]).read_text()
)

if market_response.get("isSuccess") is not True:
    raise RuntimeError("MARKET MAP NOT VALID")

market_rows = market_response["data"]

def output(label, data):

    print(
        label,
        json.dumps(
            data,
            ensure_ascii=False,
            default=str
        ),
        flush=True
    )

def save(name, data):

    destination = OUTPUT / name

    temporary = destination.with_suffix(".tmp")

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
    temporary.replace(destination)

    return destination

def normalize_number(value):

    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    ):
        return value

    return None

print("========== MARKET UNIVERSE ==========")

print("TOTAL MARKET ROWS:", len(market_rows))

unique = {}

for row in market_rows:

    isin = row.get("symbolIsin", "")

    if re.fullmatch(r"[A-Z0-9]{12}", isin):
        unique[isin] = row

print("UNIQUE INSTRUMENTS:", len(unique))

groups = defaultdict(list)

for row in unique.values():

    groups[row.get("marketUnit")].append(row)

print("========== MARKET CLASSIFICATION ==========")

for unit, rows in sorted(
    groups.items(),
    key=lambda item: str(item[0])
):

    active_value = sum(
        1 for row in rows
        if (row.get("value") or 0) > 0
    )

    output("MARKET UNIT:", {
        "code": unit,
        "count": len(rows),
        "positive_trade_value": active_value,
        "examples": [
            {
                "symbol": row["symbolName"],
                "company": row["companyName"],
                "isin": row["symbolIsin"],
                "sector": row["sector"]
            }
            for row in rows[:4]
        ]
    })

eligible = [
    row for row in unique.values()
    if (row.get("value") or 0) > 0
    and (row.get("price") or 0) > 0
]

eligible.sort(
    key=lambda row: row["value"],
    reverse=True
)

print("POSITIVE PRICE AND VALUE:", len(eligible))

sample = [
    row["symbolIsin"]
    for row in eligible[:20]
]

print("BATCH TEST SIZE:", len(sample))

if len(sample) < 5:
    raise RuntimeError("INSUFFICIENT MARKET DATA")

observed_headers = {}

allowed_paths = {
    "/apigateway/api/v1/Rlc/SymbolSummery",
    "/apigateway/api/v1/Rlc/FinancialStats",
    "/apigateway/api/v1/charts/history",
    "/apigateway/api/v1/Rlc/MarketMap"
}

def capture_request(request):

    location = urlsplit(request.url)

    if (
        location.scheme != "https"
        or location.hostname != "mofidonline.com"
        or location.port not in (None, 443)
        or location.path not in allowed_paths
    ):
        return

    headers = request.all_headers()

    observed_headers[location.path] = {
        key: value
        for key, value in headers.items()
        if key.lower() in (
            "authorization",
            "accept",
            "origin",
            "referer",
            "content-type",
            "x-requested-with"
        )
    }

def check_origin(page):

    url = urlsplit(page.url)

    if (
        url.scheme != "https"
        or url.hostname != "tg.mofidonline.com"
        or url.port not in (None, 443)
    ):
        raise RuntimeError("AUTH_REQUIRED")

def request_data(
    context,
    method,
    endpoint,
    params=None,
    payload=None
):

    allowed = {
        ("POST", "Rlc/SymbolSummery"),
        ("GET", "Rlc/FinancialStats"),
        ("GET", "charts/history"),
        ("GET", "Rlc/MarketMap")
    }

    if (method, endpoint) not in allowed:
        raise RuntimeError("ENDPOINT NOT ALLOWED")

    path = "/apigateway/api/v1/" + endpoint

    if path not in observed_headers:
        raise RuntimeError(
            "REQUEST TEMPLATE NOT OBSERVED"
        )

    headers = observed_headers[path].copy()

    kwargs = {
        "method": method,
        "headers": headers,
        "timeout": 30000,
        "max_redirects": 0,
        "fail_on_status_code": False
    }

    if params is not None:
        kwargs["params"] = params

    if payload is not None:
        kwargs["data"] = payload

    time.sleep(2)

    response = context.request.fetch(
        API + "/" + endpoint,
        **kwargs
    )

    try:

        print(
            "REQUEST:",
            method,
            endpoint,
            "HTTP:",
            response.status,
            flush=True
        )

        if response.status in (
            401, 403, 429
        ):
            raise RuntimeError(
                "STOP_HTTP_" + str(response.status)
            )

        if response.status != 200:
            raise RuntimeError(
                "HTTP_" + str(response.status)
            )

        data = response.json()

        if (
            isinstance(data, dict)
            and data.get("isSuccess") is False
        ):
            raise RuntimeError("API_REJECTED_REQUEST")

        return data

    finally:
        response.dispose()

def validate_chart(data):

    if data.get("s") != "ok":
        return {
            "valid": False,
            "status": data.get("s")
        }

    fields = ("t", "o", "h", "l", "c", "v")

    if any(
        not isinstance(data.get(field), list)
        for field in fields
    ):
        raise RuntimeError("INVALID CHART STRUCTURE")

    counts = {
        field: len(data[field])
        for field in fields
    }

    if len(set(counts.values())) != 1:
        raise RuntimeError("CHART LENGTH MISMATCH")

    timestamps = data["t"]

    if not timestamps:
        raise RuntimeError("EMPTY CHART")

    if any(
        b <= a for a, b in zip(
            timestamps,
            timestamps[1:]
        )
    ):
        raise RuntimeError("INVALID TIMESTAMP ORDER")

    invalid = 0

    for o, h, l, c, v in zip(
        data["o"],
        data["h"],
        data["l"],
        data["c"],
        data["v"]
    ):

        if any(
            normalize_number(x) is None
            for x in (o, h, l, c, v)
        ):
            invalid += 1
            continue

        if (
            min(o, h, l, c) <= 0
            or h < max(o, c, l)
            or l > min(o, c, h)
            or v < 0
        ):
            invalid += 1

    dates = [
        datetime.fromtimestamp(
            stamp, timezone.utc
        ).date().isoformat()
        for stamp in timestamps
    ]

    return {
        "valid": invalid == 0,
        "candles": len(timestamps),
        "unique_dates": len(set(dates)),
        "first_date": dates[0],
        "last_date": dates[-1],
        "invalid_candles": invalid,
        "daily_frequency_observed": (
            len(set(dates)) == len(timestamps)
        ),
        "ema200_minimum_coverage": (
            len(timestamps) >= 200
        )
    }

lock_path = HOME / "refresh/worker.lock"

with lock_path.open("a") as lock:

    try:

        fcntl.flock(
            lock,
            fcntl.LOCK_EX | fcntl.LOCK_NB
        )

    except BlockingIOError:

        print("STATUS: BUSY")
        raise SystemExit(2)

    OUTPUT.mkdir(
        mode=0o700,
        parents=True
    )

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

            context.on(
                "request",
                capture_request
            )

            targets = [
                "/",
                "/market",
                "/trading-chart/IRT3AVNF0001"
            ]

            for target in targets:

                print("OPEN:", target)

                page.goto(
                    BASE + target,
                    wait_until="domcontentloaded",
                    timeout=60000
                )

                page.wait_for_timeout(8000)

                check_origin(page)

            print("========== REQUEST TEMPLATES ==========")

            for path in observed_headers:
                print("OBSERVED:", path)

            print("========== FRESH MARKET MAP ==========")

            fresh = request_data(
                context,
                "GET",
                "Rlc/MarketMap",
                params={
                    "Sector": "-1",
                    "Type": "Asset"
                }
            )

            if fresh.get("isSuccess") is not True:
                raise RuntimeError(
                    "MARKET MAP FAILED"
                )

            save("market-map.json", fresh)

            print(
                "FRESH MARKET ROWS:",
                len(fresh["data"])
            )

            print("========== GROUP SYMBOL REQUEST ==========")

            batch = request_data(
                context,
                "POST",
                "Rlc/SymbolSummery",
                payload={
                    "symbolIsins": sample
                }
            )

            if batch.get("isSuccess") is not True:
                raise RuntimeError(
                    "BATCH REQUEST FAILED"
                )

            data = batch["data"]

            save("batch-summary.json", batch)

            missing = set(sample) - set(data)

            unexpected = set(data) - set(sample)

            print("REQUESTED SYMBOLS:", len(sample))
            print("RETURNED SYMBOLS:", len(data))
            print("MISSING SYMBOLS:", len(missing))
            print("UNEXPECTED SYMBOLS:", len(unexpected))

            output(
                "STATE DISTRIBUTION:",
                dict(Counter(
                    str(row.get("stateCode"))
                    for row in data.values()
                ))
            )

            for isin, row in data.items():

                output("BATCH ROW:", {
                    "isin": isin,
                    "symbol": row.get("symbolName"),
                    "price": row.get("closingPrice"),
                    "trade_value": row.get("totalTradePrice"),
                    "trade_count": row.get("totalNumberOfTrades"),
                    "state": row.get("stateCode"),
                    "last_trade": row.get("lastTradedDate")
                })

            print("========== DAILY HISTORY TEST ==========")

            end = int(time.time())

            start = end - 730 * 86400

            test_symbols = [
                "IRT3AVNF0001",
                "IRO1NORI0001",
                "IRO1MSMI0001",
                "IRTKMOFD0001",
                "IRTKGANJ0001"
            ]

            history_results = {}

            for isin in test_symbols:

                chart = request_data(
                    context,
                    "GET",
                    "charts/history",
                    params={
                        "symbol": isin,
                        "resolution": "D",
                        "from": str(start),
                        "to": str(end),
                        "adjusted": "true",
                        "countback": "520"
                    }
                )

                validation = validate_chart(chart)

                save(
                    isin + "-daily.json",
                    chart
                )

                history_results[isin] = validation

                output(
                    "DAILY HISTORY:",
                    {
                        "isin": isin,
                        **validation
                    }
                )

            print("========== FUNDAMENTAL TEST ==========")

            fundamentals = {}

            for isin in test_symbols:

                stats = request_data(
                    context,
                    "GET",
                    "Rlc/FinancialStats",
                    params={
                        "symbolIsin": isin
                    }
                )

                if stats.get("isSuccess") is not True:
                    raise RuntimeError(
                        "FINANCIAL STATS FAILED"
                    )

                item = stats["data"]

                if item.get("symbolIsin") != isin:
                    raise RuntimeError(
                        "FINANCIAL SYMBOL MISMATCH"
                    )

                save(
                    isin + "-financial.json",
                    stats
                )

                fundamentals[isin] = item

                output("FINANCIAL STATS:", {
                    "isin": isin,
                    "eps": item.get("eps"),
                    "pe": item.get("pe"),
                    "gpe": item.get("gpe"),
                    "averageVolume30":
                        item.get("averageVolume30"),
                    "e30": item.get("e30"),
                    "e90": item.get("e90"),
                    "e180": item.get("e180"),
                    "e360": item.get("e360")
                })

            result = {
                "provider": "MOFID",
                "generated_at": datetime.now(
                    timezone.utc
                ).isoformat(),
                "market_rows": len(fresh["data"]),
                "batch_requested": len(sample),
                "batch_returned": len(data),
                "batch_missing": len(missing),
                "batch_unexpected": len(unexpected),
                "history": history_results,
                "financial_records": len(fundamentals),
                "status": "TEST_COMPLETED"
            }

            save("test-result.json", result)

            print("========== FINAL RESULT ==========")

            output("RESULT:", result)

            print("OUTPUT DIRECTORY:", OUTPUT)

        finally:
            context.close()
