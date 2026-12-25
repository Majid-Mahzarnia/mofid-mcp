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

    if (
        method == "GET"
        and re.fullmatch(
            r"Rlc/FullInfo/[A-Z0-9]{12}",
            endpoint
        )
    ):
        allowed.add((method, endpoint))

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


# MARKET_API_TRANSIENT_RETRY_V6

import inspect as market_retry_inspect
import sys as market_retry_sys

_market_request_data_original = request_data

_market_request_signature = (
    market_retry_inspect.signature(
        _market_request_data_original
    )
)

_MARKET_TRANSIENT_ERRORS = frozenset({
    "HTTP_500",
    "HTTP_502",
    "HTTP_503",
    "HTTP_504"
})

_MARKET_RETRY_BUDGET = 6
_market_retry_used = 0


def request_data(*args, **kwargs):

    global _market_retry_used

    bound = _market_request_signature.bind(
        *args,
        **kwargs
    )

    bound.apply_defaults()

    method = str(
        bound.arguments.get("method", "")
    ).upper()

    if method != "GET":

        return _market_request_data_original(
            *args,
            **kwargs
        )

    for attempt in range(3):

        try:

            return _market_request_data_original(
                *args,
                **kwargs
            )

        except RuntimeError as exc:

            reason = str(exc)

            if reason not in _MARKET_TRANSIENT_ERRORS:
                raise

            if (
                attempt >= 2
                or _market_retry_used
                >= _MARKET_RETRY_BUDGET
            ):

                print(
                    "MARKET_API_RETRY_EXHAUSTED",
                    reason,
                    file=market_retry_sys.stderr,
                    flush=True
                )

                raise

            _market_retry_used += 1

            delay = 5 * (2 ** attempt)

            print(
                "MARKET_API_TRANSIENT_RETRY",
                reason,
                "ATTEMPT",
                attempt + 1,
                "DELAY",
                delay,
                "USED_BUDGET",
                _market_retry_used,
                file=market_retry_sys.stderr,
                flush=True
            )

            time.sleep(delay)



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


import statistics
from zoneinfo import ZoneInfo

SCAN_ROOT = MARKET / "scans"
SCAN_ROOT.mkdir(mode=0o700, exist_ok=True)

OUTPUT = SCAN_ROOT / RUN_ID

FINAL_REPORT = MARKET / "market-scan.json"

TEHRAN = ZoneInfo("Asia/Tehran")

# Initial bounded deep-analysis universe.
GROUPS = {
    1: 30,
    3: 8,
    4: 8,
    5: 4,
    8: 8,
    31: 3,
    32: 3,
    43: 5
}

GROUP_NAMES = {
    1: "EQUITY",
    3: "EQUITY_FUND",
    4: "FIXED_INCOME_FUND",
    5: "MIXED_FUND",
    8: "COMMODITY_FUND",
    31: "FUND_OF_FUNDS",
    32: "REAL_ESTATE_FUND",
    43: "SECTOR_FUND"
}

EXCLUDED_UNITS = {
    10, 23, 24, 26, 27,
    18, 19, 20, 21, 52, 54
}

TOP_COUNT = 10

HORIZONS = {
    "short": {
        "days": 5,
        "min_history": 60,
        "ema": 20,
        "weights": [40, 10, 20, 30]
    },
    "swing": {
        "days": 20,
        "min_history": 90,
        "ema": 50,
        "weights": [45, 15, 15, 25]
    },
    "medium": {
        "days": 60,
        "min_history": 220,
        "ema": 200,
        "weights": [35, 30, 10, 25]
    },
    "long": {
        "days": 120,
        "min_history": 250,
        "ema": 200,
        "weights": [25, 45, 10, 20]
    }
}

def log(event, **fields):

    print(json.dumps({
        "timestamp": datetime.now(
            timezone.utc
        ).isoformat(),
        "service": "mofid-market-scanner",
        "event": event,
        **fields
    }, ensure_ascii=False), flush=True)

