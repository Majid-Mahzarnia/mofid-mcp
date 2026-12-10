import os
import json
import math
import copy
import sqlite3

from pathlib import Path
from datetime import datetime, timezone
from collections import Counter
from contextlib import closing

from market_global_ranking import (
    database,
    import_report,
    build_global_report,
    atomic_write,
    CURRENT_REPORT,
    GLOBAL_REPORT,
    MAX_AGE_SECONDS,
    HORIZONS
)

os.umask(0o077)

HOME = Path.home()

MARKET = HOME / "market"

DB_PATH = HOME / "database/market.db"


def now():

    return datetime.now(timezone.utc)


def timestamp(value):

    if not isinstance(value, str):
        return None

    try:

        parsed = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

        if parsed.tzinfo is None:
            return None

        return parsed.timestamp()

    except ValueError:
        return None


def read_report(path):

    result = json.loads(
        Path(path).read_text(
            encoding="utf-8"
        )
    )

    if not isinstance(result, dict):

        raise ValueError(
            "INVALID_MARKET_REPORT"
        )

    if not isinstance(
        result.get("details"), list
    ):

        raise ValueError(
            "MARKET_DETAILS_MISSING"
        )

    if not isinstance(
        result.get("rankings"), dict
    ):

        raise ValueError(
            "MARKET_RANKINGS_MISSING"
        )

    return result


def update_global_market():

    current = read_report(
        CURRENT_REPORT
    )

    with closing(database()) as conn:

        import_report(
            conn,
            CURRENT_REPORT
        )

        report = build_global_report(
            conn
        )

        report["source_batch_generated_at"] = (
            current.get("generated_at")
        )

        report["generated_at"] = current.get(
            "generated_at"
        )

        report["global_updated_at"] = (
            now().isoformat()
        )

        atomic_write(
            GLOBAL_REPORT,
            report
        )

    coverage = report["global_coverage"]

    print(
        "GLOBAL_RANKING_UPDATED:",
        json.dumps(
            coverage,
            ensure_ascii=False
        ),
        flush=True
    )

    return coverage


def fresh_analysis(item, current_epoch):

    generated = timestamp(
        item.get(
            "analysis_generated_at"
        )
    )

    if generated is None:
        return False

    age = current_epoch - generated

    return (
        -300 <= age <= MAX_AGE_SECONDS
    )


def expire_nested_context(item, current_epoch):

    flow = item.get("money_flow")

    if isinstance(flow, dict):

        observed = timestamp(
            flow.get("observed_at")
        )

        if (
            observed is None
            or not -300 <= (
                current_epoch - observed
            ) <= 7200
        ):

            item["money_flow"] = {
                "status": "STALE_OR_UNAVAILABLE",
                "usable_for_scoring": False
            }

    nav = item.get("nav")

    if isinstance(nav, dict):

        observed = timestamp(
            item.get(
                "analysis_generated_at"
            )
        )

        previous_age = nav.get(
            "nav_age_hours"
        )

        if (
            nav.get("validated") is True
            and observed is not None
            and isinstance(
                previous_age, (int, float)
            )
        ):

            elapsed_hours = max(
                0,
                current_epoch - observed
            ) / 3600

            effective_age = (
                previous_age
                + elapsed_hours
            )

            nav["estimated_current_age_hours"] = (
                round(effective_age, 3)
            )

            if effective_age > 24:

                nav["validated"] = False
                nav["status"] = "STALE_DATA"
                nav["premium_percent"] = None

    portfolio = item.get(
        "portfolio_context"
    )

    if isinstance(portfolio, dict):

        generated = timestamp(
            portfolio.get(
                "portfolio_generated_at"
            )
        )

        if (
            generated is not None
            and (
                current_epoch - generated
                > MAX_AGE_SECONDS
            )
        ):

            item["portfolio_context"] = {
                "status": "STALE_PORTFOLIO",
                "held": None
            }


