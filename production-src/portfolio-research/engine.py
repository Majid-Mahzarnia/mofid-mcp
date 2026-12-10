#!/usr/bin/env python3
# PORTFOLIO_RESEARCH_V9

import datetime as dt
import fcntl
import hashlib
import json
import math
import os
import pathlib
import sqlite3
import statistics
import time

VERSION = "9.1.0"

SOURCE = pathlib.Path(
    "/home/mofid-agent/database/market.db"
)

STATE = pathlib.Path(
    "/var/lib/portfolio-research"
)

TARGET = STATE / "research.db"

MIN_HISTORY = 60
FRESHNESS_DAYS = 4

IRAN = dt.timezone(dt.timedelta(hours=3, minutes=30))


def utc_now():

    return dt.datetime.now(
        dt.timezone.utc
    ).isoformat()


def encode(data):

    return json.dumps(
        data,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":")
    )


def source_db():

    db = sqlite3.connect(
        SOURCE.as_uri() + "?mode=ro",
        uri=True,
        timeout=5,
        isolation_level=None
    )

    db.row_factory = sqlite3.Row

    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA busy_timeout=5000")

    return db


def research_db():

    db = sqlite3.connect(
        TARGET,
        timeout=10
    )

    db.row_factory = sqlite3.Row

    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    db.execute("PRAGMA busy_timeout=10000")

    db.executescript("""
        CREATE TABLE IF NOT EXISTS historical_analysis (
            isin TEXT PRIMARY KEY,
            symbol TEXT,
            asset_group TEXT,
            standard_available INTEGER NOT NULL,
            status TEXT NOT NULL,
            candle_count INTEGER NOT NULL,
            last_candle_date TEXT,
            fingerprint TEXT,
            calculated_at TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_research_symbol
        ON historical_analysis(symbol);

        CREATE INDEX IF NOT EXISTS idx_research_status
        ON historical_analysis(status, standard_available);

        CREATE TABLE IF NOT EXISTS research_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
    """)

    db.commit()

    return db


def average(values, length):

    if len(values) < length:
        return None

    return statistics.fmean(values[-length:])


def ema(values, length):

    if len(values) < length:
        return []

    alpha = 2.0 / (length + 1)

    value = statistics.fmean(
        values[:length]
    )

    result = [value]

    for current in values[length:]:

        value = (
            alpha * current
            + (1 - alpha) * value
        )

        result.append(value)

    return result


def wilder(values, length):

    if len(values) < length:
        return None

    value = statistics.fmean(
        values[:length]
    )

    for current in values[length:]:

        value = (
            value * (length - 1) + current
        ) / length

    return value


def rsi(values, length=14):

    changes = [
        b - a
        for a, b in zip(values, values[1:])
    ]

    gains = [max(x, 0) for x in changes]
    losses = [max(-x, 0) for x in changes]

    gain = wilder(gains, length)
    loss = wilder(losses, length)

    if gain is None or loss is None:
        return None

    if gain == 0 and loss == 0:
        return 50.0

    if loss == 0:
        return 100.0

    return 100 - 100 / (1 + gain / loss)


def parse_date(value):

    text = str(value).strip()

    try:

        number = float(text)

        if not math.isfinite(number):
            raise ValueError("INVALID_TIMESTAMP")

        if len(text) == 8 and text.isdigit():

            return dt.datetime.strptime(
                text, "%Y%m%d"
            ).date()

        if abs(number) > 1e17:
            number /= 1e9

        elif abs(number) > 1e14:
            number /= 1e6

        elif abs(number) > 1e11:
            number /= 1e3

        return dt.datetime.fromtimestamp(
            number,
            dt.timezone.utc
        ).astimezone(IRAN).date()

    except (ValueError, OverflowError, OSError):

        parsed = dt.datetime.fromisoformat(
            text.replace("Z", "+00:00")
        )

        if parsed.tzinfo is not None:

            parsed = parsed.astimezone(IRAN)

        return parsed.date()


def momentum(values, length):

    if len(values) <= length:
        return None

    return 100 * (
        values[-1] / values[-length - 1] - 1
    )


def drawdown(values):

    peak = values[0]
    worst = 0.0

    for value in values:

        peak = max(peak, value)

        worst = min(
            worst,
            value / peak - 1
        )

    return 100 * worst


