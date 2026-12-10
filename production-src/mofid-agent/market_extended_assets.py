import os
import re
import json
import math
import time
import statistics

from datetime import datetime, timezone
from collections import Counter, defaultdict
from contextlib import closing

from market_storage import connect

from market_incremental import incremental_chart

os.umask(0o077)

BATCH_SIZE = 12

SOFT_BUDGET_SECONDS = 100

STANDARD_GROUPS = {
    1, 3, 4, 5, 8, 31, 32, 43
}

GROUP_LABELS = {
    10: "COMMODITY_CERTIFICATE",
    18: "OTHER_EQUITY_18",
    19: "OTHER_EQUITY_19",
    20: "OTHER_EQUITY_20",
    21: "OTHER_EQUITY_21",
    23: "GOVERNMENT_MURABAHA",
    24: "LEASE_SUKUK",
    26: "TREASURY_BILL",
    27: "OTHER_DEBT_INSTRUMENT",
    52: "PROJECT_OR_COMMODITY_FUND",
    54: "LEVERAGED_EQUITY_FUND"
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS extended_asset_state (
    isin TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    market_unit INTEGER,
    asset_group TEXT NOT NULL,
    last_attempt_epoch REAL NOT NULL,
    last_attempt_at TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS extended_asset_history (
    run_id TEXT NOT NULL,
    isin TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (run_id, isin)
);
"""


def database():
    conn = connect()
    conn.executescript(SCHEMA)
    return conn


def positive(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
    )


def now():
    return datetime.now(timezone.utc)


def select_extended(rows):

    unique = {}

    for row in rows:

        if not isinstance(row, dict):
            continue

        isin = row.get("symbolIsin")

        if not isinstance(isin, str):
            continue

        if not re.fullmatch(
            r"[A-Z0-9]{12}", isin
        ):
            continue

        unit = row.get("marketUnit")

        if (
            unit not in STANDARD_GROUPS
            or not positive(row.get("price"))
            or not positive(row.get("value"))
        ):
            unique[isin] = row

    with closing(database()) as conn:

        previous = dict(
            conn.execute(
                """
                SELECT isin, last_attempt_epoch
                FROM extended_asset_state
                """
            ).fetchall()
        )

    queues = defaultdict(list)

    for row in unique.values():

        queues[
            str(row.get("marketUnit"))
        ].append(row)

    for queue in queues.values():

        queue.sort(
            key=lambda row: (
                previous.get(
                    row["symbolIsin"], 0
                ),
                row["symbolIsin"]
            )
        )

    selected = []

    while len(selected) < BATCH_SIZE:

        available = [
            queue
            for queue in queues.values()
            if queue
        ]

        if not available:
            break

        available.sort(
            key=lambda queue: (
                previous.get(
                    queue[0]["symbolIsin"], 0
                ),
                queue[0]["symbolIsin"]
            )
        )

        for queue in available:

            selected.append(queue.pop(0))

            if len(selected) >= BATCH_SIZE:
                break

    return selected, len(unique)


def save_result(run_id, item):

    observed = now()

    payload = json.dumps(
        item,
        ensure_ascii=False,
        allow_nan=False
    )

    with closing(database()) as conn:

        with conn:

            conn.execute(
                """
                INSERT INTO extended_asset_state (
                    isin,
                    symbol,
                    market_unit,
                    asset_group,
                    last_attempt_epoch,
                    last_attempt_at,
                    status,
                    payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)

                ON CONFLICT(isin)
                DO UPDATE SET
                    symbol=excluded.symbol,
                    market_unit=excluded.market_unit,
                    asset_group=excluded.asset_group,
                    last_attempt_epoch=
                        excluded.last_attempt_epoch,
                    last_attempt_at=
                        excluded.last_attempt_at,
                    status=excluded.status,
                    payload_json=excluded.payload_json
                """,
                (
                    item["isin"],
                    item["symbol"],
                    item["market_unit"],
                    item["group"],
                    observed.timestamp(),
                    observed.isoformat(),
                    item["status"],
                    payload
                )
            )

            conn.execute(
                """
                INSERT OR REPLACE
                INTO extended_asset_history
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    item["isin"],
                    observed.isoformat(),
                    item["status"],
                    payload
                )
            )


def historical_metrics(isin):

    with closing(database()) as conn:

        rows = conn.execute(
            """
            SELECT candle_time, close, volume
            FROM daily_candles
            WHERE isin = ?
              AND adjusted = 1
            ORDER BY candle_time
            """,
            (isin,)
        ).fetchall()

    valid = [
        row for row in rows
        if positive(row[1])
    ]

    prices = [
        float(row[1])
        for row in valid
    ]

    result = {
        "history_count": len(prices),
        "returns_percent": {},
        "daily_volatility_percent": None,
        "max_drawdown_percent": None,
        "research_only": True
    }

    if not prices:
        return result

    for period in (5, 20, 60, 120, 250):

        if len(prices) > period:

            result["returns_percent"][
                str(period)
            ] = round(
                (
                    prices[-1]
                    / prices[-period-1]
                    - 1
                ) * 100,
                4
            )

    recent = prices[-61:]

    if len(recent) >= 3:

        returns = [
            math.log(
                recent[i] / recent[i-1]
            )
            for i in range(1, len(recent))
        ]

        result["daily_volatility_percent"] = (
            round(
                statistics.stdev(returns) * 100,
                4
            )
        )

    peak = prices[0]
    max_drawdown = 0

    for price in prices:

        peak = max(peak, price)

        max_drawdown = max(
            max_drawdown,
            (1 - price / peak) * 100
        )

    result["max_drawdown_percent"] = round(
        max_drawdown, 4
    )

    return result