def filter_global_report(report):

    current_epoch = now().timestamp()

    report = copy.deepcopy(report)

    details = []

    for item in report["details"]:

        if not fresh_analysis(
            item, current_epoch
        ):

            continue

        observed = timestamp(
            item["analysis_generated_at"]
        )

        item["analysis_age_minutes"] = round(
            max(
                0,
                current_epoch - observed
            ) / 60,
            2
        )

        expire_nested_context(
            item,
            current_epoch
        )

        details.append(item)

    indexed = {
        item["isin"]: item
        for item in details
    }

    rankings = {}

    for horizon in HORIZONS:

        rankings[horizon] = {}

        groups = report["rankings"].get(
            horizon, {}
        )

        for group, rows in groups.items():

            accepted = []

            for row in rows:

                isin = row.get("isin")

                if isin not in indexed:
                    continue

                if not fresh_analysis(
                    row,
                    current_epoch
                ):

                    continue

                row["analysis_age_minutes"] = (
                    indexed[isin][
                        "analysis_age_minutes"
                    ]
                )

                expire_nested_context(
                    row,
                    current_epoch
                )

                accepted.append(row)

            for rank, row in enumerate(
                accepted,
                start=1
            ):

                row["rank"] = rank

            if accepted:

                rankings[horizon][group] = (
                    accepted
                )

    report["details"] = details
    report["rankings"] = rankings
    report["analyzed"] = len(details)

    coverage = report.get(
        "global_coverage", {}
    )

    stored = coverage.get(
        "stored_unique_symbols",
        len(details)
    )

    coverage["fresh_symbols"] = len(details)

    coverage["expired_symbols"] = max(
        0,
        stored - len(details)
    )

    coverage["source_runs"] = len({
        item.get("source_run_id")
        for item in details
    })

    coverage["freshness_checked_at"] = (
        now().isoformat()
    )

    report["global_coverage"] = coverage

    report["report_scope"] = (
        "AGGREGATED_MARKET"
    )

    return report


def select_report():

    batch = read_report(
        CURRENT_REPORT
    )

    batch_run = batch.get("run_id")

    if not GLOBAL_REPORT.is_file():

        batch["report_scope"] = (
            "LATEST_BATCH_FALLBACK"
        )

        batch["global_fallback_reason"] = (
            "GLOBAL_REPORT_MISSING"
        )

        return batch

    try:

        global_report = read_report(
            GLOBAL_REPORT
        )

        if global_report.get(
            "source_latest_run_id"
        ) != batch_run:

            batch["report_scope"] = (
                "LATEST_BATCH_FALLBACK"
            )

            batch["global_fallback_reason"] = (
                "GLOBAL_REPORT_NOT_SYNCHRONIZED"
            )

            return batch

        report = filter_global_report(
            global_report
        )

        if report["analyzed"] <= 0:

            batch["report_scope"] = (
                "LATEST_BATCH_FALLBACK"
            )

            batch["global_fallback_reason"] = (
                "NO_FRESH_GLOBAL_ANALYSIS"
            )

            return batch

        return report

    except (
        OSError,
        ValueError,
        TypeError,
        KeyError
    ) as exc:

        batch["report_scope"] = (
            "LATEST_BATCH_FALLBACK"
        )

        batch["global_fallback_reason"] = (
            type(exc).__name__
        )

        return batch


def coverage_summary():

    report = select_report()

    print(
        "REPORT_SCOPE:",
        report.get(
            "report_scope"
        )
    )

    print(
        "MARKET_RUN:",
        report.get("run_id")
    )

    print(
        "TOTAL_ANALYZED:",
        report.get("analyzed")
    )

    print(
        "LATEST_BATCH_ANALYZED:",
        report.get(
            "latest_batch_analyzed"
        )
    )

    print(
        "GLOBAL_COVERAGE:",
        json.dumps(
            report.get(
                "global_coverage",
                {}
            )
        )
    )

    for horizon, groups in (
        report["rankings"].items()
    ):

        count = sum(
            len(rows)
            for rows in groups.values()
        )

        print(
            horizon.upper(),
            "| CANDIDATES:",
            count
        )


if __name__ == "__main__":

    update_global_market()
    coverage_summary()



def ensure_global_consistency():

    batch = read_report(CURRENT_REPORT)

    if GLOBAL_REPORT.is_file():

        try:

            global_report = read_report(GLOBAL_REPORT)

            if (
                global_report.get("source_latest_run_id")
                == batch.get("run_id")
                and global_report.get("analyzed", 0)
                >= len(batch["details"])
            ):

                return global_report["global_coverage"]

        except (OSError, ValueError, KeyError, TypeError):

            pass

    print("GLOBAL_CONSISTENCY_REPAIR", flush=True)

    from market_global_ranking import discover_reports

    with closing(database()) as conn:

        for path in discover_reports():

            import_report(conn, path)

    coverage = update_global_market()

    report = read_report(GLOBAL_REPORT)

    if (
        report.get("source_latest_run_id")
        != batch.get("run_id")
    ):

        raise RuntimeError("GLOBAL_RUN_MISMATCH")

    if report.get("analyzed", 0) < len(batch["details"]):

        raise RuntimeError("GLOBAL_COVERAGE_INVALID")

    return coverage

