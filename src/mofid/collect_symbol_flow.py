import os
import re
import json
import fcntl

from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
from contextlib import closing

from playwright.sync_api import sync_playwright

from market_money_flow import (
    extract_dom,
    store_verified,
    database
)

os.umask(0o077)

HOME = Path.home()

PROFILE = HOME / "snap/chromium/common/mofid-auth"

LOCK = HOME / "refresh/worker.lock"

BASE = "https://tg.mofidonline.com"

TEHRAN = ZoneInfo("Asia/Tehran")

RUN_ID = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S"
)

TARGETS = [
    "فملی",
    "نوری",
    "عیار",
    "گنج",
    "شتبریز"
]

FULLINFO_PATTERN = re.compile(
    r"^/apigateway/api/v1/Rlc/FullInfo/"
    r"([A-Z0-9]{12})$"
)

OUTPUT = (
    HOME / "market/money-flow" / RUN_ID
)

OUTPUT.mkdir(
    parents=True,
    mode=0o700,
    exist_ok=True
)


def normalize(value):

    return (
        str(value)
        .replace("ي", "ی")
        .replace("ك", "ک")
        .replace("\u200c", "")
        .strip()
    )


def load_symbol_map():

    root = HOME / "market/scans"

    files = sorted(
        root.glob("*/market-map.json"),
        key=lambda file: file.stat().st_mtime,
        reverse=True
    )

    if not files:

        raise RuntimeError(
            "MARKET_MAP_NOT_FOUND"
        )

    data = json.loads(
        files[0].read_text(
            encoding="utf-8"
        )
    )

    if isinstance(data, dict):
        data = data.get("data")

    if not isinstance(data, list):

        raise RuntimeError(
            "INVALID_MARKET_MAP"
        )

    result = {}

    for target in TARGETS:

        matches = []

        for row in data:

            if not isinstance(row, dict):
                continue

            if normalize(
                row.get("symbolName", "")
            ) != normalize(target):

                continue

            isin = row.get("symbolIsin")

            if (
                isinstance(isin, str)
                and re.fullmatch(
                    r"[A-Z0-9]{12}",
                    isin
                )
            ):

                matches.append(isin)

        matches = sorted(set(matches))

        if len(matches) != 1:

            print(
                "SYMBOL_MAP_UNVERIFIED:",
                target,
                matches
            )

            continue

        result[target] = matches[0]

    return result


def trusted_page(page):

    url = urlsplit(page.url)

    return (
        url.scheme == "https"
        and url.hostname in (
            "tg.mofidonline.com",
            "mofidonline.com"
        )
        and url.port in (None, 443)
    )


def trusted_fullinfo(response):

    url = urlsplit(response.url)

    return (
        url.scheme == "https"
        and url.hostname == "mofidonline.com"
        and url.port in (None, 443)
        and response.request.method == "GET"
        and FULLINFO_PATTERN.fullmatch(
            url.path
        ) is not None
    )


def read_metrics(page):

    try:

        return extract_dom(page)

    except Exception:

        return None


def fingerprint(metrics):

    if not metrics:

        return None

    fields = {
        key: metrics.get(key)
        for key in (
            "retail_buy_per_capita_irr",
            "retail_sell_per_capita_irr",
            "buyer_power",
            "net_retail_money_irr",
            "participants"
        )
    }

    return json.dumps(
        fields,
        sort_keys=True,
        ensure_ascii=False
    )


def stable_metrics(page):

    previous = None
    consecutive = 0

    for attempt in range(12):

        if not trusted_page(page):

            raise RuntimeError(
                "AUTHENTICATION_REQUIRED"
            )

        current = read_metrics(page)

        if current:

            current_fp = fingerprint(current)

            if current_fp == previous:

                consecutive += 1

            else:

                consecutive = 0

            if consecutive >= 2:

                return current

            previous = current_fp

        page.wait_for_timeout(1000)

    raise RuntimeError(
        "MONEY_FLOW_NOT_STABLE"
    )


def locate_symbol(page, symbol):

    elements = page.get_by_text(
        symbol,
        exact=True
    ).all()

    candidates = []

    for element in elements:

        if not element.is_visible():
            continue

        inside = element.evaluate(
            """
            el => Boolean(
                el.closest(
                    'div.cursor-pointer.online-tools-m8on5k'
                )
            )
            """
        )

        if inside:

            candidates.append(element)

    if len(candidates) != 1:

        raise RuntimeError(
            "SYMBOL_CONTROL_NOT_UNIQUE"
        )

    return candidates[0]


