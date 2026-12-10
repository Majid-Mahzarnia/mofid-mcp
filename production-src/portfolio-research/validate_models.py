import hashlib
import sys
import os
import json
import sqlite3
import time
import statistics
import math
import tempfile

from pathlib import Path
from datetime import datetime, timezone
from collections import Counter, defaultdict

sys.path.insert(0, "/opt/mofid-agent")

import market_backtest_v2 as bt

from market_trade_levels import calculate_levels

def levels(history, price, date, horizon):
    return calculate_levels(
        history[-300:],
        price,
        date,
        horizon
    )

bt.calculate_levels = levels

OUT = Path("/var/lib/portfolio-validation/latest.json")

def summary(trades, scenario):

    values = [
        t["cost_scenarios"][scenario]
        for t in trades
    ]

    gains = sum(x for x in values if x > 0)

    losses = -sum(x for x in values if x < 0)

    symbols = len({t["isin"] for t in trades})

    return {
        "trades": len(values),
        "unique_symbols": symbols,
        "mean_return_percent": (
            round(statistics.mean(values), 4)
            if values else None
        ),
        "median_return_percent": (
            round(statistics.median(values), 4)
            if values else None
        ),
        "win_rate_percent": (
            round(
                100 * sum(x > 0 for x in values)
                / len(values), 2
            ) if values else None
        ),
        "profit_factor": (
            round(gains / losses, 4)
            if losses else None
        ),
        "worst_trade_percent": (
            min(values) if values else None
        ),
        "sample_quality": (
            "EXPLORATORY"
            if len(values) >= 30 and symbols >= 10
            else "INSUFFICIENT"
        )
    }


# VALIDATION_FINGERPRINT_V2

FINGERPRINT_FILE = OUT.parent / "fingerprint.json"


def source_fingerprint(ids, datasets, groups, skipped):

    digest = hashlib.sha256()

    sources = (
        Path(__file__),
        Path("/opt/mofid-agent/market_backtest_v2.py"),
        Path("/opt/mofid-agent/market_trade_levels.py"),
        Path("/opt/mofid-agent/market_storage.py")
    )

    for path in sources:

        digest.update(str(path).encode())

        digest.update(
            hashlib.sha256(
                path.read_bytes()
            ).digest()
        )

    def add(value):

        digest.update(json.dumps(
            value,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":")
        ).encode())

        digest.update(b"\\n")

    add(ids)
    add(dict(skipped))

    for isin in sorted(datasets):

        add(isin)
        add(groups.get(isin) or "UNKNOWN")

        for candle in datasets[isin]:

            add(candle)

    return digest.hexdigest()


def report_fingerprint():

    return hashlib.sha256(
        OUT.read_bytes()
    ).hexdigest()


def fingerprint_matches(fingerprint):

    try:

        state = json.loads(
            FINGERPRINT_FILE.read_text()
        )

        report = json.loads(OUT.read_text())

        return (
            state.get("fingerprint") == fingerprint
            and state.get("report_sha256")
                == report_fingerprint()
            and report.get("status")
                == "COMPLETED_EXPLORATORY"
            and report.get("version") == "1.1.0"
        )

    except (OSError, ValueError, AttributeError):

        return False


def save_fingerprint(fingerprint):

    fd, tmp = tempfile.mkstemp(
        dir=OUT.parent,
        prefix=".validation-fingerprint-"
    )

    try:

        with os.fdopen(fd, "w") as stream:

            json.dump({
                "fingerprint": fingerprint,
                "report_sha256": report_fingerprint(),
                "completed_at": datetime.now(
                    timezone.utc
                ).isoformat()
            }, stream, allow_nan=False)

            stream.flush()
            os.fsync(stream.fileno())

        os.chmod(tmp, 0o640)

        os.replace(tmp, FINGERPRINT_FILE)

    finally:

        if os.path.exists(tmp):
            os.unlink(tmp)


