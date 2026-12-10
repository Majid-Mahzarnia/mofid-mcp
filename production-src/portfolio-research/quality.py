import os
import json
import math
import time
import sqlite3
import tempfile
import statistics

from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime, timezone

os.umask(0o027)

VERSION = "11.12.2"

SOURCE = "/home/mofid-agent/database/market.db"
OUTPUT = Path("/var/lib/portfolio-quality/latest.json")

def finite(x):
    return (
        isinstance(x, (int, float))
        and not isinstance(x, bool)
        and math.isfinite(x)
    )

def decode(raw):
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return {}

def count(db, table):
    return db.execute(
        'SELECT COUNT(*) FROM "' + table + '"'
    ).fetchone()[0]

def summarize(values):

    wins = [v for v in values if v > 0]
    losses = [v for v in values if v < 0]

    return {
        "trades": len(values),
        "win_rate_percent": (
            round(100 * len(wins) / len(values), 2)
            if values else None
        ),
        "average_return_percent": (
            round(statistics.mean(values), 4)
            if values else None
        ),
        "median_return_percent": (
            round(statistics.median(values), 4)
            if values else None
        ),
        "profit_factor": (
            round(sum(wins) / abs(sum(losses)), 4)
            if losses else None
        ),
        "worst_trade_percent": min(values) if values else None,
        "sample_quality": (
            "INSUFFICIENT"
            if len(values) < 30
            else "EXPLORATORY"
        )
    }

def backtest(db):

    latest = db.execute("""
        SELECT run_id, generated_at, payload_json
        FROM backtest_v2_runs
        ORDER BY generated_at DESC
        LIMIT 1
    """).fetchone()

    if not latest:
        return {"status": "NO_BACKTEST"}

    run_id, generated, raw = latest
    report = decode(raw)

    groups = defaultdict(list)
    violations = Counter()
    unresolved = 0

    rows = db.execute("""
        SELECT horizon, period, entry_time,
               exit_time, payload_json
        FROM backtest_v2_trades
        WHERE run_id=?
    """, (run_id,)).fetchall()

    cutoff = report.get("split_timestamp")

    for horizon, period, entry, exit_, raw in rows:

        item = decode(raw)
        signal = item.get("signal_time")
        value = item.get("return_percent")

        if not finite(value):
            violations["INVALID_RETURN"] += 1
            continue

        if not finite(signal) or not signal < entry <= exit_:
            violations["INVALID_TIME_SEQUENCE"] += 1
            continue

        if finite(cutoff):

            if period == "DEVELOPMENT" and exit_ >= cutoff:
                violations["DEVELOPMENT_SPLIT_LEAK"] += 1

            if period == "HOLDOUT" and signal < cutoff:
                violations["HOLDOUT_SPLIT_LEAK"] += 1

        groups[(horizon, period)].append(value)

    results = {}

    for (horizon, period), values in sorted(groups.items()):

        results.setdefault(horizon, {})[period] = summarize(values)

    for horizon, periods in report.get("results", {}).items():

        for period, item in periods.items():

            n = item.get(
                "signal_statuses", {}
            ).get("UNRESOLVED_TRADE", 0)

            if isinstance(n, int) and n >= 0:
                unresolved += n

    return {
        "status": "AUDITED_EXPLORATORY",
        "run_id": run_id,
        "generated_at": generated,
        "model": report.get("model"),
        "records": len(rows),
        "time_and_data_violations": dict(violations),
        "unresolved_trades_reported": unresolved,
        "results": results,
        "ranking_validation": False,
        "independent_holdout_verified": False,
        "survivorship_bias_removed": False,
        "portfolio_simulation_verified": False,
        "production_strategy_approved": False
    }

# Illustrative cost assumptions, not official exchange fees.
BUY_FEE = 0.005
SELL_FEE = 0.010
SLIPPAGE = 0.002

def net_risk(entry, stop, target):

    if not all(
        finite(v) for v in (entry, stop, target)
    ):
        return None

    if not 0 < stop < entry < target:
        return None

    entry_cost = entry * (1 + BUY_FEE) * (1 + SLIPPAGE)

    stop_net = stop * (1 - SELL_FEE) * (1 - SLIPPAGE)

    target_net = target * (1 - SELL_FEE) * (1 - SLIPPAGE)

    loss = entry_cost - stop_net
    reward = target_net - entry_cost

    return {
        "net_risk_percent": round(
            100 * loss / entry_cost, 4
        ),
        "net_reward_percent": round(
            100 * reward / entry_cost, 4
        ),
        "net_risk_reward": round(reward / loss, 4),
        "positive_net_reward": reward > 0
    }