def validate(rows):

    records = []
    dates = set()

    today = dt.datetime.now(IRAN).date()

    for row in rows:

        date = parse_date(row["candle_time"])

        if date > today:
            raise ValueError("FUTURE_CANDLE")

        if date in dates:
            raise ValueError("DUPLICATE_TRADING_DATE")

        dates.add(date)

        o, h, l, c, v = [
            float(row[k])
            for k in [
                "open", "high", "low", "close", "volume"
            ]
        ]

        if not all(
            math.isfinite(x)
            for x in [o, h, l, c, v]
        ):

            raise ValueError("NON_FINITE_VALUE")

        if min(o, h, l, c) <= 0 or v < 0:
            raise ValueError("INVALID_OHLCV")

        tolerance = max(o, h, l, c) * 1e-8

        if (
            h + tolerance < max(o, c, l)
            or l - tolerance > min(o, c, h)
        ):

            raise ValueError("INVALID_OHLC_GEOMETRY")

        records.append(
            (date.isoformat(), o, h, l, c, v)
        )

    records.sort(key=lambda x: x[0])

    if len(records) < MIN_HISTORY:
        raise ValueError("INSUFFICIENT_HISTORY")

    return records



def return_statistics(records):

    prices = [
        r[4]
        for r in records
        if r[5] > 0
    ]

    returns = [
        (b / a - 1) * 100
        for a, b in zip(prices, prices[1:])
    ]

    def longest_streak(values, positive):

        best = current = 0

        for value in values:

            matches = (
                value > 0 if positive
                else value < 0
            )

            current = current + 1 if matches else 0
            best = max(best, current)

        return best

    def summarize(window=None):

        if window is not None and len(returns) < window:

            return {
                "status": "INSUFFICIENT_HISTORY",
                "required_returns": window,
                "available_returns": len(returns)
            }

        values = (
            returns if window is None
            else returns[-window:]
        )

        count = len(values)

        if not count:

            return {
                "status": "INSUFFICIENT_HISTORY",
                "observations": 0
            }

        closes = prices[-count - 1:]

        positive = [x for x in values if x > 0]
        negative = [x for x in values if x < 0]
        flat = count - len(positive) - len(negative)

        positive_sum = sum(positive)
        negative_sum = abs(sum(negative))

        return {
            "status": "VALID",
            "observations": count,
            "positive_days": len(positive),
            "negative_days": len(negative),
            "flat_days": flat,
            "positive_percent": round(
                100 * len(positive) / count, 6
            ),
            "negative_percent": round(
                100 * len(negative) / count, 6
            ),
            "flat_percent": round(
                100 * flat / count, 6
            ),
            "cumulative_return_percent": round(
                (closes[-1] / closes[0] - 1) * 100, 6
            ),
            "average_daily_return_percent": round(
                statistics.mean(values), 6
            ),
            "average_positive_return_percent": (
                round(statistics.mean(positive), 6)
                if positive else None
            ),
            "average_negative_return_percent": (
                round(statistics.mean(negative), 6)
                if negative else None
            ),
            "daily_profit_factor": (
                round(positive_sum / negative_sum, 6)
                if negative_sum else None
            ),
            "maximum_drawdown_percent": round(
                drawdown(closes), 6
            ),
            "longest_positive_streak": longest_streak(
                values, True
            ),
            "longest_negative_streak": longest_streak(
                values, False
            ),
            "positive_days_above_50_percent": (
                len(positive) * 2 > count
            )
        }

    result = {
        "basis": "ADJUSTED_CLOSE_TO_CLOSE",
        "scope": "ALL_STORED_VALID_HISTORY",
        "zero_volume_excluded": True,
        "flat_returns_in_denominator": True,
        "available_candles": len(prices),
        "available_returns": len(returns),
        "windows": {
            "all": summarize()
        }
    }

    for window in (1, 3, 5, 10, 30, 90, 240):

        result["windows"][str(window)] = summarize(
            window
        )

    return result