def collect_extended(
    request_data,
    context,
    rows,
    run_id
):

    start_clock = time.monotonic()

    selected, universe_count = (
        select_extended(rows)
    )

    print(
        "EXTENDED_UNIVERSE:", universe_count,
        "| SELECTED:", len(selected),
        flush=True
    )

    if not selected:
        return

    response = request_data(
        context,
        "POST",
        "Rlc/SymbolSummery",
        payload={
            "symbolIsins": [
                row["symbolIsin"]
                for row in selected
            ]
        }
    )

    summaries = (
        response.get("data")
        if isinstance(response, dict)
        else None
    )

    if not isinstance(summaries, dict):

        raise RuntimeError(
            "INVALID_EXTENDED_SUMMARIES"
        )

    statuses = Counter()

    end = int(time.time())
    start = end - 730 * 86400

    for row in selected:

        if (
            time.monotonic() - start_clock
            >= SOFT_BUDGET_SECONDS
        ):

            print(
                "EXTENDED_BUDGET_REACHED",
                flush=True
            )

            break

        isin = row["symbolIsin"]
        unit = row.get("marketUnit")

        item = {
            "isin": isin,
            "symbol": row.get(
                "symbolName", isin
            ),
            "company": row.get(
                "companyName"
            ),
            "market_unit": unit,
            "group": GROUP_LABELS.get(
                unit,
                "MARKET_UNIT_" + str(unit)
            ),
            "group_classification_verified": False,
            "price_irr": row.get("price"),
            "trade_value_irr": row.get("value"),
            "included_in_standard_ranking": False,
            "status": "NOT_ANALYZED"
        }

        summary = summaries.get(isin)

        if not isinstance(summary, dict):

            item["status"] = (
                "SUMMARY_UNAVAILABLE"
            )

        else:

            item["quote"] = {
                key: summary.get(key)
                for key in (
                    "stateCode",
                    "lastTradedPrice",
                    "closingPrice",
                    "lastTradedDate",
                    "totalTradePrice",
                    "totalNumberOfTrades",
                    "bestBuyPrice",
                    "bestSellPrice"
                )
            }

            trade_date = str(
                summary.get(
                    "lastTradedDate", ""
                )
            )[:10]

            try:

                datetime.strptime(
                    trade_date,
                    "%Y-%m-%d"
                )

            except ValueError:

                item["status"] = (
                    "TRADE_DATE_UNAVAILABLE"
                )

            else:

                try:

                    incremental_chart(
                        request_data,
                        context,
                        isin,
                        start,
                        end,
                        trade_date,
                        run_id
                    )

                    metrics = historical_metrics(
                        isin
                    )

                    item["technical"] = metrics

                    if metrics["history_count"] >= 60:

                        item["status"] = (
                            "DESCRIPTIVE_ANALYSIS_AVAILABLE"
                        )

                    else:

                        item["status"] = (
                            "LIMITED_HISTORY"
                        )

                except Exception as exc:

                    reason = str(exc)

                    if (
                        "STOP_HTTP_" in reason
                        or "AUTH_REQUIRED" in reason
                        or "SESSION_CHECK_REQUIRED" in reason
                    ):
                        raise

                    if reason == "HISTORY_COOLDOWN_ACTIVE":

                        metrics = historical_metrics(isin)
                        item["technical"] = metrics

                        if metrics["history_count"] >= 60:
                            item["status"] = (
                                "DESCRIPTIVE_ANALYSIS_AVAILABLE"
                            )
                        elif metrics["history_count"] > 0:
                            item["status"] = "LIMITED_HISTORY"
                        else:
                            item["status"] = "HISTORY_UNAVAILABLE"

                        item["history_retry_status"] = "COOLDOWN"

                    else:

                        item["status"] = "HISTORY_UNAVAILABLE"

                    item["error_type"] = (
                        type(exc).__name__
                    )

        save_result(
            run_id, item
        )

        statuses[item["status"]] += 1

        print(
            "EXTENDED_ASSET:",
            item["symbol"],
            "| GROUP:", item["group"],
            "| STATUS:", item["status"],
            flush=True
        )

    print(
        "EXTENDED_RESULTS:",
        json.dumps(dict(statuses)),
        flush=True
    )


def status():

    with closing(database()) as conn:

        for row in conn.execute(
            """
            SELECT
                market_unit,
                asset_group,
                status,
                COUNT(*)
            FROM extended_asset_state
            GROUP BY
                market_unit,
                asset_group,
                status
            ORDER BY market_unit
            """
        ):

            print(*row, sep=" | ")

        print(
            "EXTENDED_SYMBOLS:",
            conn.execute(
                """
                SELECT COUNT(*)
                FROM extended_asset_state
                """
            ).fetchone()[0]
        )

        print(
            "DATABASE_INTEGRITY:",
            conn.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]
        )


if __name__ == "__main__":
    status()