def risks(db):

    result = Counter()
    symbols = defaultdict(dict)

    rows = db.execute("""
        SELECT t.isin, t.horizon,
               t.observed_at, t.payload_json
        FROM trade_level_history t
        WHERE NOT EXISTS (
            SELECT 1
            FROM trade_level_history x
            WHERE x.isin=t.isin
              AND x.horizon=t.horizon
              AND (
                    x.observed_at > t.observed_at
                 OR (
                    x.observed_at=t.observed_at
                    AND x.run_id > t.run_id
                 )
              )
        )
    """)

    for isin, horizon, observed, raw in rows:

        item = decode(raw)

        if item.get("status") not in (
            "RESEARCH_SETUP",
            "WAIT_FOR_ENTRY_ZONE"
        ):
            result["NO_ELIGIBLE_SETUP"] += 1
            continue


        # FINAL_V132: reject stale observations
        try:
            stamp = datetime.fromisoformat(observed)
            if stamp.tzinfo is None:
                raise ValueError("NAIVE_TIMESTAMP")
            age = time.time() - stamp.timestamp()
        except (ValueError, TypeError, OverflowError, OSError):
            result["INVALID_OBSERVATION_TIME"] += 1
            continue
        if not 0 <= age <= 86400:
            result["STALE_OR_FUTURE_SETUP"] += 1
            continue

        levels = net_risk(
            item.get("entry_high_irr"),
            item.get("stop_loss_irr"),
            item.get("target_1_irr")
        )

        if levels is None:
            result["INVALID_LEVELS"] += 1
            continue

        rr = item.get("minimum_required_rr")
        maximum = item.get("maximum_risk_percent")

        if not finite(rr) or not finite(maximum):
            result["MISSING_RISK_LIMITS"] += 1
            continue

        passed = (
            levels["positive_net_reward"]
            and levels["net_risk_reward"] >= rr
            and levels["net_risk_percent"] <= maximum
        )

        status = (
            "NET_RISK_CHECK_PASS"
            if passed
            else "NET_RISK_CHECK_FAIL"
        )

        result[status] += 1

        symbols[isin][horizon] = {
            "status": status,
            "observed_at": observed,
            **levels,
            "execution_verified": False,
            "trade_signal": False
        }

    return {
        "status": "OK",
        "counts": dict(result),
        "cost_assumptions": {
            "buy_fee": BUY_FEE,
            "sell_fee": SELL_FEE,
            "slippage_per_side": SLIPPAGE
        },
        "official_fees_verified": False,
        "gap_risk_covered": False,
        "trading_rankings_modified": False
    }, dict(symbols)


# FUND_RESEARCH_FINAL_V1
def funds(db):
    from fund_research import research
    return research(db)

def money_flow(db):

    samples = dict(db.execute("""
        SELECT status, COUNT(*)
        FROM money_flow_symbol_samples
        GROUP BY status
    """))

    observations = count(db, "money_flow_observations")

    return {
        "status": (
            "UNVERIFIED"
            if observations == 0
            else "REQUIRES_VALIDATION"
        ),
        "sample_records": sum(samples.values()),
        "sample_status_counts": samples,
        "observation_records": observations,
        "eligible_for_scoring": False
    }

def main():

    started = time.monotonic()

    db = sqlite3.connect(
        "file:" + SOURCE + "?mode=ro",
        uri=True,
        timeout=10
    )

    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")

    try:

        risk, symbols = risks(db)

        data = {
            "status": "SUCCESS",
            "version": VERSION,
            "generated_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "generated_epoch": time.time(),
            "backtest": backtest(db),
            "risk": risk,
            "funds": funds(db),
            "money_flow": money_flow(db),
            "symbols": symbols,
            "external_api_requests": 0,
            "source_database_mode": "READ_ONLY",
            "trading_rankings_modified": False,
            "duration_seconds": round(
                time.monotonic() - started, 3
            )
        }

    finally:
        db.close()

    fd, temporary = tempfile.mkstemp(
        prefix=".quality-",
        dir=OUTPUT.parent
    )

    try:

        with os.fdopen(fd, "w", encoding="utf-8") as f:

            json.dump(
                data, f,
                ensure_ascii=False,
                allow_nan=False
            )

            f.flush()
            os.fsync(f.fileno())

        os.chmod(temporary, 0o640)
        os.replace(temporary, OUTPUT)

    finally:

        if os.path.exists(temporary):
            os.unlink(temporary)

    print(json.dumps({
        k: v for k, v in data.items()
        if k != "symbols"
    }, ensure_ascii=False))

if __name__ == "__main__":

    assert net_risk(1000, 950, 1100)["net_risk_reward"] < 2
    assert net_risk(1000, 1100, 1200) is None

    main()