def calculate(records):

    c = [r[4] for r in records]
    v = [r[5] for r in records]

    e12 = ema(c, 12)
    e26 = ema(c, 26)

    macd_series = [
        a - b
        for a, b in zip(
            e12[-len(e26):],
            e26
        )
    ]

    signal_series = ema(
        macd_series, 9
    )

    macd = (
        macd_series[-1]
        if macd_series else None
    )

    signal = (
        signal_series[-1]
        if signal_series else None
    )

    sma20 = average(c, 20)
    sma50 = average(c, 50)
    sma200 = average(c, 200)

    std20 = statistics.pstdev(
        c[-20:]
    )

    true_ranges = []

    for i in range(1, len(records)):

        high = records[i][2]
        low = records[i][3]
        previous_close = records[i - 1][4]

        true_ranges.append(max(
            high - low,
            abs(high - previous_close),
            abs(low - previous_close)
        ))

    atr = wilder(
        true_ranges, 14
    )

    daily_returns = [
        b / a - 1
        for a, b in zip(c, c[1:])
    ]

    daily_volatility = (
        statistics.stdev(daily_returns[-20:])
        * 100
    )

    base_volume = average(
        v[:-1], 20
    )

    volume_ratio = (
        v[-1] / base_volume
        if base_volume and base_volume > 0
        else None
    )

    if c[-1] > sma20 > sma50:

        trend = "UPTREND"

    elif c[-1] < sma20 < sma50:

        trend = "DOWNTREND"

    else:

        trend = "MIXED"

    return {
        "last_close": c[-1],
        "return_statistics": return_statistics(records),
        "sma20": sma20,
        "sma50": sma50,
        "sma200": sma200,
        "ema12": e12[-1] if e12 else None,
        "ema26": e26[-1] if e26 else None,
        "rsi14": rsi(c),
        "macd": macd,
        "macd_signal": signal,
        "macd_histogram": (
            macd - signal
            if macd is not None and signal is not None
            else None
        ),
        "atr14": atr,
        "atr_percent": (
            100 * atr / c[-1]
            if atr is not None else None
        ),
        "momentum20_percent": momentum(c, 20),
        "momentum50_percent": momentum(c, 50),
        "bollinger_middle": sma20,
        "bollinger_upper": sma20 + 2 * std20,
        "bollinger_lower": sma20 - 2 * std20,
        "volatility20_daily_percent": daily_volatility,
        "volatility20_annualized_percent": (
            daily_volatility * math.sqrt(252)
        ),
        "maximum_drawdown252_percent": drawdown(
            c[-252:]
        ),
        "drawdown_window_candles": min(
            252, len(c)
        ),
        "volume_ratio": volume_ratio,
        "trend": trend
    }


def candle_age(last_date):

    return (
        dt.datetime.now(IRAN).date()
        - dt.date.fromisoformat(last_date)
    ).days


def analyze(row, candles, old):

    isin = row["isin"]

    base = {
        "isin": isin,
        "symbol": row["symbol"],
        "asset_group": row["asset_group"],
        "standard_available": bool(
            row["standard_available"]
        ),
        "analysis_type": "HISTORICAL_TECHNICAL",
        "fundamental_analysis": "NOT_PERFORMED",
        "live_quote_verified": False,
        "trading_eligible": False,
        "ranking_eligible": False,
        "freshness_basis": "CALENDAR_AGE_ONLY",
        "engine_version": VERSION
    }

    try:

        records = validate(candles)

        fingerprint = hashlib.sha256(
            encode(records).encode()
        ).hexdigest()

        last_date = records[-1][0]

        cached = False

        if (
            old
            and old["status"] == "VALID"
            and old["fingerprint"] == fingerprint
        ):

            previous = json.loads(
                old["payload_json"]
            )

            if (
                previous.get("engine_version")
                == VERSION
                and isinstance(
                    previous.get("indicators"), dict
                )
            ):

                indicators = previous["indicators"]
                calculated_at = old["calculated_at"]
                cached = True

        if not cached:

            indicators = calculate(records)
            calculated_at = utc_now()

        age = candle_age(last_date)

        result = {
            **base,
            "status": "VALID",
            "candle_count": len(records),
            "last_candle_date": last_date,
            "candle_age_days": age,
            "history_freshness": (
                "RECENT_BY_CALENDAR"
                if age <= FRESHNESS_DAYS
                else "STALE_BY_CALENDAR"
            ),
            "indicators": indicators,
            "calculated_at": calculated_at,
            "observed_at": utc_now()
        }

        return result, fingerprint, cached

    except (
        ValueError, TypeError,
        OverflowError, ArithmeticError
    ) as exc:

        reason = str(exc)

        if not (
            reason.isascii()
            and reason.replace("_", "").isalnum()
            and len(reason) <= 80
        ):

            reason = type(exc).__name__

        result = {
            **base,
            "status": "INVALID",
            "reason": reason,
            "candle_count": len(candles),
            "last_candle_date": None,
            "calculated_at": utc_now(),
            "observed_at": utc_now()
        }

        return result, None, False


def self_test():

    assert rsi([100.0] * 60) == 50.0

    assert rsi(
        [float(x) for x in range(1, 61)]
    ) == 100.0

    assert rsi(
        [float(x) for x in range(60, 0, -1)]
    ) == 0.0

    assert abs(
        drawdown([100, 120, 90]) + 25
    ) < 1e-8

    assert average(
        [1.0, 2.0, 3.0], 4
    ) is None

    print("INDICATOR_SELF_TEST: PASS")