def validate_fullinfo(data, expected_isin):

    if not isinstance(data, dict):

        raise ValueError(
            "INVALID_FULLINFO"
        )

    if data.get("isSuccess") is not True:

        raise ValueError(
            "FULLINFO_NOT_SUCCESSFUL"
        )

    payload = data.get("data")

    if not isinstance(payload, dict):

        raise ValueError(
            "FULLINFO_DATA_MISSING"
        )

    observed_isin = (
        payload.get("symbolIsin")
        or payload.get("isin")
    )

    if observed_isin != expected_isin:

        raise ValueError(
            "RESPONSE_ISIN_MISMATCH"
        )

    raw_date = payload.get(
        "lastTradedDate"
    )

    if not isinstance(raw_date, str):

        raise ValueError(
            "TRADE_DATE_MISSING"
        )

    trade_time = datetime.fromisoformat(
        raw_date.replace("Z", "+00:00")
    )

    if trade_time.tzinfo is None:

        trade_time = trade_time.replace(
            tzinfo=TEHRAN
        )

    trade_date = (
        trade_time.astimezone(
            TEHRAN
        ).date()
    )

    today = datetime.now(
        TEHRAN
    ).date()

    if trade_date != today:

        raise ValueError(
            "TRADE_DATE_NOT_CURRENT"
        )

    if (
        trade_time - datetime.now(TEHRAN)
    ).total_seconds() > 300:

        raise ValueError(
            "FUTURE_TRADE_TIMESTAMP"
        )

    return observed_isin, str(trade_date)


def collect_symbol(
    page,
    symbol,
    expected_isin
):

    previous = stable_metrics(page)

    previous_fp = fingerprint(previous)

    control = locate_symbol(
        page,
        symbol
    )

    print(
        "SELECT_SYMBOL:",
        symbol,
        expected_isin,
        flush=True
    )

    def response_matches(response):

        if not trusted_fullinfo(response):
            return False

        match = FULLINFO_PATTERN.fullmatch(
            urlsplit(response.url).path
        )

        return match.group(1) == expected_isin

    with page.expect_response(
        response_matches,
        timeout=20000
    ) as pending:

        control.click(
            timeout=10000
        )

    response = pending.value

    if response.status in (
        401, 403, 429
    ):

        raise RuntimeError(
            "STOP_HTTP_" + str(
                response.status
            )
        )

    if response.status != 200:

        raise RuntimeError(
            "FULLINFO_HTTP_ERROR"
        )

    observed_isin, trade_date = (
        validate_fullinfo(
            response.json(),
            expected_isin
        )
    )

    changed = False

    for attempt in range(15):

        page.wait_for_timeout(1000)

        current = read_metrics(page)

        if (
            current
            and fingerprint(current)
            != previous_fp
        ):

            changed = True
            break

    if not changed:

        raise RuntimeError(
            "MONEY_FLOW_CHANGE_NOT_CONFIRMED"
        )

    metrics = stable_metrics(page)

    if fingerprint(metrics) == previous_fp:

        raise RuntimeError(
            "STALE_COMPONENT_DATA"
        )

    metrics["symbol"] = symbol

    metrics["isin"] = expected_isin

    metrics["trade_date"] = trade_date

    metrics["identity_evidence"] = {
        "selected_symbol": symbol,
        "expected_isin": expected_isin,
        "fullinfo_response_isin": observed_isin,
        "component_changed": True,
        "component_stable": True
    }

    metrics["flow_timestamp_verified"] = False

    metrics["identity_validation"] = (
        "CORRELATED_UI_AND_FULLINFO"
    )

    metrics["status"] = (
        "PROVISIONAL_SYMBOL_OBSERVATION"
    )

    return metrics