def clip(value, low=0, high=100):

    return max(low, min(high, value))

def ema(values, period):

    if len(values) < period:
        return None

    result = statistics.mean(values[:period])

    alpha = 2 / (period + 1)

    for value in values[period:]:

        result = (
            value * alpha
            + result * (1 - alpha)
        )

    return result

def ema_series(values, period):

    result = []

    for index in range(len(values)):

        result.append(
            ema(values[:index + 1], period)
        )

    return result

def rsi(values, period=14):

    if len(values) < period + 1:
        return None

    changes = [
        b - a
        for a, b in zip(values, values[1:])
    ]

    gains = [max(x, 0) for x in changes]
    losses = [max(-x, 0) for x in changes]

    avg_gain = statistics.mean(gains[:period])
    avg_loss = statistics.mean(losses[:period])

    for gain, loss in zip(
        gains[period:], losses[period:]
    ):

        avg_gain = (
            avg_gain * (period - 1) + gain
        ) / period

        avg_loss = (
            avg_loss * (period - 1) + loss
        ) / period

    if avg_loss == 0:
        return 50 if avg_gain == 0 else 100

    rs = avg_gain / avg_loss

    return 100 - 100 / (1 + rs)

def atr(high, low, close, period=14):

    if len(close) < period + 1:
        return None

    ranges = []

    for index in range(1, len(close)):

        ranges.append(max(
            high[index] - low[index],
            abs(high[index] - close[index - 1]),
            abs(low[index] - close[index - 1])
        ))

    result = statistics.mean(ranges[:period])

    for value in ranges[period:]:

        result = (
            result * (period - 1) + value
        ) / period

    return result

def max_drawdown(values):

    peak = values[0]
    worst = 0

    for value in values:

        peak = max(peak, value)

        drawdown = (peak - value) / peak

        worst = max(worst, drawdown)

    return worst * 100

def momentum(values, days):

    if len(values) <= days:
        return None

    return (
        values[-1] / values[-days - 1] - 1
    ) * 100

def annual_volatility(values):

    returns = [
        math.log(b / a)
        for a, b in zip(values, values[1:])
    ]

    if len(returns) < 20:
        return None

    return (
        statistics.stdev(returns)
        * math.sqrt(240)
        * 100
    )

def calculate_indicators(chart):

    close = chart["c"]
    high = chart["h"]
    low = chart["l"]
    volume = chart["v"]

    e12 = ema_series(close, 12)
    e26 = ema_series(close, 26)

    macd_values = [
        a - b
        for a, b in zip(e12, e26)
        if a is not None and b is not None
    ]

    macd = (
        macd_values[-1]
        if macd_values else None
    )

    signal = ema(macd_values, 9)

    average_volume = (
        statistics.mean(volume[-21:-1])
        if len(volume) >= 21
        else None
    )

    return {
        "history_count": len(close),
        "adjusted_close": close[-1],
        "ema20": ema(close, 20),
        "ema50": ema(close, 50),
        "ema200": ema(close, 200),
        "rsi14": rsi(close),
        "macd": macd,
        "macd_signal": signal,
        "macd_histogram": (
            macd - signal
            if macd is not None
            and signal is not None
            else None
        ),
        "atr14": atr(high, low, close),
        "return_5": momentum(close, 5),
        "return_20": momentum(close, 20),
        "return_60": momentum(close, 60),
        "return_120": momentum(close, 120),
        "annual_volatility_60": annual_volatility(
            close[-61:]
        ),
        "max_drawdown_60": max_drawdown(
            close[-61:]
        ),
        "max_drawdown_250": max_drawdown(
            close[-251:]
        ),
        "relative_volume": (
            volume[-1] / average_volume
            if average_volume
            else None
        )
    }