def main():

    started = time.monotonic()

    lock_path = STATE / "engine.lock"

    with open(lock_path, "a") as lock:

        try:

            fcntl.flock(
                lock,
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )

        except BlockingIOError:

            print("RESEARCH_ENGINE: BUSY")
            return

        self_test()

        src = source_db()
        dst = research_db()

        try:

            inventory = src.execute("""
                SELECT
                    u.isin,
                    u.symbol,
                    u.asset_group,
                    CASE
                        WHEN s.isin IS NULL THEN 0
                        ELSE 1
                    END AS standard_available
                FROM market_universe u
                JOIN (
                    SELECT isin
                    FROM daily_candles
                    WHERE adjusted = 1
                    GROUP BY isin
                    HAVING COUNT(*) >= ?
                ) h ON h.isin = u.isin
                LEFT JOIN global_symbol_analysis s
                ON s.isin = u.isin
                ORDER BY u.isin
            """, (MIN_HISTORY,)).fetchall()

            universe = src.execute("""
                SELECT COUNT(*)
                FROM market_universe
            """).fetchone()[0]

            standard_count = src.execute("""
                SELECT COUNT(*)
                FROM market_universe u
                JOIN global_symbol_analysis s
                ON s.isin = u.isin
            """).fetchone()[0]

            if universe <= 0:

                raise RuntimeError(
                    "EMPTY_MARKET_UNIVERSE"
                )

            if not inventory:

                raise RuntimeError(
                    "EMPTY_HISTORY_INVENTORY"
                )

            previous = {
                row["isin"]: row
                for row in dst.execute("""
                    SELECT *
                    FROM historical_analysis
                """)
            }

            output = []

            cached_count = 0
            valid_count = 0
            gap_count = 0
            overlap_count = 0
            invalid_count = 0
            stale_count = 0

            print(
                "ELIGIBLE_SYMBOLS:",
                len(inventory),
                flush=True
            )

            for position, row in enumerate(
                inventory, 1
            ):

                candles = src.execute("""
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
                """, (
                    row["isin"],
                )).fetchall()

                result, fingerprint, cached = analyze(
                    row,
                    candles,
                    previous.get(row["isin"])
                )

                if cached:
                    cached_count += 1

                if result["status"] == "VALID":

                    valid_count += 1

                    if row["standard_available"]:
                        overlap_count += 1
                    else:
                        gap_count += 1

                    if (
                        result["history_freshness"]
                        == "STALE_BY_CALENDAR"
                    ):

                        stale_count += 1

                else:

                    invalid_count += 1

                output.append((
                    result["isin"],
                    result["symbol"],
                    result["asset_group"],
                    int(result["standard_available"]),
                    result["status"],
                    result["candle_count"],
                    result["last_candle_date"],
                    fingerprint,
                    result["calculated_at"],
                    encode(result)
                ))

                if position % 100 == 0:

                    print(
                        "RESEARCH_PROGRESS:",
                        position,
                        "/",
                        len(inventory),
                        flush=True
                    )

            combined = (
                standard_count + gap_count
            )

            summary = {
                "status": "SUCCESS",
                "version": VERSION,
                "generated_at": utc_now(),
                "universe_symbols": universe,
                "eligible_history_symbols": len(inventory),
                "historical_analyzed": valid_count,
                "historical_invalid": invalid_count,
                "historical_without_standard": gap_count,
                "historical_standard_overlap": overlap_count,
                "historical_stale": stale_count,
                "cached_analyses": cached_count,
                "recalculated_analyses": (
                    valid_count - cached_count
                ),
                "standard_analyzed": standard_count,
                "combined_unique_research_coverage": combined,
                "combined_coverage_percent": round(
                    combined / universe * 100, 2
                ),
                "duration_seconds": round(
                    time.monotonic() - started, 2
                ),
                "source_database_mode": "READ_ONLY",
                "external_api_requests": 0,
                "trading_rankings_modified": False,
                "snapshot_scope": "PER_SYMBOL_READ",
                "limitations": [
                    "History freshness uses calendar age",
                    "Live market quotes not verified",
                    "Fundamental analysis not performed",
                    "Historical results are not trade signals",
                    "Scanner may update during research",
                    "Coverage is not trading eligibility"
                ]
            }

            # Publish a complete result atomically.
            # Only the independent research DB is written.

            with dst:

                dst.execute(
                    "DELETE FROM historical_analysis"
                )

                dst.executemany("""
                    INSERT INTO historical_analysis
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, output)

                dst.execute("""
                    INSERT INTO research_meta(key, value)
                    VALUES ('summary', ?)
                    ON CONFLICT(key) DO UPDATE
                    SET value = excluded.value
                """, (encode(summary),))

            print(
                json.dumps(
                    summary,
                    ensure_ascii=False,
                    indent=2
                ),
                flush=True
            )

        finally:

            src.close()
            dst.close()


if __name__ == "__main__":
    main()
