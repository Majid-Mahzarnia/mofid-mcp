import os
import sys
import json
import math
import tempfile

from pathlib import Path
from datetime import datetime, timezone
from contextlib import closing

from market_storage import connect

os.umask(0o077)

HOME = Path.home()

REPORT = HOME / "market/market-scan.json"

MAX_OBSERVATION_AGE_SECONDS = 7200


def read_report(path=REPORT):

    data = json.loads(
        Path(path).read_text(
            encoding="utf-8"
        )
    )

    if not isinstance(data, dict):

        raise ValueError(
            "INVALID_MARKET_REPORT"
        )

    if not isinstance(data.get("details"), list):

        raise ValueError(
            "MARKET_DETAILS_MISSING"
        )

    return data


def latest_flow(isin, trade_date):

    with closing(connect()) as conn:

        exists = conn.execute(
            """
            SELECT 1
            FROM sqlite_master
            WHERE type = 'table'
            AND name = 'money_flow_symbol_samples'
            """
        ).fetchone()

        if not exists:
            return None

        row = conn.execute(
            """
            SELECT
                observed_at,
                payload_json
            FROM money_flow_symbol_samples
            WHERE isin = ?
              AND trade_date = ?
            ORDER BY observed_at DESC
            LIMIT 1
            """,
            (
                isin,
                trade_date
            )
        ).fetchone()

    if not row:
        return None

    observed_at = datetime.fromisoformat(
        row[0].replace("Z", "+00:00")
    )

    if observed_at.tzinfo is None:
        return None

    age = (
        datetime.now(timezone.utc)
        - observed_at
    ).total_seconds()

    if (
        age < -300
        or age > MAX_OBSERVATION_AGE_SECONDS
    ):
        return None

    data = json.loads(row[1])

    if data.get("isin") != isin:
        return None

    if data.get("trade_date") != trade_date:
        return None

    data["observed_at"] = row[0]

    data["age_minutes"] = round(
        age / 60,
        2
    )

    data["usable_for_scoring"] = False

    data["status"] = (
        "PROVISIONAL_SYMBOL_OBSERVATION"
    )

    return data


def volume_analysis(relative_volume):

    if (
        isinstance(relative_volume, bool)
        or not isinstance(
            relative_volume,
            (int, float)
        )
        or not math.isfinite(relative_volume)
        or relative_volume < 0
    ):

        return {
            "status": "UNAVAILABLE",
            "relative_volume": None
        }

    if relative_volume >= 3:

        classification = "VERY_HIGH"

    elif relative_volume >= 2:

        classification = "HIGH"

    elif relative_volume >= 1.5:

        classification = "ELEVATED"

    else:

        classification = "NORMAL"

    return {
        "status": "OBSERVED",
        "relative_volume": relative_volume,
        "classification": classification,
        "baseline_sessions": 20,
        "session_completeness_verified": False,
        "manipulation_detected": False
    }


def enrich(report):

    details = report["details"]

    flow_count = 0
    volume_count = 0

    indexed = {}

    for item in details:

        isin = item.get("isin")

        trade_date = str(
            item.get("last_trade_date", "")
        )[:10]

        flow = latest_flow(
            isin,
            trade_date
        )

        if flow:

            flow_count += 1

            item["money_flow"] = flow

        else:

            item["money_flow"] = {
                "status": "UNAVAILABLE",
                "usable_for_scoring": False
            }

        technical = item.get(
            "technical",
            {}
        )

        volume = volume_analysis(
            technical.get(
                "relative_volume"
            )
        )

        item["volume_analysis"] = volume

        if volume["status"] == "OBSERVED":
            volume_count += 1

        indexed[isin] = item

    for groups in report.get(
        "rankings",
        {}
    ).values():

        for rows in groups.values():

            for row in rows:

                item = indexed.get(
                    row.get("isin"),
                    {}
                )

                row["money_flow"] = item.get(
                    "money_flow",
                    {
                        "status": "UNAVAILABLE"
                    }
                )

                row["volume_analysis"] = item.get(
                    "volume_analysis",
                    {
                        "status": "UNAVAILABLE"
                    }
                )

    report["money_flow_coverage"] = {
        "analyzed": len(details),
        "available": flow_count,
        "unavailable": len(details) - flow_count,
        "verified_for_scoring": 0,
        "included_in_scoring": False
    }

    report["volume_analysis_coverage"] = {
        "analyzed": len(details),
        "available": volume_count,
        "included_in_scoring": False
    }

    report["enriched_at"] = datetime.now(
        timezone.utc
    ).isoformat()


    # TRADE_LEVEL_INTEGRATION_V1

    from market_trade_levels import enrich_trade_levels

    report = enrich_trade_levels(report)


    # MARKET_INTELLIGENCE_V1
    try:
        from market_intelligence import enrich_intelligence

        report = enrich_intelligence(report)

    except Exception as intelligence_error:
        report["intelligence_summary"] = {
            "status": "ENRICHMENT_FAILED",
            "error_type": type(intelligence_error).__name__
        }
        print(
            "INTELLIGENCE_ERROR:",
            type(intelligence_error).__name__,
            flush=True
        )

    return report


def write_report(report, path=REPORT):

    path = Path(path)

    fd, temporary = tempfile.mkstemp(
        prefix=".market-enriched-",
        dir=path.parent
    )

    try:

        with os.fdopen(
            fd,
            "w",
            encoding="utf-8"
        ) as stream:

            json.dump(
                report,
                stream,
                ensure_ascii=False,
                indent=2,
                allow_nan=False
            )

            stream.flush()
            os.fsync(stream.fileno())

        os.chmod(temporary, 0o600)

        os.replace(
            temporary,
            path
        )

    finally:

        if os.path.exists(temporary):

            os.unlink(temporary)


def main():

    path = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else REPORT
    )

    report = read_report(path)

    report = enrich(report)

    write_report(report, path)

    print(
        "MONEY_FLOW_COVERAGE:",
        json.dumps(
            report["money_flow_coverage"]
        )
    )

    print(
        "VOLUME_ANALYSIS_COVERAGE:",
        json.dumps(
            report["volume_analysis_coverage"]
        )
    )

    print("MARKET_REPORT_ENRICHED: PASS")


if __name__ == "__main__":

    main()