def select_candidates(rows, context=None):

    # EXTENDED_MARKET_COLLECTION_V1

    from market_batch_selector import select_batch

    from market_extended_assets import collect_extended

    selected = select_batch(rows, RUN_ID)

    if context is not None:

        try:

            collect_extended(
                request_data,
                context,
                rows,
                RUN_ID
            )

        except Exception as exc:

            if "STOP_HTTP_" in str(exc) or str(exc) == "AUTH_REQUIRED":
                raise

            print(
                "EXTENDED_COLLECTION_ERROR:",
                type(exc).__name__,
                flush=True
            )

    return selected



def score_item(item, horizon):

    config = HORIZONS[horizon]

    technical = item["technical"]
    financial = item["financial"]

    if technical["history_count"] < config["min_history"]:
        return None

    trend_ema = technical[
        "ema" + str(config["ema"])
    ]

    recent_return = technical[
        "return_" + str(config["days"])
    ]

    price = technical["adjusted_close"]

    if trend_ema is None or recent_return is None:
        return None

    rsi_value = technical["rsi14"]
    histogram = technical["macd_histogram"]
    volatility = technical["annual_volatility_60"]

    if any(v is None for v in (
        rsi_value, histogram, volatility
    )):
        return None

    trend_pct = (
        price / trend_ema - 1
    ) * 100

    trend_score = clip(50 + trend_pct * 2)

    momentum_score = clip(
        50 + recent_return * 1.5
    )

    rsi_score = clip(
        100 - abs(rsi_value - 57) * 2.5
    )

    macd_score = clip(
        50 + histogram / price * 5000
    )

    technical_score = (
        trend_score * 0.35
        + momentum_score * 0.30
        + rsi_score * 0.20
        + macd_score * 0.15
    )

    fundamental_score = None

    if item["group"] == "EQUITY":

        eps = financial.get("eps")
        pe = financial.get("pe")

        if eps is None or pe is None:
            return None

        if eps <= 0 or pe <= 0:
            return None

        # Preliminary earnings-yield proxy only.
        earnings_yield = 100 / pe

        fundamental_score = clip(
            earnings_yield * 5
        )

    relative_volume = technical["relative_volume"]

    liquidity_score = item["liquidity_percentile"]

    if relative_volume is not None:

        liquidity_score = (
            liquidity_score * 0.8
            + clip(relative_volume * 40) * 0.2
        )

    drawdown = technical[
        "max_drawdown_250"
        if horizon == "long"
        else "max_drawdown_60"
    ]

    risk_score = clip(
        100 - volatility * 0.7 - drawdown
    )

    # Prevent highly extended short-term entries.
    if horizon in ("short", "swing"):

        if rsi_value >= 85:
            return None

    scores = [
        technical_score,
        fundamental_score,
        liquidity_score,
        risk_score
    ]

    weights = config["weights"]

    # Do not fabricate fundamental scores for funds.
    active = [
        (value, weight)
        for value, weight in zip(scores, weights)
        if value is not None
    ]

    score = sum(
        value * weight
        for value, weight in active
    ) / sum(weight for _, weight in active)

    return {
        "score": round(score, 2),
        "technical_score": round(
            technical_score, 2
        ),
        "fundamental_score": (
            round(fundamental_score, 2)
            if fundamental_score is not None
            else None
        ),
        "liquidity_score": round(
            liquidity_score, 2
        ),
        "risk_score": round(risk_score, 2),
        "trend_percent": round(trend_pct, 2),
        "momentum_percent": round(
            recent_return, 2
        ),
        "status": "RESEARCH_CANDIDATE"
    }

from market_incremental import (
    incremental_chart,
    cached_financial
)

from market_nav import (
    collect_nav,
    quote_metrics,
    enrich_rankings
)

_capture_request_original = capture_request

def capture_request(request):

    location = urlsplit(request.url)

    if (
        request.method == "GET"
        and location.scheme == "https"
        and location.hostname == "mofidonline.com"
        and location.port in (None, 443)
        and re.fullmatch(
            r"/apigateway/api/v1/Rlc/FullInfo/[A-Z0-9]{12}",
            location.path
        )
    ):

        allowed_paths.add(location.path)

    return _capture_request_original(request)


