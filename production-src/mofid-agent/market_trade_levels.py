import os
import math
import json
import statistics

from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from contextlib import closing

from market_storage import connect

os.umask(0o077)

TEHRAN = ZoneInfo("Asia/Tehran")

HORIZONS = {
    "short": {
        "lookback": 30,
        "pivot_width": 2,
        "stop_atr": 1.0,
        "max_risk_percent": 5,
        "minimum_rr": 1.5
    },
    "swing": {
        "lookback": 60,
        "pivot_width": 3,
        "stop_atr": 1.5,
        "max_risk_percent": 8,
        "minimum_rr": 2.0
    },
    "medium": {
        "lookback": 120,
        "pivot_width": 5,
        "stop_atr": 2.0,
        "max_risk_percent": 12,
        "minimum_rr": 2.0
    },
    "long": {
        "lookback": 250,
        "pivot_width": 8,
        "stop_atr": 3.0,
        "max_risk_percent": 18,
        "minimum_rr": 2.5
    }
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS trade_level_history (
    run_id TEXT NOT NULL,
    isin TEXT NOT NULL,
    horizon TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (run_id, isin, horizon)
);

CREATE INDEX IF NOT EXISTS idx_trade_levels_history
ON trade_level_history(isin, horizon, observed_at);
"""


def positive(value):

    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
    )


def unavailable(reason):

    return {
        "status": reason,
        "entry_low_irr": None,
        "entry_high_irr": None,
        "stop_loss_irr": None,
        "target_1_irr": None,
        "target_2_irr": None,
        "risk_reward": None,
        "research_only": True
    }


def database():

    conn = connect()

    conn.executescript(SCHEMA)

    return conn


def load_candles(conn, isin):

    rows = conn.execute(
        """
        SELECT
            candle_time,
            open,
            high,
            low,
            close,
            volume
        FROM daily_candles
        WHERE isin = ?
          AND adjusted = 1
        ORDER BY candle_time DESC
        LIMIT 300
        """,
        (isin,)
    ).fetchall()

    candles = []

    for row in reversed(rows):

        timestamp, o, h, l, c, v = row

        if not all(
            positive(value)
            for value in (o, h, l, c)
        ):

            raise ValueError(
                "INVALID_OHLC"
            )

        if h < max(o, l, c):

            raise ValueError(
                "INVALID_HIGH"
            )

        if l > min(o, h, c):

            raise ValueError(
                "INVALID_LOW"
            )

        if (
            not isinstance(v, (int, float))
            or not math.isfinite(v)
            or v < 0
        ):

            raise ValueError(
                "INVALID_VOLUME"
            )

        candles.append({
            "time": int(timestamp),
            "open": float(o),
            "high": float(h),
            "low": float(l),
            "close": float(c),
            "volume": float(v)
        })

    timestamps = [
        item["time"]
        for item in candles
    ]

    if (
        timestamps != sorted(timestamps)
        or len(timestamps) != len(set(timestamps))
    ):

        raise ValueError(
            "INVALID_CANDLE_SEQUENCE"
        )

    return candles


def atr14(candles):

    if len(candles) < 15:
        return None

    ranges = []

    for index in range(
        1, len(candles)
    ):

        current = candles[index]
        previous = candles[index - 1]

        true_range = max(
            current["high"] - current["low"],
            abs(
                current["high"]
                - previous["close"]
            ),
            abs(
                current["low"]
                - previous["close"]
            )
        )

        ranges.append(true_range)

    atr = statistics.mean(
        ranges[:14]
    )

    for value in ranges[14:]:

        atr = (
            atr * 13 + value
        ) / 14

    return atr if positive(atr) else None


def pivots(candles, width):

    supports = []
    resistances = []

    for index in range(
        width,
        len(candles) - width
    ):

        current = candles[index]

        window = candles[
            index - width:
            index + width + 1
        ]

        low = current["low"]
        high = current["high"]

        if (
            low == min(
                item["low"]
                for item in window
            )
            and sum(
                item["low"] == low
                for item in window
            ) == 1
        ):

            supports.append(low)

        if (
            high == max(
                item["high"]
                for item in window
            )
            and sum(
                item["high"] == high
                for item in window
            ) == 1
        ):

            resistances.append(high)

    return supports, resistances


def cluster_levels(levels, tolerance):

    if not levels:
        return []

    groups = []

    for level in sorted(levels):

        if not groups:

            groups.append([level])
            continue

        current = groups[-1]

        center = statistics.median(
            current
        )

        if abs(level - center) <= tolerance:

            current.append(level)

        else:

            groups.append([level])

    return [
        {
            "price": statistics.median(group),
            "touches": len(group)
        }
        for group in groups
    ]


def calculate_levels(
    candles,
    market_price,
    last_trade_date,
    horizon
):

    settings = HORIZONS[horizon]

    lookback = settings["lookback"]

    if len(candles) < lookback:

        return unavailable(
            "INSUFFICIENT_HISTORY"
        )

    if not positive(market_price):

        return unavailable(
            "INVALID_MARKET_PRICE"
        )

    latest = candles[-1]

    candle_date = datetime.fromtimestamp(
        latest["time"],
        TEHRAN
    ).date().isoformat()

    if candle_date != last_trade_date:

        return unavailable(
            "CANDLE_QUOTE_DATE_MISMATCH"
        )

    # Do not silently mix incompatible
    # adjusted and unadjusted price scales.

    closing_difference = abs(
        market_price / latest["close"] - 1
    )

    if closing_difference > 0.03:

        return unavailable(
            "PRICE_SCALE_UNVERIFIED"
        )

    atr = atr14(candles)

    if not positive(atr):

        return unavailable(
            "ATR_UNAVAILABLE"
        )

    # The latest candle is excluded from
    # historical pivot identification.

    historical = candles[-lookback:-1]

    lows, highs = pivots(
        historical,
        settings["pivot_width"]
    )

    tolerance = max(
        atr * 0.35,
        market_price * 0.002
    )

    support_levels = cluster_levels(
        lows,
        tolerance
    )

    resistance_levels = cluster_levels(
        highs,
        tolerance
    )

    supports = sorted(
        [
            level for level in support_levels
            if level["price"] < market_price
        ],
        key=lambda item: item["price"],
        reverse=True
    )

    resistances = sorted(
        [
            level for level in resistance_levels
            if level["price"] > market_price
        ],
        key=lambda item: item["price"]
    )

    result = unavailable(
        "NO_COMPLETE_SETUP"
    )

    result.update({
        "market_price_irr": market_price,
        "candle_date": candle_date,
        "atr14_irr": round(atr, 2),
        "atr_percent": round(
            atr / market_price * 100,
            4
        ),
        "lookback_sessions": lookback,
        "supports": [
            {
                "price_irr": round(
                    item["price"]
                ),
                "touches": item["touches"]
            }
            for item in supports[:3]
        ],
        "resistances": [
            {
                "price_irr": round(
                    item["price"]
                ),
                "touches": item["touches"]
            }
            for item in resistances[:3]
        ],
        "backtested": False,
        "included_in_scoring": False
    })

    if not supports:

        result["status"] = (
            "NO_CONFIRMED_SUPPORT"
        )

        return result

    support = supports[0]["price"]

    result["support_distance_percent"] = round(
        (market_price / support - 1) * 100,
        4
    )

    if not resistances:

        result["status"] = (
            "NO_HISTORICAL_RESISTANCE"
        )

        return result

    resistance = resistances[0]["price"]

    result["resistance_distance_percent"] = round(
        (resistance / market_price - 1) * 100,
        4
    )

    entry_low = math.ceil(support)

    entry_high = math.floor(
        min(
            market_price,
            support + atr * 0.5
        )
    )

    stop = math.floor(
        support
        - atr * settings["stop_atr"]
    )

    target_1 = math.floor(
        resistance
        - atr * 0.15
    )

    target_2 = (
        math.floor(
            resistances[1]["price"]
            - atr * 0.15
        )
        if len(resistances) > 1
        else None
    )

    if not (
        0 < stop
        < entry_low
        <= entry_high
        < target_1
    ):

        result["status"] = (
            "INVALID_LEVEL_GEOMETRY"
        )

        return result

    if (
        target_2 is not None
        and target_2 <= target_1
    ):

        target_2 = None

    # Conservative calculation:
    # use the upper entry boundary.

    risk = entry_high - stop
    reward = target_1 - entry_high

    rr = reward / risk

    risk_percent = (
        risk / entry_high * 100
    )

    reward_percent = (
        reward / entry_high * 100
    )

    result.update({
        "entry_low_irr": entry_low,
        "entry_high_irr": entry_high,
        "stop_loss_irr": stop,
        "target_1_irr": target_1,
        "target_2_irr": target_2,
        "risk_percent": round(
            risk_percent, 4
        ),
        "reward_percent": round(
            reward_percent, 4
        ),
        "risk_reward": round(rr, 4),
        "minimum_required_rr": (
            settings["minimum_rr"]
        ),
        "maximum_risk_percent": (
            settings["max_risk_percent"]
        ),
        "fees_included": False,
        "slippage_included": False,
        "execution_verified": False
    })

    if risk_percent > (
        settings["max_risk_percent"]
    ):

        result["status"] = (
            "RISK_TOO_HIGH"
        )

    elif rr < settings["minimum_rr"]:

        result["status"] = (
            "INSUFFICIENT_RISK_REWARD"
        )

    elif market_price > entry_high:

        result["status"] = (
            "WAIT_FOR_ENTRY_ZONE"
        )

    else:

        result["status"] = (
            "RESEARCH_SETUP"
        )

    return result


def enrich_trade_levels(report):

    run_id = report.get("run_id")

    if not run_id:

        raise ValueError(
            "MARKET_RUN_ID_MISSING"
        )

    observed_at = datetime.now(
        timezone.utc
    ).isoformat()

    coverage = {
        horizon: {}
        for horizon in HORIZONS
    }

    indexed = {}

    with closing(database()) as conn:

        with conn:

            for item in report["details"]:

                isin = item["isin"]

                price = item.get(
                    "last_price"
                )

                trade_date = str(
                    item.get(
                        "last_trade_date", ""
                    )
                )[:10]

                levels = {}

                try:

                    candles = load_candles(
                        conn,
                        isin
                    )

                    for horizon in HORIZONS:

                        levels[horizon] = (
                            calculate_levels(
                                candles,
                                price,
                                trade_date,
                                horizon
                            )
                        )

                except (
                    ValueError,
                    TypeError,
                    OverflowError
                ):

                    levels = {
                        horizon: unavailable(
                            "INVALID_SOURCE_DATA"
                        )
                        for horizon in HORIZONS
                    }

                item["trade_levels"] = levels

                indexed[isin] = levels

                for horizon, result in levels.items():

                    status = result["status"]

                    coverage[horizon][status] = (
                        coverage[horizon].get(
                            status, 0
                        ) + 1
                    )

                    conn.execute(
                        """
                        INSERT INTO trade_level_history (
                            run_id,
                            isin,
                            horizon,
                            observed_at,
                            status,
                            payload_json
                        )
                        VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT(
                            run_id,
                            isin,
                            horizon
                        )
                        DO UPDATE SET
                            observed_at=
                                excluded.observed_at,
                            status=excluded.status,
                            payload_json=
                                excluded.payload_json
                        """,
                        (
                            run_id,
                            isin,
                            horizon,
                            observed_at,
                            status,
                            json.dumps(
                                result,
                                ensure_ascii=False,
                                allow_nan=False
                            )
                        )
                    )

    for horizon, groups in report.get(
        "rankings",
        {}
    ).items():

        for rows in groups.values():

            for row in rows:

                row["trade_levels"] = indexed.get(
                    row.get("isin"),
                    {}
                ).get(
                    horizon,
                    unavailable("UNAVAILABLE")
                )

    report["trade_level_coverage"] = coverage

    print(
        "TRADE_LEVEL_COVERAGE:",
        json.dumps(coverage),
        flush=True
    )

    return report


if __name__ == "__main__":

    with closing(database()) as conn:

        print(
            "TRADE_LEVEL_HISTORY:",
            conn.execute(
                """
                SELECT COUNT(*)
                FROM trade_level_history
                """
            ).fetchone()[0]
        )

        print(
            "DATABASE_INTEGRITY:",
            conn.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]
        )