def main():

    started = time.monotonic()

    datasets = {}
    skipped = Counter()
    groups = {}

    db = sqlite3.connect(
        "file:/home/mofid-agent/database/market.db?mode=ro",
        uri=True,
        timeout=10
    )

    try:

        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")

        ids = db.execute("""
            SELECT DISTINCT isin
            FROM daily_candles
            WHERE adjusted=1
            ORDER BY isin
        """).fetchall()

        groups = dict(db.execute("""
            SELECT isin, asset_group
            FROM market_universe
        """))

        for (isin,) in ids:

            try:

                candles = bt.load_all_candles(db, isin)

                if len(candles) < 60:
                    skipped["INSUFFICIENT_HISTORY"] += 1
                    continue

                datasets[isin] = candles

            except (ValueError, TypeError, OverflowError):

                skipped["INVALID_HISTORY"] += 1

    finally:

        db.close()

    fingerprint = source_fingerprint(
        ids,
        datasets,
        groups,
        skipped
    )

    print("SOURCE_FINGERPRINT:", fingerprint, flush=True)

    if fingerprint_matches(fingerprint):

        print(
            "STATUS: VALIDATION_SKIPPED_UNCHANGED_DATA",
            flush=True
        )

        return

    dates = sorted({
        c["time"]
        for candles in datasets.values()
        for c in candles
    })

    if len(dates) < 90:
        raise RuntimeError("INSUFFICIENT_MARKET_HISTORY")

    edges = [
        dates[0],
        dates[len(dates) // 2],
        dates[len(dates) * 3 // 4],
        dates[-1] + 1
    ]

    buckets = defaultdict(list)
    counters = defaultdict(Counter)
    coverage = Counter()
    violations = Counter()

    for i, (isin, candles) in enumerate(
        datasets.items(), 1
    ):

        group = groups.get(isin) or "UNKNOWN"

        for horizon, settings in bt.HORIZONS.items():

            if len(candles) < max(
                60, settings["lookback"]
            ):
                continue

            for fold, (start, end) in enumerate(
                zip(edges, edges[1:]), 1
            ):

                available = sum(
                    start <= c["time"] < end
                    for c in candles
                )

                if available < 2:
                    continue

                trades, counts = bt.simulate(
                    isin,
                    candles,
                    horizon,
                    start,
                    end
                )

                categories = (
                    ("ALL", group)
                    if group != "ALL"
                    else ("ALL",)
                )

                for g in categories:

                    key = (horizon, str(fold), g)

                    coverage[key] += 1

                    counters[key].update(counts)

                    for t in trades:

                        if not (
                            start <= t["signal_time"]
                            < t["entry_time"]
                            <= t["exit_time"] < end
                        ):

                            violations["TIME_BOUNDARY"] += 1
                            continue

                        if not all(
                            math.isfinite(x)
                            for x in t["cost_scenarios"].values()
                        ):

                            violations["NONFINITE_RETURN"] += 1
                            continue

                        buckets[key].append(t)

        if i % 100 == 0:

            print(
                "VALIDATED_SYMBOLS:",
                i,
                flush=True
            )

    results = {}

    for key, n in sorted(coverage.items()):

        horizon, fold, group = key

        trades = buckets[key]

        results.setdefault(
            horizon, {}
        ).setdefault(
            fold, {}
        )[group] = {
            "evaluated_symbols": n,
            "signal_statuses": dict(counters[key]),
            "costs": {
                scenario: summary(trades, scenario)
                for scenario in bt.COST_SCENARIOS
            }
        }

    report = {
        "status": (
            "COMPLETED_EXPLORATORY"
            if not violations
            else "DATA_VIOLATIONS"
        ),
        "version": "1.1.0",
        "source_fingerprint": fingerprint,
        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "generated_epoch": time.time(),
        "source_symbols": len(ids),
        "evaluated_history_symbols": len(datasets),
        "skipped": dict(skipped),
        "candles": sum(map(len, datasets.values())),
        "fold_boundaries_utc": [
            datetime.fromtimestamp(
                x, timezone.utc
            ).isoformat()
            for x in edges
        ],
        "results": results,
        "violations": dict(violations),
        "cost_assumptions": bt.COST_SCENARIOS,
        "production_strategy_approved": False,
        "independent_holdout_verified": False,
        "portfolio_drawdown_verified": False,
        "ranking_validation": False,
        "external_api_requests": 0,
        "trading_rankings_modified": False,
        "limitations": [
            "Retrospective cached universe",
            "Adjusted historical prices",
            "No point-in-time universe",
            "Fixed temporal blocks",
            "No order queue or price limit evidence",
            "Illustrative transaction fees",
            "No capital constrained portfolio simulation",
            "No historical fundamental or NAV ranking validation"
        ],
        "duration_seconds": round(
            time.monotonic() - started, 2
        )
    }

    fd, tmp = tempfile.mkstemp(
        dir=OUT.parent,
        prefix=".validation-"
    )

    try:

        with os.fdopen(fd, "w") as f:

            json.dump(
                report,
                f,
                allow_nan=False
            )

            f.flush()
            os.fsync(f.fileno())

        os.chmod(tmp, 0o640)

        os.replace(tmp, OUT)

    finally:

        if os.path.exists(tmp):
            os.unlink(tmp)

    if report["status"] == "COMPLETED_EXPLORATORY":

        save_fingerprint(fingerprint)

        print(
            "STATUS: VALIDATION_FINGERPRINT_SAVED",
            flush=True
        )

    print(
        "MODEL_VALIDATION:",
        report["status"],
        "SYMBOLS:",
        len(datasets),
        "DURATION:",
        report["duration_seconds"],
        flush=True
    )

if __name__ == "__main__":
    main()