# Use the actual broad market response already received by the authenticated page.
from urllib.parse import parse_qsl
import sys

_market_capture = {"data": None, "observed_at": None, "blocked": None}

def capture_market_response(response):
    try:
        url = urlsplit(response.url)
        if (url.scheme != "https" or url.hostname != "mofidonline.com"
            or url.port not in (None, 443)
            or url.path != "/apigateway/api/v1/Rlc/MarketMap"
            or response.request.method != "GET"):
            return
        pairs = parse_qsl(url.query, keep_blank_values=True)
        query = dict(pairs)
        if len(pairs) != 2 or set(query) != {"Sector", "Type"} or query["Sector"] != "-1" or query["Type"] != "Asset":
            return
        if response.status in (401, 403, 429):
            _market_capture["blocked"] = "STOP_HTTP_" + str(response.status)
            return
        if response.status != 200:
            return
        data = response.json()
        if isinstance(data, dict) and data.get("isSuccess") is True and isinstance(data.get("data"), list):
            _market_capture["data"] = data
            _market_capture["observed_at"] = datetime.now(timezone.utc).isoformat()
    except Exception:
        # Never log raw response or authentication material.
        return

def acquire_market_map(context):
    if _market_capture["blocked"]:
        raise RuntimeError(_market_capture["blocked"])
    data = _market_capture["data"]
    if data and data["data"]:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(_market_capture["observed_at"])).total_seconds()
        if 0 <= age <= 60:
            print("ATLAS_MAP_SOURCE: BROWSER_RESPONSE", file=sys.stderr, flush=True)
            return data, _market_capture["observed_at"]
    data = request_data(context, "GET", "Rlc/MarketMap", params={"Sector": "-1", "Type": "Asset"})
    observed = datetime.now(timezone.utc).isoformat()
    if _market_capture["blocked"]:
        raise RuntimeError(_market_capture["blocked"])
    if not isinstance(data, dict) or data.get("isSuccess") is not True or not isinstance(data.get("data"), list):
        raise RuntimeError("MARKET_MAP_FAILED")
    if not data["data"]:
        raise RuntimeError("MARKET_SOURCE_EMPTY")
    print("ATLAS_MAP_SOURCE: DIRECT_RESPONSE", file=sys.stderr, flush=True)
    return data, observed

lock_path = HOME / "refresh/worker.lock"

