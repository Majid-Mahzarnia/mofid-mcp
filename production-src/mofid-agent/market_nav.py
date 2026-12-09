import os
import re
import json
import math

from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from contextlib import closing

from market_storage import connect

os.umask(0o077)

TEHRAN = ZoneInfo("Asia/Tehran")

API_PREFIX = "/apigateway/api/v1/"

NAV_PATH = re.compile(
    r"/apigateway/api/v1/Rlc/FullInfo/[A-Z0-9]{12}"
)

FUND_GROUPS = {
    "EQUITY_FUND",
    "FIXED_INCOME_FUND",
    "MIXED_FUND",
    "COMMODITY_FUND",
    "FUND_OF_FUNDS",
    "REAL_ESTATE_FUND",
    "SECTOR_FUND"
}

MAX_AGE_HOURS = 24
MAX_TIME_GAP_MINUTES = 120

SCHEMA = """
CREATE TABLE IF NOT EXISTS fund_nav_observations (
    run_id TEXT NOT NULL,
    isin TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (run_id, isin)
);

CREATE INDEX IF NOT EXISTS idx_nav_observed_at
ON fund_nav_observations(observed_at);

CREATE INDEX IF NOT EXISTS idx_nav_isin
ON fund_nav(isin, snapshot_time);
"""


def now():

    return datetime.now(timezone.utc)


def positive_number(value):

    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
    )


def parse_timestamp(value):

    if not isinstance(value, str):
        return None

    value = value.strip()

    if not re.search(r"\d{2}:\d{2}", value):
        return None

    try:

        result = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

        if result.tzinfo is None:
            result = result.replace(tzinfo=TEHRAN)

        return result

    except ValueError:
        return None


def quote_metrics(summary, technical):

    bid = summary.get("bestBuyPrice")
    ask = summary.get("bestSellPrice")

    spread = None

    if (
        positive_number(bid)
        and positive_number(ask)
        and ask >= bid
    ):

        midpoint = (bid + ask) / 2

        spread = round(
            (ask - bid) / midpoint * 100,
            4
        )

    relative_volume = technical.get(
        "relative_volume"
    )

    return {
        "best_bid_irr": bid,
        "best_ask_irr": ask,
        "spread_percent": spread,
        "relative_volume": relative_volume,
        "total_trade_value_irr": summary.get(
            "totalTradePrice"
        ),
        "total_number_of_trades": summary.get(
            "totalNumberOfTrades"
        ),
        "money_flow_available": False
    }


def calculate_nav(data, summary):

    nav = data.get("navCancel")
    issuance = data.get("navIssuanceCost")

    price = summary.get("lastTradedPrice")
    closing_price = summary.get("closingPrice")

    nav_date = data.get("navDate")
    quote_date = summary.get("lastTradedDate")

    result = {
        "status": "UNVALIDATED",
        "nav_cancel_irr": nav,
        "nav_issuance_irr": issuance,
        "market_price_irr": price,
        "closing_price_irr": closing_price,
        "nav_date": nav_date,
        "quote_date": quote_date,
        "nav_age_hours": None,
        "quote_age_hours": None,
        "time_gap_minutes": None,
        "premium_percent": None,
        "indicative_premium_percent": None,
        "closing_premium_percent": None,
        "validated": False
    }

    if not (
        positive_number(nav)
        and positive_number(price)
    ):

        result["status"] = "NAV_OR_PRICE_MISSING"
        return result

    indicative = round(
        (price / nav - 1) * 100,
        4
    )

    result["indicative_premium_percent"] = (
        indicative
    )

    nav_time = parse_timestamp(nav_date)
    quote_time = parse_timestamp(quote_date)

    if nav_time is None or quote_time is None:

        result["status"] = "TIMESTAMP_UNVERIFIED"
        return result

    observed = now()

    nav_age = (
        observed - nav_time
    ).total_seconds() / 3600

    quote_age = (
        observed - quote_time
    ).total_seconds() / 3600

    time_gap = abs(
        (nav_time - quote_time).total_seconds()
    ) / 60

    result["nav_age_hours"] = round(
        nav_age, 3
    )

    result["quote_age_hours"] = round(
        quote_age, 3
    )

    result["time_gap_minutes"] = round(
        time_gap, 2
    )

    if min(nav_age, quote_age) < -(5 / 60):

        result["status"] = "FUTURE_TIMESTAMP"
        return result

    if (
        nav_age > MAX_AGE_HOURS
        or quote_age > MAX_AGE_HOURS
    ):

        result["status"] = "STALE_DATA"
        return result

    if (
        nav_time.astimezone(TEHRAN).date()
        != quote_time.astimezone(TEHRAN).date()
    ):

        result["status"] = "DATE_MISMATCH"
        return result

    if time_gap > MAX_TIME_GAP_MINUTES:

        result["status"] = "TIME_GAP_EXCEEDED"
        return result

    result["premium_percent"] = indicative

    if positive_number(closing_price):

        result["closing_premium_percent"] = round(
            (closing_price / nav - 1) * 100,
            4
        )

    result["status"] = "VALID"
    result["validated"] = True

    return result


def database():

    conn = connect()
    conn.executescript(SCHEMA)

    return conn


