import os
import json
import math
import statistics
import tempfile

from pathlib import Path
from datetime import datetime, timezone
from collections import Counter, defaultdict
from contextlib import closing
from zoneinfo import ZoneInfo

from market_storage import connect

from market_trade_levels import (
    HORIZONS,
    calculate_levels
)

from market_backtest import (
    HOLDING_SESSIONS,
    ENTRY_WAIT_SESSIONS,
    summarize
)

os.umask(0o077)

HOME = Path.home()

REPORT = HOME / "market/market-scan.json"

OUTPUT = HOME / "market/backtest-v2-report.json"

TEHRAN = ZoneInfo("Asia/Tehran")

RUN_ID = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

COST_SCENARIOS = {
    "LOW_COST": (0.002, 0.003, 0.001),
    "BASE_COST": (0.005, 0.010, 0.002),
    "HIGH_COST": (0.008, 0.015, 0.005)
}

TRAIN_FRACTION = 0.70

SCHEMA = """
CREATE TABLE IF NOT EXISTS backtest_v2_runs (
    run_id TEXT PRIMARY KEY,
    generated_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS backtest_v2_trades (
    run_id TEXT NOT NULL,
    isin TEXT NOT NULL,
    horizon TEXT NOT NULL,
    period TEXT NOT NULL,
    entry_time INTEGER NOT NULL,
    exit_time INTEGER NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (
        run_id,
        isin,
        horizon,
        period,
        entry_time
    )
);
"""


def database():

    conn = connect()
    conn.executescript(SCHEMA)

    return conn


