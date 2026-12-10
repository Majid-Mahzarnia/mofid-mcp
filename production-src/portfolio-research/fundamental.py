import os
import json
import math
import time
import sqlite3
import tempfile

from pathlib import Path
from collections import Counter
from datetime import datetime, timezone
from contextlib import closing

os.umask(0o027)

VERSION = "9.5B.1"

SOURCE = Path(
    "/home/mofid-agent/database/market.db"
)

OUTPUT = Path(
    "/var/lib/portfolio-fundamental/latest.json"
)

TTL = 86400

def finite(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )

def number(value):
    return float(value) if finite(value) else None

def ratio(a, b, scale=1):
    if not finite(a) or not finite(b) or b == 0:
        return None

    value = a / b * scale

    return round(value, 6) if finite(value) else None

def open_db():
    db = sqlite3.connect(
        SOURCE.as_uri() + "?mode=ro",
        uri=True,
        timeout=10
    )

    db.execute("PRAGMA query_only=ON")
    return db

def publish(data):
    fd, temporary = tempfile.mkstemp(
        prefix=".fundamental-",
        dir=OUTPUT.parent
    )

    try:
        with os.fdopen(
            fd, "w", encoding="utf-8"
        ) as stream:

            json.dump(
                data,
                stream,
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":")
            )

            stream.flush()
            os.fsync(stream.fileno())

        os.chmod(temporary, 0o640)
        os.replace(temporary, OUTPUT)

    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

def main():

    started = time.monotonic()
    epoch = time.time()

    counts = Counter()
    groups = Counter()
    results = {}

    with closing(open_db()) as db:

        db.execute("BEGIN")

        rows = db.execute("""
            SELECT
                u.isin,
                u.symbol,
                u.asset_group,
                f.fetched_epoch,
                f.payload_json
            FROM market_universe u
            LEFT JOIN financial_cache f
                ON f.isin = u.isin
        """).fetchall()

        for isin, symbol, group, fetched, raw in rows:

            groups[group or "UNKNOWN"] += 1

            item = {
                "isin": isin,
                "symbol": symbol,
                "asset_group": group,
                "method": "FINANCIAL_RATIO_RESEARCH",
                "full_financial_statement_analysis": False,
                "ranking_eligible": False,
                "trade_signal": False
            }

            if raw is None:

                item["status"] = "NO_FINANCIAL_DATA"

            else:

                try:
                    payload = json.loads(raw)
                    data = payload.get("data")

                    if (
                        payload.get("isSuccess") is not True
                        or not isinstance(data, dict)
                        or data.get("symbolIsin") != isin
                    ):
                        raise ValueError()

                except (
                    ValueError,
                    TypeError,
                    AttributeError
                ):
                    item["status"] = "INVALID_PAYLOAD"
                    counts[item["status"]] += 1
                    results[isin] = item
                    continue

                age = (
                    epoch - fetched
                    if finite(fetched)
                    else None
                )

                fresh = (
                    age is not None
                    and 0 <= age < TTL
                )

                item.update({
                    "financial_age_seconds": age,
                    "financial_fresh": fresh,
                    "financial_fetched_epoch": fetched
                })

                if group != "EQUITY":

                    item["status"] = (
                        "ASSET_SPECIFIC_MODEL_REQUIRED"
                    )

                else:

                    eps = number(data.get("eps"))
                    pe = number(data.get("pe"))
                    gpe = number(data.get("gpe"))
                    dps = number(data.get("dpsValue"))

                    metrics = {
                        "eps": eps,
                        "pe": pe,
                        "group_pe": gpe,
                        "dps": dps,
                        "earnings_yield_percent": (
                            ratio(100, pe)
                            if pe is not None
                            and pe > 0
                            and eps is not None
                            and eps > 0
                            else None
                        ),
                        "relative_pe_discount_percent": (
                            round((1 - pe / gpe) * 100, 4)
                            if pe is not None
                            and gpe is not None
                            and pe > 0
                            and gpe > 0
                            else None
                        ),
                        "indicative_payout_ratio_percent": (
                            ratio(dps, eps, 100)
                            if eps is not None
                            and eps > 0
                            and dps is not None
                            and dps >= 0
                            else None
                        )
                    }

                    history = db.execute("""
                        SELECT snapshot_time, eps
                        FROM financial_history
                        WHERE isin = ?
                          AND eps IS NOT NULL
                        ORDER BY snapshot_time ASC
                        LIMIT 1
                    """, (isin,)).fetchone()

                    if history:

                        old_date, old_eps = history

                        metrics["first_observed_eps"] = (
                            number(old_eps)
                        )

                        metrics["first_eps_observed_at"] = (
                            old_date
                        )

                        metrics["observed_eps_change_percent"] = (
                            ratio(eps-old_eps, old_eps, 100)
                            if finite(eps)
                            and finite(old_eps)
                            and old_eps > 0
                            else None
                        )

                    flags = []

                    if not fresh:
                        flags.append("STALE_FINANCIAL_CACHE")

                    if eps is None:
                        flags.append("EPS_MISSING")

                    elif eps <= 0:
                        flags.append("NON_POSITIVE_EARNINGS")

                    if pe is None or pe <= 0:
                        flags.append("PE_NOT_USABLE")

                    if gpe is None or gpe <= 0:
                        flags.append("GROUP_PE_NOT_USABLE")

                    if dps is not None and dps < 0:
                        flags.append("DPS_INVALID")

                    payout = metrics[
                        "indicative_payout_ratio_percent"
                    ]

                    if payout is not None and payout > 100:
                        flags.append(
                            "PAYOUT_PERIOD_ALIGNMENT_REQUIRED"
                        )

                    item.update({
                        "metrics": metrics,
                        "flags": flags,
                        "fundamental_score": None,
                        "profitability": (
                            "POSITIVE_EPS"
                            if eps is not None and eps > 0
                            else "NON_POSITIVE_EPS"
                            if eps is not None
                            else "UNKNOWN"
                        )
                    })

                    if not fresh:

                        item["status"] = "STALE_DATA"

                    elif eps is None:

                        item["status"] = "INCOMPLETE_DATA"

                    elif eps <= 0:

                        item["status"] = (
                            "NON_POSITIVE_EARNINGS"
                        )

                    elif pe is None or pe <= 0:

                        item["status"] = "INCOMPLETE_DATA"

                    else:

                        item["status"] = (
                            "RATIO_RESEARCH_AVAILABLE"
                        )

            counts[item["status"]] += 1
            results[isin] = item

    summary = {
        "status": "SUCCESS",
        "version": VERSION,
        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "generated_epoch": epoch,
        "universe_symbols": len(results),
        "status_counts": dict(counts),
        "asset_group_counts": dict(groups),
        "ratio_research_available": counts[
            "RATIO_RESEARCH_AVAILABLE"
        ],
        "equity_stale_data": counts["STALE_DATA"],
        "external_api_requests": 0,
        "source_database_mode": "READ_ONLY",
        "full_fundamental_analysis": False,
        "trading_rankings_modified": False,
        "limitations": [
            "No balance sheet or cash flow statements",
            "DPS and EPS fiscal periods not reconciled",
            "Observed EPS changes are not annual growth",
            "No fundamental score calibration",
            "Fund models require separate NAV and yield data",
            "No live execution verification"
        ],
        "duration_seconds": round(
            time.monotonic() - started, 3
        )
    }

    assert sum(counts.values()) == len(results)

    publish({
        "summary": summary,
        "symbols": results
    })

    print(json.dumps(
        summary,
        ensure_ascii=False,
        allow_nan=False
    ))

if __name__ == "__main__":
    main()
