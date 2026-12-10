import os
import json
import math
import statistics
import tempfile

from pathlib import Path
from datetime import datetime, timezone
from collections import Counter
from contextlib import closing

from market_trade_levels import (
    HORIZONS,
    load_candles,
    calculate_levels
)

from market_storage import connect

os.umask(0o077)

HOME = Path.home()

REPORT = HOME / "market/market-scan.json"

OUTPUT = HOME / "market/backtest-report.json"

RUN_ID = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

HOLDING_SESSIONS = {
    "short": 5,
    "swing": 20,
    "medium": 60,
    "long": 240
}

ENTRY_WAIT_SESSIONS = {
    "short": 3,
    "swing": 5,
    "medium": 10,
    "long": 20
}

# Illustrative assumptions, not official fees.
BUY_COST_RATE = 0.005
SELL_COST_RATE = 0.010
SLIPPAGE_RATE = 0.002

INITIAL_CAPITAL = 100.0

SCHEMA = """
CREATE TABLE IF NOT EXISTS market_backtest_runs (
    run_id TEXT NOT NULL,
    horizon TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (run_id, horizon)
);

CREATE TABLE IF NOT EXISTS market_backtest_trades (
    run_id TEXT NOT NULL,
    isin TEXT NOT NULL,
    horizon TEXT NOT NULL,
    entry_time INTEGER NOT NULL,
    exit_time INTEGER NOT NULL,
    return_percent REAL NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (
        run_id,
        isin,
        horizon,
        entry_time
    )
);
"""


def database():

    conn = connect()
    conn.executescript(SCHEMA)

    return conn


def calculate_return(entry, exit_price):

    effective_entry = (
        entry
        * (1 + SLIPPAGE_RATE)
        * (1 + BUY_COST_RATE)
    )

    effective_exit = (
        exit_price
        * (1 - SLIPPAGE_RATE)
        * (1 - SELL_COST_RATE)
    )

    return (
        effective_exit / effective_entry - 1
    ) * 100


def simulate_symbol(
    isin,
    candles,
    horizon
):

    settings = HORIZONS[horizon]

    minimum_history = max(
        60,
        settings["lookback"]
    )

    holding = HOLDING_SESSIONS[horizon]

    entry_wait = ENTRY_WAIT_SESSIONS[horizon]

    trades = []
    statuses = Counter()

    cursor = minimum_history - 1

    while cursor < len(candles) - 1:

        # No future candles enter the signal.
        history = candles[:cursor + 1]

        signal = history[-1]

        from zoneinfo import ZoneInfo

        trade_date = datetime.fromtimestamp(
            signal["time"],
            ZoneInfo("Asia/Tehran")
        ).date().isoformat()

        setup = calculate_levels(
            history,
            signal["close"],
            trade_date,
            horizon
        )

        status = setup["status"]

        statuses[status] += 1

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

            cursor += 1
            continue

        # Entry is never allowed on the
        # candle which generated the signal.

        entry_index = None
        entry_price = None

        deadline = min(
            len(candles) - 1,
            cursor + entry_wait
        )

        for index in range(
            cursor + 1,
            deadline + 1
        ):

            candle = candles[index]

            if candle["open"] <= stop:

                statuses[
                    "ENTRY_INVALIDATED"
                ] += 1

                break

            if (
                candle["low"] <= high
                and candle["high"] >= low
                and candle["volume"] > 0
            ):

                entry_index = index

                # Conservative entry at the
                # upper boundary of the zone.

                entry_price = float(high)

                break

        if entry_index is None:

            statuses[
                "ENTRY_NOT_FILLED"
            ] += 1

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
            min(
                final_index,
                len(candles) - 1
            ) + 1
        ):

            candle = candles[index]

            if candle["volume"] <= 0:
                continue

            # Assume stop occurs first if both
            # stop and target touch in one bar.

            if index == entry_index:

                if candle["low"] <= stop:

                    exit_index = index
                    exit_price = float(stop)
                    exit_reason = (
                        "ENTRY_BAR_STOP"
                    )

                    break

                # Do not credit a same-bar
                # target with unknown ordering.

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

            statuses[
                "UNRESOLVED_TRADE"
            ] += 1

            # Do not treat unfinished trades
            # as closed winners or losers.

            break

        result = calculate_return(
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
            "return_percent": round(
                result, 6
            ),
            "holding_sessions": (
                exit_index - entry_index + 1
            ),
            "exit_reason": exit_reason
        })

        # No overlapping trades for the
        # same symbol and horizon.

        cursor = exit_index + 1

    return trades, dict(statuses)


def summarize(trades):

    returns = [
        item["return_percent"]
        for item in trades
    ]

    wins = [
        value
        for value in returns
        if value > 0
    ]

    losses = [
        value
        for value in returns
        if value < 0
    ]

    total = len(returns)

    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))

    return {
        "trades": total,
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "break_even_trades": (
            total - len(wins) - len(losses)
        ),
        "win_rate_percent": (
            round(
                len(wins) / total * 100,
                4
            )
            if total else None
        ),
        "average_trade_return_percent": (
            round(statistics.mean(returns), 6)
            if returns else None
        ),
        "median_trade_return_percent": (
            round(statistics.median(returns), 6)
            if returns else None
        ),
        "average_winner_percent": (
            round(statistics.mean(wins), 6)
            if wins else None
        ),
        "average_loser_percent": (
            round(statistics.mean(losses), 6)
            if losses else None
        ),
        "profit_factor": (
            round(
                gross_profit / gross_loss,
                6
            )
            if gross_loss > 0 else None
        ),
        "best_trade_percent": (
            max(returns)
            if returns else None
        ),
        "worst_trade_percent": (
            min(returns)
            if returns else None
        ),
        "average_holding_sessions": (
            round(
                statistics.mean(
                    item["holding_sessions"]
                    for item in trades
                ),
                2
            )
            if trades else None
        ),
        "exit_reasons": dict(
            Counter(
                item["exit_reason"]
                for item in trades
            )
        )
    }