def main():

    # DYNAMIC_MARKET_TARGETS_V1

    global TARGETS

    report_path = (
        HOME / "market/market-scan.json"
    )

    report = json.loads(
        report_path.read_text(
            encoding="utf-8"
        )
    )

    TARGETS = list(dict.fromkeys(
        item["symbol"]
        for item in report.get("details", [])
        if isinstance(item.get("symbol"), str)
        and item.get("symbol")
    ))

    mapping = load_symbol_map()

    print("========== SYMBOL MAP ==========")

    for symbol, isin in mapping.items():

        print(symbol, isin)

    if not mapping:

        raise RuntimeError(
            "NO_VERIFIED_SYMBOL_MAPPING"
        )

    results = []
    skipped = []

    with LOCK.open("a") as lock:

        try:

            fcntl.flock(
                lock,
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )

        except BlockingIOError:

            print("STATUS: BROWSER_BUSY")
            return

        print(
            "SHARED_BROWSER_LOCK: ACQUIRED"
        )

        with sync_playwright() as p:

            context = (
                p.chromium.launch_persistent_context(
                    user_data_dir=str(PROFILE),
                    executable_path="/snap/bin/chromium",
                    headless=True,
                    chromium_sandbox=True,
                    ignore_https_errors=False,
                    accept_downloads=False,
                    viewport={
                        "width": 1600,
                        "height": 1000
                    },
                    timeout=60000
                )
            )

            try:

                page = context.new_page()

                response = page.goto(
                    BASE + "/",
                    wait_until="domcontentloaded",
                    timeout=60000
                )

                if not trusted_page(page):

                    raise RuntimeError(
                        "AUTHENTICATION_REQUIRED"
                    )

                if response and response.status in (
                    401, 403, 429
                ):

                    raise RuntimeError(
                        "ACCESS_RESTRICTED"
                    )

                page.wait_for_timeout(10000)

                visible_mapping = {}

                for symbol, isin in mapping.items():

                    try:

                        locate_symbol(
                            page,
                            symbol
                        )

                        visible_mapping[symbol] = isin

                    except RuntimeError:
                        continue

                print(
                    "VISIBLE_SCAN_SYMBOLS:",
                    len(visible_mapping),
                    flush=True
                )

                mapping = visible_mapping

                for symbol, isin in mapping.items():

                    try:

                        metrics = collect_symbol(
                            page,
                            symbol,
                            isin
                        )

                        results.append(metrics)

                        print(
                            "FLOW_RESULT:",
                            json.dumps(
                                metrics,
                                ensure_ascii=False
                            ),
                            flush=True
                        )

                    except Exception as exc:

                        reason = str(exc)

                        skipped.append({
                            "symbol": symbol,
                            "isin": isin,
                            "reason": reason[:200]
                        })

                        print(
                            "FLOW_SKIPPED:",
                            symbol,
                            reason[:200],
                            flush=True
                        )

                        if reason.startswith(
                            "STOP_HTTP_"
                        ) or reason == (
                            "AUTHENTICATION_REQUIRED"
                        ):

                            break

                    page.wait_for_timeout(2000)

            finally:

                context.close()

    report = {
        "run_id": RUN_ID,
        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "source": "MOFID_UI",
        "identity_status": (
            "CORRELATED_NOT_FULLY_VERIFIED"
        ),
        "results": results,
        "skipped": skipped
    }

    destination = OUTPUT / "symbol-flow.json"

    destination.write_text(
        json.dumps(
            report,
            ensure_ascii=False,
            indent=2,
            allow_nan=False
        ),
        encoding="utf-8"
    )

    destination.chmod(0o600)

    with closing(database()) as conn:

        with conn:

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS
                money_flow_symbol_samples (
                    run_id TEXT NOT NULL,
                    isin TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    trade_date TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (run_id, isin)
                )
                """
            )

            for item in results:

                conn.execute(
                    """
                    INSERT INTO
                    money_flow_symbol_samples (
                        run_id,
                        isin,
                        observed_at,
                        trade_date,
                        status,
                        payload_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(run_id, isin)
                    DO UPDATE SET
                        observed_at=excluded.observed_at,
                        status=excluded.status,
                        payload_json=excluded.payload_json
                    """,
                    (
                        RUN_ID,
                        item["isin"],
                        report["generated_at"],
                        item["trade_date"],
                        item["status"],
                        json.dumps(
                            item,
                            ensure_ascii=False,
                            allow_nan=False
                        )
                    )
                )

        print(
            "STORED_SYMBOL_SAMPLES:",
            conn.execute(
                """
                SELECT COUNT(*)
                FROM money_flow_symbol_samples
                """
            ).fetchone()[0]
        )

        print(
            "DATABASE_INTEGRITY:",
            conn.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]
        )

    print("\n========== FINAL RESULT ==========")
    print("TARGET_SYMBOLS:", len(mapping))
    print("COLLECTED:", len(results))
    print("SKIPPED:", len(skipped))
    print("VERIFIED_FOR_SCORING: NO")
    print("REPORT:", destination)
    print("TRADING_ACTIONS: NONE")
    print("STATUS: COLLECTION_COMPLETED")


if __name__ == "__main__":
    main()

