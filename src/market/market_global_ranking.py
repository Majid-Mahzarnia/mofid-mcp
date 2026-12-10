import os
import re
import json
import math
import tempfile

from pathlib import Path
from datetime import datetime, timezone
from collections import Counter, defaultdict
from contextlib import closing

from market_storage import connect

os.umask(0o077)

HOME = Path.home()

MARKET = HOME / "market"

SCANS = MARKET / "scans"

CURRENT_REPORT = MARKET / "market-scan.json"

GLOBAL_REPORT = MARKET / "global-market-scan.json"

MAX_AGE_SECONDS = 86400

MINIMUM_SCORE = 65

HORIZONS = (
    "short",
    "swing",
    "medium",
    "long"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS global_symbol_analysis (
    isin TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    asset_group TEXT NOT NULL,
    run_id TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    generated_epoch REAL NOT NULL,
    trade_date TEXT,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS global_ranking_candidates (
    isin TEXT NOT NULL,
    horizon TEXT NOT NULL,
    asset_group TEXT NOT NULL,
    run_id TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    generated_epoch REAL NOT NULL,
    score REAL NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (isin, horizon)
);

CREATE INDEX IF NOT EXISTS idx_global_candidate_score
ON global_ranking_candidates(
    horizon,
    score DESC,
    generated_epoch
);

CREATE TABLE IF NOT EXISTS global_analysis_imports (
    run_id TEXT PRIMARY KEY,
    generated_at TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    details_count INTEGER NOT NULL,
    rankings_count INTEGER NOT NULL
);
"""


def database():

    conn = connect()
    conn.executescript(SCHEMA)

    return conn


def now():

    return datetime.now(timezone.utc)


def timestamp(value):

    if not isinstance(value, str):
        raise ValueError("TIMESTAMP_MISSING")

    result = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if result.tzinfo is None:
        raise ValueError("NAIVE_TIMESTAMP")

    if result.timestamp() > now().timestamp() + 300:
        raise ValueError("FUTURE_TIMESTAMP")

    return result.timestamp()


def valid_isin(value):

    return (
        isinstance(value, str)
        and re.fullmatch(
            r"[A-Z0-9]{12}", value
        ) is not None
    )


def finite_number(value):

    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def encode(value):

    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":")
    )


def read_json(path):

    result = json.loads(
        path.read_text(
            encoding="utf-8"
        )
    )

    if not isinstance(result, dict):
        raise ValueError("INVALID_REPORT")

    return result


def import_report(conn, path):

    report = read_json(path)

    run_id = report.get("run_id")

    generated = report.get(
        "generated_at"
    )

    if not isinstance(run_id, str):
        raise ValueError("RUN_ID_MISSING")

    epoch = timestamp(generated)

    details = report.get("details")

    rankings = report.get("rankings")

    if not isinstance(details, list):
        raise ValueError("DETAILS_MISSING")

    if not isinstance(rankings, dict):
        raise ValueError("RANKINGS_MISSING")

    valid_details = {}

    for item in details:

        isin = item.get("isin")

        symbol = item.get("symbol")

        group = item.get("group")

        if not valid_isin(isin):
            continue

        if not symbol or not group:
            continue

        if isin in valid_details:
            raise ValueError("DUPLICATE_ISIN")

        valid_details[isin] = item

    imported_details = 0

    imported_rankings = 0

    with conn:

        for isin, item in valid_details.items():

            existing = conn.execute(
                """
                SELECT generated_epoch
                FROM global_symbol_analysis
                WHERE isin = ?
                """,
                (isin,)
            ).fetchone()

            if existing and existing[0] > epoch:
                continue

            conn.execute(
                """
                INSERT INTO global_symbol_analysis (
                    isin,
                    symbol,
                    asset_group,
                    run_id,
                    generated_at,
                    generated_epoch,
                    trade_date,
                    payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)

                ON CONFLICT(isin)
                DO UPDATE SET
                    symbol=excluded.symbol,
                    asset_group=excluded.asset_group,
                    run_id=excluded.run_id,
                    generated_at=excluded.generated_at,
                    generated_epoch=excluded.generated_epoch,
                    trade_date=excluded.trade_date,
                    payload_json=excluded.payload_json
                WHERE excluded.generated_epoch
                    >= global_symbol_analysis.generated_epoch
                """,
                (
                    isin,
                    item["symbol"],
                    item["group"],
                    run_id,
                    generated,
                    epoch,
                    str(
                        item.get(
                            "last_trade_date", ""
                        )
                    )[:10],
                    encode(item)
                )
            )

            # A newer analysis invalidates older
            # rankings for this instrument.

            conn.execute(
                """
                DELETE FROM global_ranking_candidates
                WHERE isin = ?
                  AND generated_epoch <= ?
                """,
                (isin, epoch)
            )

            imported_details += 1

        for horizon in HORIZONS:

            groups = rankings.get(
                horizon, {}
            )

            if not isinstance(groups, dict):
                continue

            for group, rows in groups.items():

                if not isinstance(rows, list):
                    continue

                for row in rows:

                    isin = row.get("isin")

                    score = row.get("score")

                    if isin not in valid_details:
                        continue

                    if not finite_number(score):
                        continue

                    if not MINIMUM_SCORE <= score <= 100:
                        continue

                    if valid_details[isin]["group"] != group:
                        continue

                    current = conn.execute(
                        """
                        SELECT run_id, generated_epoch
                        FROM global_symbol_analysis
                        WHERE isin = ?
                        """,
                        (isin,)
                    ).fetchone()

                    if not current:
                        continue

                    if current != (run_id, epoch):
                        continue

                    conn.execute(
                        """
                        INSERT INTO
                        global_ranking_candidates (
                            isin,
                            horizon,
                            asset_group,
                            run_id,
                            generated_at,
                            generated_epoch,
                            score,
                            payload_json
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)

                        ON CONFLICT(isin, horizon)
                        DO UPDATE SET
                            asset_group=excluded.asset_group,
                            run_id=excluded.run_id,
                            generated_at=excluded.generated_at,
                            generated_epoch=
                                excluded.generated_epoch,
                            score=excluded.score,
                            payload_json=excluded.payload_json
                        WHERE excluded.generated_epoch
                            >= global_ranking_candidates.generated_epoch
                        """,
                        (
                            isin,
                            horizon,
                            group,
                            run_id,
                            generated,
                            epoch,
                            score,
                            encode(row)
                        )
                    )

                    imported_rankings += 1

        conn.execute(
            """
            INSERT INTO global_analysis_imports (
                run_id,
                generated_at,
                imported_at,
                details_count,
                rankings_count
            )
            VALUES (?, ?, ?, ?, ?)

            ON CONFLICT(run_id)
            DO UPDATE SET
                imported_at=excluded.imported_at,
                details_count=excluded.details_count,
                rankings_count=excluded.rankings_count
            """,
            (
                run_id,
                generated,
                now().isoformat(),
                len(valid_details),
                imported_rankings
            )
        )

    print(
        "IMPORTED:",
        run_id,
        "| DETAILS:",
        imported_details,
        "| RANKINGS:",
        imported_rankings,
        flush=True
    )


def discover_reports():

    candidates = []

    for path in SCANS.glob("*/*.json"):

        if path.name.endswith(
            ("-daily.json", "-financial.json")
        ):

            continue

        if path.name in (
            "market-map.json",
            "summaries.json"
        ):

            continue

        if path.stat().st_size > 30 * 1024 * 1024:
            continue

        try:

            data = read_json(path)

            if (
                isinstance(data.get("details"), list)
                and isinstance(
                    data.get("rankings"), dict
                )
                and data.get("run_id")
            ):

                candidates.append(
                    (
                        timestamp(
                            data["generated_at"]
                        ),
                        path
                    )
                )

        except (
            OSError,
            ValueError,
            KeyError,
            TypeError
        ):

            continue

    candidates.sort(
        key=lambda item: (
            item[0],
            str(item[1])
        )
    )

    paths = [
        path
        for _, path in candidates
    ]

    # Import the currently enriched version last.

    if CURRENT_REPORT.is_file():

        paths.append(CURRENT_REPORT)

    return paths


def numeric_score(row, key):

    value = row.get(key)

    if finite_number(value):
        return float(value)

    return 0.0


def build_global_report(conn):

    current = read_json(CURRENT_REPORT)

    generated_at = now()

    epoch = generated_at.timestamp()

    cutoff = epoch - MAX_AGE_SECONDS

    latest_rows = conn.execute(
        """
        SELECT
            isin,
            run_id,
            generated_at,
            generated_epoch,
            payload_json
        FROM global_symbol_analysis
        WHERE generated_epoch >= ?
        ORDER BY isin
        """,
        (cutoff,)
    ).fetchall()

    details = []

    current_isins = set()

    for isin, run, observed, observed_epoch, payload in (
        latest_rows
    ):

        item = json.loads(payload)

        item["source_run_id"] = run

        item["analysis_generated_at"] = observed

        item["analysis_age_minutes"] = round(
            max(
                0,
                epoch - observed_epoch
            ) / 60,
            2
        )

        item["analysis_freshness"] = "WITHIN_24H"

        details.append(item)

        current_isins.add(isin)

    rankings = {}

    for horizon in HORIZONS:

        groups = defaultdict(list)

        rows = conn.execute(
            """
            SELECT
                c.isin,
                c.asset_group,
                c.run_id,
                c.generated_at,
                c.generated_epoch,
                c.payload_json
            FROM global_ranking_candidates c

            JOIN global_symbol_analysis s
              ON s.isin = c.isin
             AND s.run_id = c.run_id
             AND s.generated_epoch = c.generated_epoch

            WHERE c.horizon = ?
              AND c.generated_epoch >= ?
              AND c.score >= ?

            ORDER BY
                c.score DESC,
                c.isin
            """,
            (
                horizon,
                cutoff,
                MINIMUM_SCORE
            )
        ).fetchall()

        for isin, group, run, observed, observed_epoch, payload in rows:

            if isin not in current_isins:
                continue

            row = json.loads(payload)

            row["source_run_id"] = run

            row["analysis_generated_at"] = observed

            row["analysis_age_minutes"] = round(
                max(
                    0,
                    epoch - observed_epoch
                ) / 60,
                2
            )

            row["analysis_freshness"] = "WITHIN_24H"

            groups[group].append(row)

        result = {}

        for group, group_rows in groups.items():

            group_rows.sort(
                key=lambda row: (
                    -numeric_score(row, "score"),
                    -numeric_score(row, "risk_score"),
                    -numeric_score(row, "liquidity_score"),
                    row["isin"]
                )
            )

            for index, row in enumerate(
                group_rows, start=1
            ):

                row["rank"] = index

            result[group] = group_rows

        rankings[horizon] = result

    total_stored = conn.execute(
        """
        SELECT COUNT(*)
        FROM global_symbol_analysis
        """
    ).fetchone()[0]

    distinct_runs = len({
        item["source_run_id"]
        for item in details
    })

    report = {
        **current,
        "mode": "GLOBAL_MARKET_RESEARCH",
        "generated_at": generated_at.isoformat(),
        "aggregation_generated_at":
            generated_at.isoformat(),
        "source_latest_run_id":
            current.get("run_id"),
        "latest_batch_analyzed":
            current.get("analyzed"),
        "analyzed": len(details),
        "details": details,
        "rankings": rankings,
        "global_coverage": {
            "stored_unique_symbols":
                total_stored,
            "fresh_symbols":
                len(details),
            "expired_symbols":
                total_stored - len(details),
            "source_runs":
                distinct_runs,
            "max_analysis_age_seconds":
                MAX_AGE_SECONDS,
            "minimum_score":
                MINIMUM_SCORE,
            "full_universe_verified":
                False,
            "global_liquidity_recalibrated":
                False
        }
    }

    # Do not advertise batch-only enrichment
    # summaries as market-wide statistics.

    for key in (
        "nav_coverage",
        "money_flow_coverage",
        "volume_analysis_coverage",
        "trade_level_coverage",
        "intelligence_summary"
    ):

        if key in report:

            report[
                "latest_batch_" + key
            ] = report.pop(key)

    report["limitations"] = list(
        current.get("limitations", [])
    ) + [
        "Global aggregation uses previously analyzed batches",
        "Data freshness is checked per symbol",
        "Batch-level scores are not globally recalibrated",
        "Only stored eligible ranking rows are aggregated",
        "Portfolio and money flow context may reflect source-run time",
        "Freshness does not guarantee current tradability",
        "No full ranking model validation",
        "Research use only"
    ]

    return report


def atomic_write(path, data):

    fd, temporary = tempfile.mkstemp(
        prefix=".global-ranking-",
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

    print("========== GLOBAL ANALYSIS IMPORT ==========")

    paths = discover_reports()

    print("AVAILABLE_REPORTS:", len(paths))

    if not paths:
        raise RuntimeError("NO_MARKET_REPORTS")

    with closing(database()) as conn:

        for path in paths:

            import_report(
                conn,
                path
            )

        report = build_global_report(
            conn
        )

        atomic_write(
            GLOBAL_REPORT,
            report
        )

        print(
            "\n========== GLOBAL COVERAGE =========="
        )

        for key, value in (
            report["global_coverage"].items()
        ):

            print(
                key.upper() + ":",
                value
            )

        print(
            "\n========== GLOBAL ASSET GROUPS =========="
        )

        for group, count in sorted(
            Counter(
                item["group"]
                for item in report["details"]
            ).items()
        ):

            print(group, count)

        print(
            "\n========== GLOBAL RANKING COVERAGE =========="
        )

        for horizon, groups in (
            report["rankings"].items()
        ):

            candidates = [
                row
                for rows in groups.values()
                for row in rows
            ]

            print(
                horizon.upper(),
                "| ELIGIBLE_STORED_RANKINGS:",
                len(candidates)
            )

        print(
            "DATABASE_INTEGRITY:",
            conn.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]
        )

        print("GLOBAL_REPORT:", GLOBAL_REPORT)
        print("ACTIVE_REPORT_CHANGED: NO")
        print("EXTERNAL_REQUESTS: NONE")
        print("STATUS: GLOBAL_AGGREGATION_COMPLETED")


if __name__ == "__main__":

    main()