def write_json(path, data):

    fd, temporary = tempfile.mkstemp(
        prefix=".backtest-",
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

    print("========== BACKTEST INITIALIZATION ==========")

    report = json.loads(
        REPORT.read_text(encoding="utf-8")
    )

    symbols = {
        item["isin"]: item["symbol"]
        for item in report["details"]
    }

    print("SOURCE_MARKET_RUN:", report["run_id"])
    print("BACKTEST_SYMBOLS:", len(symbols))
    print("HORIZONS:", len(HORIZONS))
    print("RUN_ID:", RUN_ID)

    all_trades = {
        horizon: []
        for horizon in HORIZONS
    }

    all_statuses = {
        horizon: Counter()
        for horizon in HORIZONS
    }

    analyzed = Counter()
    skipped = Counter()

    symbol_results = {}

    with closing(database()) as conn:

        for isin, symbol in symbols.items():

            try:

                candles = load_candles(
                    conn,
                    isin
                )

            except (
                ValueError,
                TypeError,
                OverflowError
            ):

                skipped[
                    "INVALID_SOURCE_DATA"
                ] += 1

                continue

            symbol_results[isin] = {
                "symbol": symbol,
                "candles": len(candles),
                "horizons": {}
            }

            for horizon in HORIZONS:

                trades, statuses = (
                    simulate_symbol(
                        isin,
                        candles,
                        horizon
                    )
                )

                all_trades[
                    horizon
                ].extend(trades)

                all_statuses[
                    horizon
                ].update(statuses)

                if statuses:
                    analyzed[horizon] += 1

                symbol_results[isin][
                    "horizons"
                ][horizon] = summarize(trades)

            print(
                "BACKTEST_SYMBOL:",
                symbol,
                "| CANDLES:",
                len(candles),
                flush=True
            )

        generated_at = datetime.now(
            timezone.utc
        ).isoformat()

        results = {}

        with conn:

            for horizon, trades in (
                all_trades.items()
            ):

                summary = summarize(trades)

                summary["symbols_evaluated"] = (
                    analyzed[horizon]
                )

                summary["signal_statuses"] = (
                    dict(
                        all_statuses[horizon]
                    )
                )

                summary["holding_limit"] = (
                    HOLDING_SESSIONS[horizon]
                )

                summary["sample_quality"] = (
                    "LIMITED_SAMPLE"
                    if len(trades) < 30
                    else "EXPLORATORY_SAMPLE"
                )

                results[horizon] = summary

                conn.execute(
                    """
                    INSERT INTO
                    market_backtest_runs (
                        run_id,
                        horizon,
                        generated_at,
                        payload_json
                    )
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        RUN_ID,
                        horizon,
                        generated_at,
                        json.dumps(
                            summary,
                            ensure_ascii=False,
                            allow_nan=False
                        )
                    )
                )

                for item in trades:

                    conn.execute(
                        """
                        INSERT INTO
                        market_backtest_trades (
                            run_id,
                            isin,
                            horizon,
                            entry_time,
                            exit_time,
                            return_percent,
                            payload_json
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            RUN_ID,
                            item["isin"],
                            horizon,
                            item["entry_time"],
                            item["exit_time"],
                            item["return_percent"],
                            json.dumps(
                                item,
                                ensure_ascii=False,
                                allow_nan=False
                            )
                        )
                    )

        output = {
            "run_id": RUN_ID,
            "generated_at": generated_at,
            "source_market_run": report["run_id"],
            "mode": "EXPLORATORY_BACKTEST",
            "model": "PIVOT_ATR_V1",
            "currency": "IRR",
            "symbols": len(symbols),
            "skipped": dict(skipped),
            "assumptions": {
                "buy_cost_rate": BUY_COST_RATE,
                "sell_cost_rate": SELL_COST_RATE,
                "slippage_per_side": SLIPPAGE_RATE,
                "next_bar_entry": True,
                "same_bar_stop_first": True,
                "same_bar_target_credited": False,
                "per_symbol_overlapping_trades": False
            },
            "limitations": [
                "Current scanner universe selected retrospectively",
                "Survivorship and selection bias possible",
                "Adjusted prices are not executable quotes",
                "Latest historical candle may be incomplete",
                "No historical order book or queue data",
                "Execution is simulated, not guaranteed",
                "No portfolio capital allocation",
                "No historical NAV or money flow scoring",
                "No independent out-of-sample validation",
                "No validation of the full ranking algorithm",
                "Fees and slippage are illustrative assumptions",
                "Unresolved trades excluded from closed returns",
                "Maximum 300 candles per symbol in current loader"
            ],
            "results": results,
            "symbol_results": symbol_results
        }

        write_json(
            OUTPUT,
            output
        )

        print(
            "\n========== BACKTEST RESULTS =========="
        )

        for horizon, summary in (
            results.items()
        ):

            print(
                horizon.upper(),
                json.dumps(
                    summary,
                    ensure_ascii=False
                )
            )

        print(
            "\n========== DATABASE STATUS =========="
        )

        print(
            "BACKTEST_RUN_RECORDS:",
            conn.execute(
                """
                SELECT COUNT(*)
                FROM market_backtest_runs
                """
            ).fetchone()[0]
        )

        print(
            "BACKTEST_TRADE_RECORDS:",
            conn.execute(
                """
                SELECT COUNT(*)
                FROM market_backtest_trades
                """
            ).fetchone()[0]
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
        print("STATUS: BACKTEST_COMPLETED")


if __name__ == "__main__":
    main()