def store_observation(run_id, isin, result):

    timestamp = now().isoformat()

    with closing(database()) as conn:

        with conn:

            conn.execute(
                """
                INSERT INTO fund_nav_observations (
                    run_id,
                    isin,
                    observed_at,
                    status,
                    payload_json
                )
                VALUES (?, ?, ?, ?, ?)

                ON CONFLICT(run_id, isin)
                DO UPDATE SET
                    observed_at=excluded.observed_at,
                    status=excluded.status,
                    payload_json=excluded.payload_json
                """,
                (
                    run_id,
                    isin,
                    timestamp,
                    result["status"],
                    json.dumps(
                        result,
                        ensure_ascii=False,
                        allow_nan=False
                    )
                )
            )

            if positive_number(
                result.get("nav_cancel_irr")
            ):

                conn.execute(
                    """
                    INSERT INTO fund_nav (
                        isin,
                        snapshot_time,
                        nav_date,
                        nav_cancel,
                        nav_issuance,
                        market_price,
                        premium_percent
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        isin,
                        timestamp,
                        result.get("nav_date"),
                        result.get("nav_cancel_irr"),
                        result.get("nav_issuance_irr"),
                        result.get("market_price_irr"),
                        result.get("premium_percent")
                    )
                )


def collect_nav(
    request_data,
    context,
    observed_headers,
    isin,
    group,
    summary,
    run_id
):

    if group not in FUND_GROUPS:

        return {
            "status": "NOT_APPLICABLE",
            "validated": False
        }

    if not re.fullmatch(
        r"[A-Z0-9]{12}",
        isin
    ):

        raise ValueError("INVALID_NAV_ISIN")

    templates = [
        path for path in observed_headers
        if NAV_PATH.fullmatch(path)
    ]

    if not templates:

        result = {
            "status": "REQUEST_TEMPLATE_NOT_OBSERVED",
            "validated": False,
            "premium_percent": None
        }

        store_observation(run_id, isin, result)

        return result

    endpoint = "Rlc/FullInfo/" + isin

    path = API_PREFIX + endpoint

    if path not in observed_headers:

        observed_headers[path] = (
            observed_headers[templates[-1]].copy()
        )

    try:

        response = request_data(
            context,
            "GET",
            endpoint
        )

        if (
            not isinstance(response, dict)
            or response.get("isSuccess") is not True
            or not isinstance(response.get("data"), dict)
        ):

            result = {
                "status": "NAV_RESPONSE_INVALID",
                "validated": False,
                "premium_percent": None
            }

        else:

            data = response["data"]

            returned_isin = data.get(
                "symbolIsin"
            ) or data.get("isin")

            if returned_isin and returned_isin != isin:

                result = {
                    "status": "SYMBOL_MISMATCH",
                    "validated": False,
                    "premium_percent": None
                }

            else:

                result = calculate_nav(
                    data,
                    summary
                )

                result["identity_validation"] = (
                    "RESPONSE_ISIN"
                    if returned_isin
                    else "REQUEST_PATH_ONLY"
                )

    except RuntimeError as exc:

        if str(exc).startswith("STOP_HTTP_"):
            raise

        if "AUTH" in str(exc).upper():
            raise

        result = {
            "status": "NAV_REQUEST_FAILED",
            "validated": False,
            "premium_percent": None
        }

    except Exception as exc:

        result = {
            "status": "NAV_REQUEST_ERROR",
            "error_type": type(exc).__name__,
            "validated": False,
            "premium_percent": None
        }

    store_observation(
        run_id,
        isin,
        result
    )

    print(
        "NAV_RESULT",
        isin,
        result["status"],
        result.get("premium_percent"),
        flush=True
    )

    return result


def enrich_rankings(report):

    details = {
        item["isin"]: item
        for item in report.get("details", [])
    }

    for groups in report.get(
        "rankings", {}
    ).values():

        for rows in groups.values():

            for row in rows:

                item = details.get(
                    row.get("isin"),
                    {}
                )

                row["nav"] = item.get("nav")

                row["quote_metrics"] = item.get(
                    "quote_metrics"
                )

    funds = [
        item for item in details.values()
        if item.get("group") in FUND_GROUPS
    ]

    valid = sum(
        item.get("nav", {}).get(
            "validated"
        ) is True
        for item in funds
    )

    report["nav_coverage"] = {
        "funds_analyzed": len(funds),
        "validated_nav": valid,
        "unvalidated_nav": len(funds) - valid,
        "included_in_scoring": False
    }


def status():

    with closing(database()) as conn:

        print(
            "NAV_HISTORY_RECORDS:",
            conn.execute(
                "SELECT COUNT(*) FROM fund_nav"
            ).fetchone()[0]
        )

        run = conn.execute(
            """
            SELECT MAX(run_id)
            FROM fund_nav_observations
            """
        ).fetchone()[0]

        print("LATEST_NAV_RUN:", run)

        if run:

            for row in conn.execute(
                """
                SELECT status, COUNT(*)
                FROM fund_nav_observations
                WHERE run_id = ?
                GROUP BY status
                ORDER BY COUNT(*) DESC
                """,
                (run,)
            ):

                print("NAV_STATUS:", row)

        print(
            "DATABASE_INTEGRITY:",
            conn.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]
        )


if __name__ == "__main__":
    status()