def load_all_candles(conn, isin):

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
        ORDER BY candle_time
        """,
        (isin,)
    ).fetchall()

    candles = []
    previous_time = None
    previous_date = None

    for row in rows:

        t, o, h, l, c, v = row

        t = int(t)

        if (
            previous_time is not None
            and t <= previous_time
        ):

            raise ValueError(
                "NON_ASCENDING_TIMESTAMP"
            )

        values = [
            float(x)
            for x in (o, h, l, c, v)
        ]

        if not all(
            math.isfinite(x)
            for x in values
        ):

            raise ValueError(
                "NON_FINITE_CANDLE"
            )

        o, h, l, c, v = values

        if (
            min(o, h, l, c) <= 0
            or v < 0
            or h < max(o, l, c)
            or l > min(o, h, c)
        ):

            raise ValueError(
                "INVALID_OHLCV"
            )

        date = datetime.fromtimestamp(
            t,
            TEHRAN
        ).date()

        if (
            previous_date is not None
            and date <= previous_date
        ):

            raise ValueError(
                "DUPLICATE_TRADING_DATE"
            )

        candles.append({
            "time": t,
            "open": o,
            "high": h,
            "low": l,
            "close": c,
            "volume": v
        })

        previous_time = t
        previous_date = date

    # Conservatively exclude the newest candle.
    if candles:
        candles.pop()

    return candles


def returns_for_costs(entry, exit_price):

    result = {}

    for name, rates in COST_SCENARIOS.items():

        buy_cost, sell_cost, slippage = rates

        effective_entry = (
            entry
            * (1 + slippage)
            * (1 + buy_cost)
        )

        effective_exit = (
            exit_price
            * (1 - slippage)
            * (1 - sell_cost)
        )

        result[name] = round(
            (
                effective_exit
                / effective_entry
                - 1
            ) * 100,
            6
        )

    return result


def simulate(
    isin,
    candles,
    horizon,
    start_time,
    end_time
):

    settings = HORIZONS[horizon]

    minimum = max(
        60,
        settings["lookback"]
    )

    holding = HOLDING_SESSIONS[horizon]

    wait = ENTRY_WAIT_SESSIONS[horizon]

    trades = []
    counters = Counter()

    cursor = minimum - 1

    last_index = len(candles) - 1

    while (
        last_index >= 0
        and candles[last_index]["time"] >= end_time
    ):

        last_index -= 1

    while cursor < last_index:

        signal = candles[cursor]

        if signal["time"] < start_time:

            cursor += 1
            continue

        # Use only data available on signal date.

        history = candles[:cursor + 1]

        signal_date = datetime.fromtimestamp(
            signal["time"],
            TEHRAN
        ).date().isoformat()

        setup = calculate_levels(
            history,
            signal["close"],
            signal_date,
            horizon
        )

        status = setup["status"]

        counters[status] += 1

        if status not in (
            "RESEARCH_SETUP",
            "WAIT_FOR_ENTRY_ZONE"
        ):

            cursor += 1
            continue

        low = setup["entry_low_irr"]
        high = setup["entry_high_irr"]
        stop = setup["stop_loss_irr"]
        target = setup["target_1_irr"]

        if not (
            0 < stop < low <= high < target
        ):

            counters["INVALID_SETUP"] += 1

            cursor += 1
            continue

        entry_index = None
        entry_price = None

        deadline = min(
            cursor + wait,
            last_index
        )

        for index in range(
            cursor + 1,
            deadline + 1
        ):

            candle = candles[index]

            if candle["open"] <= stop:

                counters["ENTRY_INVALIDATED"] += 1

                break

            if candle["volume"] <= 0:
                continue

            overlap_low = max(
                low,
                candle["low"]
            )

            overlap_high = min(
                high,
                candle["high"]
            )

            if overlap_low <= overlap_high:

                entry_index = index

                # Worst available price within
                # actual candle/entry-zone overlap.

                entry_price = overlap_high

                break

        if entry_index is None:

            counters["ENTRY_NOT_FILLED"] += 1

            cursor = deadline + 1
            continue

        exit_index = None
        exit_price = None
        exit_reason = None

        final_index = (
            entry_index + holding - 1
        )

        for index in range(
            entry_index,
            min(final_index, last_index) + 1
        ):

            candle = candles[index]

            if candle["volume"] <= 0:
                continue

            if index == entry_index:

                if candle["low"] <= stop:

                    exit_index = index
                    exit_price = float(stop)
                    exit_reason = "ENTRY_BAR_STOP"
                    break

                continue

            if candle["open"] <= stop:

                exit_index = index
                exit_price = candle["open"]
                exit_reason = "GAP_STOP"
                break

            if candle["low"] <= stop:

                exit_index = index
                exit_price = float(stop)
                exit_reason = "STOP_LOSS"
                break

            if candle["high"] >= target:

                exit_index = index
                exit_price = float(target)
                exit_reason = "TARGET_REACHED"
                break

            if index == final_index:

                exit_index = index
                exit_price = candle["close"]
                exit_reason = "TIME_EXIT"
                break

        if exit_index is None:

            counters["UNRESOLVED_TRADE"] += 1

            break

        assert (
            candles[entry_index]["low"]
            <= entry_price
            <= candles[entry_index]["high"]
        )

        costs = returns_for_costs(
            entry_price,
            exit_price
        )

        trades.append({
            "isin": isin,
            "horizon": horizon,
            "signal_time": signal["time"],
            "entry_time": candles[
                entry_index
            ]["time"],
            "exit_time": candles[
                exit_index
            ]["time"],
            "entry_price_irr": entry_price,
            "exit_price_irr": exit_price,
            "stop_irr": stop,
            "target_irr": target,
            "return_percent": costs["BASE_COST"],
            "cost_scenarios": costs,
            "holding_sessions": (
                exit_index - entry_index + 1
            ),
            "exit_reason": exit_reason
        })

        cursor = exit_index + 1

    return trades, counters


def summarize_scenarios(trades):

    result = {}

    for scenario in COST_SCENARIOS:

        selected = [
            {
                **item,
                "return_percent": (
                    item["cost_scenarios"][scenario]
                )
            }
            for item in trades
        ]

        result[scenario] = summarize(
            selected
        )

    return result


def atomic_json(path, data):

    fd, temporary = tempfile.mkstemp(
        prefix=".backtest-v2-",
        dir=path.parent
    )

    try:

        with os.fdopen(
            fd,
            "w",
            encoding="utf-8"
        ) as stream:

            json.dump(
                data,
                stream,
                ensure_ascii=False,
                indent=2,
                allow_nan=False
            )

            stream.flush()
            os.fsync(stream.fileno())

        os.chmod(temporary, 0o600)

        os.replace(temporary, path)

    finally:

        if os.path.exists(temporary):

            os.unlink(temporary)


def main():

    report = json.loads(
        REPORT.read_text(
            encoding="utf-8"
        )
    )

    symbols = {
        item["isin"]: {
            "symbol": item["symbol"],
            "group": item.get(
                "group",
                "UNKNOWN"
            )
        }
        for item in report["details"]
    }

    datasets = {}
    skipped = {}

    print(
        "SOURCE_MARKET_RUN:",
        report["run_id"]
    )

    with closing(database()) as conn:

        for isin, metadata in symbols.items():

            try:

                candles = load_all_candles(
                    conn,
                    isin
                )

                if len(candles) < 60:

                    skipped[isin] = (
                        "INSUFFICIENT_HISTORY"
                    )

                    continue

                datasets[isin] = candles

                print(
                    "HISTORY:",
                    metadata["symbol"],
                    "| GROUP:",
                    metadata["group"],
                    "| CANDLES:",
                    len(candles),
                    flush=True
                )

            except (
                ValueError,
                TypeError,
                OverflowError
            ) as exc:

                skipped[isin] = str(exc)

        timestamps = sorted({
            candle["time"]
            for candles in datasets.values()
            for candle in candles
        })

        if len(timestamps) < 100:

            raise RuntimeError(
                "INSUFFICIENT_MARKET_HISTORY"
            )

        split_index = int(
            len(timestamps) * TRAIN_FRACTION
        )

        cutoff = timestamps[split_index]

        periods = {
            "DEVELOPMENT": (
                timestamps[0],
                cutoff
            ),
            "HOLDOUT": (
                cutoff,
                timestamps[-1] + 1
            )
        }

        print(
            "GLOBAL_SPLIT_DATE:",
            datetime.fromtimestamp(
                cutoff,
                TEHRAN
            ).date()
        )

        print(
            "AVAILABLE_CANDLES:",
            sum(
                len(candles)
                for candles in datasets.values()
            )
        )

        grouped_trades = defaultdict(list)

        grouped_statuses = defaultdict(Counter)

        all_trades = []

        for isin, candles in datasets.items():

            metadata = symbols[isin]

            group = metadata["group"]

            for horizon in HORIZONS:

                for period, boundaries in (
                    periods.items()
                ):

                    trades, statuses = simulate(
                        isin,
                        candles,
                        horizon,
                        *boundaries
                    )

                    for trade in trades:

                        trade["period"] = period
                        trade["symbol"] = metadata[
                            "symbol"
                        ]
                        trade["group"] = group

                    all_trades.extend(trades)

                    for bucket in (
                        "ALL",
                        group
                    ):

                        key = (
                            horizon,
                            period,
                            bucket
                        )

                        grouped_trades[key].extend(
                            trades
                        )

                        grouped_statuses[key].update(
                            statuses
                        )

            print(
                "EVALUATED:",
                metadata["symbol"],
                flush=True
            )

        results = {}

        for horizon in HORIZONS:

            results[horizon] = {}

            for period in periods:

                key = (
                    horizon,
                    period,
                    "ALL"
                )

                trades = grouped_trades[key]

                summary = summarize_scenarios(
                    trades
                )

                groups = {}

                for group in sorted({
                    item["group"]
                    for item in symbols.values()
                }):

                    group_key = (
                        horizon,
                        period,
                        group
                    )

                    groups[group] = {
                        "results": (
                            summarize_scenarios(
                                grouped_trades[group_key]
                            )
                        ),
                        "signal_statuses": dict(
                            grouped_statuses[group_key]
                        )
                    }

                results[horizon][period] = {
                    "results": summary,
                    "groups": groups,
                    "signal_statuses": dict(
                        grouped_statuses[key]
                    ),
                    "sample_quality": (
                        "LIMITED_SAMPLE"
                        if len(trades) < 30
                        else "EXPLORATORY_SAMPLE"
                    )
                }

        generated_at = datetime.now(
            timezone.utc
        ).isoformat()

        output = {
            "run_id": RUN_ID,
            "generated_at": generated_at,
            "source_market_run": report["run_id"],
            "mode": "EXPLORATORY_TEMPORAL_SPLIT",
            "model": "PIVOT_ATR_V1",
            "development_fraction": TRAIN_FRACTION,
            "split_timestamp": cutoff,
            "split_date": datetime.fromtimestamp(
                cutoff,
                TEHRAN
            ).date().isoformat(),
            "symbols": len(datasets),
            "total_candles": sum(
                len(candles)
                for candles in datasets.values()
            ),
            "skipped": skipped,
            "cost_scenarios": COST_SCENARIOS,
            "cost_scenario_order": [
                "buy_cost_rate",
                "sell_cost_rate",
                "slippage_per_side"
            ],
            "results": results,
            "limitations": [
                "Universe selected using current market scan",
                "Retrospective selection bias remains",
                "Holdout not independent of prior V1 inspection",
                "No historical market-wide point-in-time universe",
                "No historical order book or queue data",
                "Adjusted prices are not executable quotes",
                "Cost assumptions are illustrative",
                "Unresolved trades excluded from closed returns",
                "No portfolio allocation simulation",
                "No full ranking algorithm validation",
                "No historical NAV or money flow scoring",
                "Long horizon may have insufficient history"
            ]
        }

        with conn:

            conn.execute(
                """
                INSERT INTO backtest_v2_runs (
                    run_id,
                    generated_at,
                    payload_json
                )
                VALUES (?, ?, ?)
                """,
                (
                    RUN_ID,
                    generated_at,
                    json.dumps(
                        output,
                        ensure_ascii=False,
                        allow_nan=False
                    )
                )
            )

            for trade in all_trades:

                conn.execute(
                    """
                    INSERT INTO backtest_v2_trades (
                        run_id,
                        isin,
                        horizon,
                        period,
                        entry_time,
                        exit_time,
                        payload_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        RUN_ID,
                        trade["isin"],
                        trade["horizon"],
                        trade["period"],
                        trade["entry_time"],
                        trade["exit_time"],
                        json.dumps(
                            trade,
                            ensure_ascii=False,
                            allow_nan=False
                        )
                    )
                )

        atomic_json(
            OUTPUT,
            output
        )

        print(
            "\n========== BACKTEST V2 RESULTS =========="
        )

        for horizon, sections in results.items():

            for period, result in sections.items():

                summary = result[
                    "results"
                ]["BASE_COST"]

                print(
                    horizon.upper(),
                    period,
                    json.dumps({
                        "trades": summary["trades"],
                        "win_rate": summary[
                            "win_rate_percent"
                        ],
                        "average_return": summary[
                            "average_trade_return_percent"
                        ],
                        "profit_factor": summary[
                            "profit_factor"
                        ],
                        "sample_quality": result[
                            "sample_quality"
                        ],
                        "unresolved": result[
                            "signal_statuses"
                        ].get(
                            "UNRESOLVED_TRADE",
                            0
                        )
                    })
                )

        print(
            "\n========== HOLDOUT COST SENSITIVITY =========="
        )

        for horizon in HORIZONS:

            for scenario, summary in (
                results[horizon]["HOLDOUT"][
                    "results"
                ].items()
            ):

                print(
                    horizon.upper(),
                    scenario,
                    "| TRADES:",
                    summary["trades"],
                    "| AVG_RETURN:",
                    summary[
                        "average_trade_return_percent"
                    ],
                    "| PROFIT_FACTOR:",
                    summary["profit_factor"]
                )

        print(
            "\n========== HOLDOUT GROUP RESULTS =========="
        )

        for horizon in HORIZONS:

            for group, result in (
                results[horizon]["HOLDOUT"][
                    "groups"
                ].items()
            ):

                summary = result[
                    "results"
                ]["BASE_COST"]

                if summary["trades"] == 0:
                    continue

                print(
                    horizon.upper(),
                    group,
                    "| TRADES:",
                    summary["trades"],
                    "| AVG_RETURN:",
                    summary[
                        "average_trade_return_percent"
                    ],
                    "| WIN_RATE:",
                    summary["win_rate_percent"],
                    "| PROFIT_FACTOR:",
                    summary["profit_factor"]
                )

        print(
            "\n========== DATABASE STATUS =========="
        )

        print(
            "BACKTEST_V2_TRADES:",
            len(all_trades)
        )

        print(
            "DATABASE_INTEGRITY:",
            conn.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]
        )

        print("REPORT:", OUTPUT)
        print("EXTERNAL_REQUESTS: NONE")
        print("SCORING_CHANGES: NONE")
        print("TRADING_ACTIONS: NONE")
        print("STATUS: BACKTEST_V2_COMPLETED")


if __name__ == "__main__":
    main()