with lock_path.open("a") as lock:

    # SHARED_BROWSER_LOCK_WAIT_V1

    try:

        fcntl.flock(
            lock,
            fcntl.LOCK_EX | fcntl.LOCK_NB
        )

    except BlockingIOError:

        log("BROWSER_LOCK_WAIT")

        fcntl.flock(
            lock,
            fcntl.LOCK_EX
        )

        log("BROWSER_LOCK_ACQUIRED")

    # FINAL_V132: recheck authentication guard
    from auth_guard import guard_status as current_auth_guard
    guard = current_auth_guard()
    if guard.get("blocked"):
        reason = guard.get("reason")
        if reason in ("HTTP_403", "HTTP_429"):
            raise RuntimeError("STOP_HTTP_" + reason[-3:])
        raise RuntimeError("AUTH_REQUIRED")

    OUTPUT.mkdir(mode=0o700)

    started = time.monotonic()

    log("SCAN_START", run_id=RUN_ID)

    analyzed = []
    skipped = []

    # MARKET_COVERAGE_OPTIMIZATION_V3

    import sqlite3 as coverage_sqlite
    import sys as coverage_sys

    HISTORY_ONLY_LIMIT = 12
    history_only_attempts = 0
    # INDEPENDENT_FINANCIAL_COLLECTION_V95A

    independent_financial_limit = 4
    independent_financial_attempts = 0
    # FINANCIAL_FRESHNESS_V96
    independent_financial_ids = set()
    independent_financial_existing = set()
    independent_financial_enabled = False

    import sqlite3 as v95_sqlite
    from pathlib import Path as V95Path

    try:
        v95_db_path = (
            V95Path.home()
            / "database"
            / "market.db"
        )

        v95_conn = v95_sqlite.connect(
            v95_db_path.as_uri() + "?mode=ro",
            uri=True,
            timeout=5
        )

        try:
            v95_conn.execute("PRAGMA query_only=ON")

            v96_epoch = time.time()

            v96_rows = v95_conn.execute(
                "SELECT isin, fetched_epoch "
                "FROM financial_cache"
            ).fetchall()

            independent_financial_existing = {
                r[0] for r in v96_rows
            }

            independent_financial_ids = {
                r[0] for r in v96_rows
                if isinstance(r[1], (int, float))
                and 0 <= v96_epoch - r[1] < 86400
            }

            independent_financial_enabled = True

        finally:
            v95_conn.close()

    except (v95_sqlite.Error, OSError, ValueError):
        print(
            "INDEPENDENT_FINANCIAL_DISABLED:",
            "CACHE_READ_FAILED",
            file=coverage_sys.stderr,
            flush=True
        )


    coverage_db = HOME / "database/market.db"

    coverage_conn = coverage_sqlite.connect(
        coverage_db.as_uri() + "?mode=ro",
        uri=True,
        timeout=5
    )

    try:

        history_ready = {
            row[0]
            for row in coverage_conn.execute(
                '''
                SELECT isin
                FROM daily_candles
                WHERE adjusted = 1
                GROUP BY isin
                HAVING COUNT(*) >= 60
                '''
            )
        }

    finally:

        coverage_conn.close()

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

            context.on("response", capture_market_response)

            for target in [
                "/",
                "/market",
                "/trading-chart/IRT3AVNF0001"
            ]:

                page.goto(
                    BASE + target,
                    wait_until="domcontentloaded",
                    timeout=60000
                )

                page.wait_for_timeout(8000)

                check_origin(page)

            fresh, market_observed_at = acquire_market_map(context)
            unique = {}
            invalid_rows = 0

            for row in fresh["data"]:
                if not isinstance(row, dict) or not isinstance(row.get("symbolIsin"), str):
                    invalid_rows += 1
                    continue

                isin = row.get("symbolIsin", "")

                if re.fullmatch(
                    r"[A-Z0-9]{12}", isin
                ):

                    unique[isin] = row

            rows = list(unique.values())
            import sys
            print("ATLAS_MAP_INPUT:", "raw", len(fresh["data"]), "unique", len(rows),
                  "invalid_type", invalid_rows, file=sys.stderr, flush=True)

            if not rows:
                raise RuntimeError("MARKET_MAP_FAILED")
            save("market-map.json", fresh)
            save("market-map-observation.json", {"observed_at": market_observed_at, "rows": len(rows), "source": "MOFID"})

            candidates = select_candidates(rows, context=context)

            log(
                "UNIVERSE_READY",
                market_rows=len(rows),
                deep_candidates=len(candidates)
            )

            summaries = {}

            ids = [
                row["symbolIsin"]
                for row in candidates
            ]

            for index in range(0, len(ids), 20):

                batch_ids = ids[index:index + 20]

                response = request_data(
                    context,
                    "POST",
                    "Rlc/SymbolSummery",
                    payload={
                        "symbolIsins": batch_ids
                    }
                )

                if response.get("isSuccess") is not True:
                    raise RuntimeError("BATCH_FAILED")

                returned = response["data"]

                for isin in batch_ids:

                    if isin in returned:
                        summaries[isin] = returned[isin]

                log(
                    "BATCH_END",
                    requested=len(batch_ids),
                    returned=sum(
                        isin in returned
                        for isin in batch_ids
                    )
                )

            save("summaries.json", summaries)

            end = int(time.time())
            start = end - 730 * 86400

            for index, row in enumerate(
                candidates,
                start=1
            ):

                isin = row["symbolIsin"]
                symbol = row["symbolName"]
                group = GROUP_NAMES[row["marketUnit"]]

                log(
                    "SYMBOL_START",
                    symbol=symbol,
                    index=index,
                    total=len(candidates)
                )

                summary = summaries.get(isin)

                if not summary:

                    skipped.append({
                        "isin": isin,
                        "reason": "SUMMARY_MISSING"
                    })

                    continue

                quote_reason = None

                if summary.get('stateCode') != 'A':

                    quote_reason = "STATE_NOT_A"

                elif (summary.get('bestBuyPrice') or 0) <= 0 or (summary.get('bestSellPrice') or 0) <= 0:

                    quote_reason = "NO_TWO_SIDED_QUOTE"

                if quote_reason:

                    print(
                        "STANDARD_QUOTE_GATE:",
                        isin,
                        quote_reason,
                        "HISTORY_READY",
                        isin in history_ready,
                        file=coverage_sys.stderr,
                        flush=True
                    )

                    if (
                        independent_financial_enabled
                        and isin in history_ready
                        and isin not in independent_financial_ids
                        and independent_financial_attempts
                            < independent_financial_limit
                    ):
                        independent_financial_attempts += 1

                        v96_operation = (
                            "STALE_REFRESH"
                            if isin in independent_financial_existing
                            else "NEW_COLLECTION"
                        )

                        print(
                            "V96_FINANCIAL_OPERATION:",
                            isin,
                            v96_operation,
                            file=coverage_sys.stderr,
                            flush=True
                        )

                        print(
                            "INDEPENDENT_FINANCIAL_ATTEMPT:",
                            isin,
                            independent_financial_attempts,
                            file=coverage_sys.stderr,
                            flush=True
                        )

                        try:
                            independent_stats = cached_financial(
                                request_data,
                                context,
                                isin,
                                RUN_ID
                            )

                            if (
                                independent_stats.get("isSuccess")
                                    is not True
                                or independent_stats["data"].get(
                                    "symbolIsin"
                                ) != isin
                            ):
                                raise ValueError(
                                    "INVALID_FINANCIAL_DATA"
                                )

                            independent_financial_ids.add(isin)

                            print(
                                "INDEPENDENT_FINANCIAL_SUCCESS:",
                                isin,
                                file=coverage_sys.stderr,
                                flush=True
                            )

                        except RuntimeError as exc:

                            if str(exc).startswith("STOP_HTTP_"):
                                raise

                            if str(exc) == "AUTH_REQUIRED":
                                raise

                            print(
                                "INDEPENDENT_FINANCIAL_SKIP:",
                                isin,
                                "RUNTIME_ERROR",
                                file=coverage_sys.stderr,
                                flush=True
                            )

                        except (
                            ValueError,
                            KeyError,
                            TypeError,
                            ZeroDivisionError
                        ) as exc:

                            print(
                                "INDEPENDENT_FINANCIAL_SKIP:",
                                isin,
                                type(exc).__name__,
                                file=coverage_sys.stderr,
                                flush=True
                            )

                    # Original trading gate remains unchanged.

                    if (
                        isin in history_ready
                        or history_only_attempts
                        >= HISTORY_ONLY_LIMIT
                    ):

                        skipped.append({
                            "isin": isin,
                            "reason": quote_reason
                        })

                        continue

                    history_only_attempts += 1

                try:

                    chart = incremental_chart(
                        request_data,
                        context,
                        isin,
                        start,
                        end,
                        str(summary.get("lastTradedDate", ""))[:10],
                        RUN_ID
                    )

                    validation = validate_chart(chart)

                    if (
                        not validation.get("valid")
                        or not validation.get(
                            "daily_frequency_observed"
                        )
                    ):

                        raise ValueError(
                            "INVALID_DAILY_HISTORY"
                        )

                    if len(chart["c"]) < 60:

                        raise ValueError(
                            "INSUFFICIENT_HISTORY"
                        )

                    if quote_reason:

                        history_ready.add(isin)

                        print(
                            "HISTORY_ONLY_SAVED:",
                            isin,
                            quote_reason,
                            "CANDLES",
                            len(chart["c"]),
                            file=coverage_sys.stderr,
                            flush=True
                        )

                        skipped.append({
                            "isin": isin,
                            "reason": quote_reason
                        })

                        continue

                    trade_date = str(
                        summary.get("lastTradedDate", "")
                    )[:10]

                    chart_date = datetime.fromtimestamp(
                        chart["t"][-1], TEHRAN
                    ).date().isoformat()

                    today = datetime.now(
                        TEHRAN
                    ).date()

                    trade_day = datetime.strptime(
                        trade_date,
                        "%Y-%m-%d"
                    ).date()

                    if not 0 <= (
                        today - trade_day
                    ).days <= 4:

                        raise ValueError(
                            "STALE_TRADE_DATE"
                        )

                    if chart_date != trade_date:

                        raise ValueError(
                            "PRICE_DATE_MISMATCH"
                        )

                    stats = cached_financial(
                        request_data,
                        context,
                        isin,
                        RUN_ID
                    )

                    if stats.get("isSuccess") is not True:
                        raise ValueError(
                            "FINANCIAL_DATA_MISSING"
                        )

                    financial = stats["data"]

                    if financial.get("symbolIsin") != isin:

                        raise ValueError(
                            "SYMBOL_MISMATCH"
                        )

                    technical = calculate_indicators(chart)

                    group_values = [
                        x["value"]
                        for x in rows
                        if x.get("marketUnit")
                        == row["marketUnit"]
                        and (x.get("value") or 0) > 0
                    ]

                    percentile = (
                        sum(
                            v <= row["value"]
                            for v in group_values
                        ) / len(group_values) * 100
                    )

                    item = {
                        "isin": isin,
                        "symbol": symbol,
                        "company": row["companyName"],
                        "group": group,
                        "market_unit": row["marketUnit"],
                        "sector": row["sector"],
                        "closing_price": summary.get(
                            "closingPrice"
                        ),
                        "last_price": summary.get(
                            "lastTradedPrice"
                        ),
                        "trade_value": summary.get(
                            "totalTradePrice"
                        ),
                        "last_trade_date": trade_date,
                        "liquidity_percentile": round(
                            percentile, 2
                        ),
                        "technical": technical,
                        "financial": {
                            field: financial.get(field)
                            for field in (
                                "eps", "pe", "gpe",
                                "dpsValue",
                                "averageVolume30",
                                "averageVolume90"
                            )
                        },
                        "scores": {}
                    }

                    for horizon in HORIZONS:

                        score = score_item(
                            item,
                            horizon
                        )

                        if score is not None:

                            item["scores"][horizon] = (
                                score
                            )

                    save(
                        isin + "-daily.json",
                        chart
                    )

                    save(
                        isin + "-financial.json",
                        stats
                    )

                    item["quote_metrics"] = quote_metrics(
                        summary,
                        technical
                    )

                    item["nav"] = collect_nav(
                        request_data,
                        context,
                        observed_headers,
                        isin,
                        group,
                        summary,
                        RUN_ID
                    )

                    analyzed.append(item)

                    log(
                        "SYMBOL_END",
                        symbol=symbol,
                        status="PASS",
                        history=len(chart["c"]),
                        scores=len(item["scores"])
                    )

                except RuntimeError as exc:

                    # AUTH_GUARD_V10
                    if (
                        str(exc).startswith("STOP_HTTP_")
                        or str(exc) == "AUTH_REQUIRED"
                    ):
                        log(
                            "SCAN_ABORTED",
                            reason=str(exc)
                        )
                        raise

                    skipped.append({
                        "isin": isin,
                        "reason": str(exc)
                    })

                    log(
                        "SYMBOL_SKIPPED",
                        symbol=symbol,
                        reason=str(exc)
                    )

                except (
                    ValueError,
                    KeyError,
                    TypeError,
                    ZeroDivisionError
                ) as exc:

                    # MARKET_VALIDATION_DIAGNOSTICS_V5

                    validation_reason = type(exc).__name__

                    if isinstance(exc, ValueError):

                        candidate_reason = str(exc)

                        if (
                            candidate_reason
                            and len(candidate_reason) <= 100
                            and all(
                                ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_"
                                for ch in candidate_reason
                            )
                        ):

                            validation_reason = candidate_reason

                    print(
                        "STANDARD_VALIDATION_SKIP:",
                        isin,
                        validation_reason,
                        file=coverage_sys.stderr,
                        flush=True
                    )

                    skipped.append({
                        "isin": isin,
                        "reason": validation_reason
                    })

                    log(
                        "SYMBOL_SKIPPED",
                        symbol=symbol,
                        reason=validation_reason
                    )

        finally:
            context.close()

    rankings = {}

    for horizon in HORIZONS:

        rankings[horizon] = {}

        for group in GROUP_NAMES.values():

            eligible = [
                item for item in analyzed
                if item["group"] == group
                and horizon in item["scores"]
                and item["scores"][horizon]["score"] >= 65
            ]

            eligible.sort(
                key=lambda item:
                    item["scores"][horizon]["score"],
                reverse=True
            )

            rankings[horizon][group] = [
                {
                    "rank": rank,
                    "symbol": item["symbol"],
                    "isin": item["isin"],
                    "price_irr": item["closing_price"],
                    "rsi14": item["technical"]["rsi14"],
                    "pe": item["financial"]["pe"],
                    **item["scores"][horizon]
                }

                for rank, item in enumerate(
                    eligible[:TOP_COUNT],
                    start=1
                )
            ]

    if not analyzed:
        if not candidates:
            raise RuntimeError("NO_ELIGIBLE_BATCH")
        raise RuntimeError("NO_ANALYZED_SYMBOLS")

    result = {
        "provider": "MOFID",
        "mode": "PRELIMINARY_MARKET_SCAN",
        "currency": "IRR",
        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "run_id": RUN_ID,
        "risk_profile": "MODERATE",
        "market_observed_at": market_observed_at,
        "market_rows": len(rows),
        "deep_candidates": len(candidates),
        "analyzed": len(analyzed),
        "skipped": len(skipped),
        "excluded_market_units": sorted(
            EXCLUDED_UNITS
        ),
        "rankings": rankings,
        "details": analyzed,
        "skipped_details": skipped,
        "limitations": [
            "Liquidity-selected deep-analysis sample",
            "Market unit mapping is preliminary",
            "No retail money-flow data",
            "No historical fundamental backtest",
            "Fund NAV validation not implemented",
            "Fund distribution returns not verified",
            "No validated entry or exit targets",
            "Score is not a probability of profit"
        ],
        "backtested": False
    }

    enrich_rankings(result)

    save("scan-result.json", result)

    temporary = FINAL_REPORT.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2,
            allow_nan=False
        ),
        encoding="utf-8"
    )

    temporary.chmod(0o600)
    temporary.replace(FINAL_REPORT)

    log(
        "SCAN_END",
        status="SUCCESS",
        market_rows=len(rows),
        selected=len(candidates),
        analyzed=len(analyzed),
        skipped=len(skipped),
        duration_seconds=round(
            time.monotonic() - started, 2
        )
    )

    print("\n========== MARKET SCAN RESULT ==========")

    for horizon, groups in rankings.items():

        print("\nHORIZON:", horizon.upper())

        for group, items in groups.items():

            print(
                "GROUP:", group,
                "CANDIDATES:", len(items)
            )

            for item in items:

                print(
                    item["rank"],
                    item["symbol"],
                    "SCORE:", item["score"],
                    "PRICE:", item["price_irr"]
                )

    print("\nREPORT:", FINAL_REPORT)

    print("STATUS: SUCCESS")
