import os
import json
import re
import sqlite3

from pathlib import Path
from datetime import datetime, timezone
from collections import Counter
from contextlib import closing

from market_storage import connect

os.umask(0o077)

HOME = Path.home()

MARKET = HOME / "market"

REPORT = MARKET / "market-scan.json"

KNOWN_GROUPS = {
    1: "EQUITY",
    3: "EQUITY_FUND",
    4: "FIXED_INCOME_FUND",
    5: "MIXED_FUND",
    8: "COMMODITY_FUND",
    31: "FUND_OF_FUNDS",
    32: "REAL_ESTATE_FUND",
    43: "SECTOR_FUND"
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS market_universe (
    isin TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    company TEXT,
    market_unit INTEGER,
    asset_group TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    last_seen_run TEXT NOT NULL,
    price_irr REAL,
    trade_value_irr REAL,
    analysis_status TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS market_universe_runs (
    run_id TEXT PRIMARY KEY,
    observed_at TEXT NOT NULL,
    total_symbols INTEGER NOT NULL,
    total_groups INTEGER NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_universe_group
ON market_universe(market_unit, analysis_status);
"""


def database():

    conn = connect()
    conn.executescript(SCHEMA)

    return conn


def main():

    report = json.loads(
        REPORT.read_text(encoding="utf-8")
    )

    run_id = report["run_id"]

    source = (
        MARKET / "scans"
        / run_id
        / "market-map.json"
    )

    rows = json.loads(
        source.read_text(encoding="utf-8")
    )

    if isinstance(rows, dict):
        rows = rows.get("data")

    if not isinstance(rows, list):
        raise RuntimeError("INVALID_MARKET_MAP")

    observed_at = report["generated_at"]

    symbols = {}

    for row in rows:

        if not isinstance(row, dict):
            continue

        isin = row.get("symbolIsin")

        if not isinstance(isin, str):
            continue

        if not re.fullmatch(
            r"[A-Z0-9]{12}", isin
        ):
            continue

        symbols[isin] = row

    if not symbols:
        raise RuntimeError("EMPTY_MARKET")

    with closing(database()) as conn:

        history = dict(
            conn.execute(
                """
                SELECT isin, COUNT(*)
                FROM daily_candles
                WHERE adjusted = 1
                GROUP BY isin
                """
            ).fetchall()
        )

        groups = Counter()
        statuses = Counter()

        with conn:

            for isin, row in symbols.items():

                unit = row.get("marketUnit")

                group = KNOWN_GROUPS.get(
                    unit,
                    "UNCLASSIFIED_UNIT_" + str(unit)
                )

                price = row.get("price") or 0
                value = row.get("value") or 0

                if unit not in KNOWN_GROUPS:

                    status = (
                        "REQUIRES_ASSET_CLASS_VALIDATION"
                    )

                elif price <= 0 or value <= 0:

                    status = "NO_ACTIVE_MARKET_QUOTE"

                elif history.get(isin, 0) < 60:

                    status = "HISTORY_REQUIRED"

                else:

                    status = "HISTORY_AVAILABLE"

                groups[group] += 1
                statuses[status] += 1

                conn.execute(
                    """
                    INSERT INTO market_universe (
                        isin,
                        symbol,
                        company,
                        market_unit,
                        asset_group,
                        first_seen_at,
                        last_seen_at,
                        last_seen_run,
                        price_irr,
                        trade_value_irr,
                        analysis_status,
                        payload_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)

                    ON CONFLICT(isin)
                    DO UPDATE SET
                        symbol=excluded.symbol,
                        company=excluded.company,
                        market_unit=excluded.market_unit,
                        asset_group=excluded.asset_group,
                        last_seen_at=excluded.last_seen_at,
                        last_seen_run=excluded.last_seen_run,
                        price_irr=excluded.price_irr,
                        trade_value_irr=excluded.trade_value_irr,
                        analysis_status=excluded.analysis_status,
                        payload_json=excluded.payload_json
                    """,
                    (
                        isin,
                        row.get("symbolName") or isin,
                        row.get("companyName"),
                        unit,
                        group,
                        observed_at,
                        observed_at,
                        run_id,
                        price,
                        value,
                        status,
                        json.dumps(
                            row,
                            ensure_ascii=False
                        )
                    )
                )

            summary = {
                "run_id": run_id,
                "observed_at": observed_at,
                "market_rows": len(rows),
                "unique_symbols": len(symbols),
                "groups": dict(groups),
                "analysis_statuses": dict(statuses)
            }

            conn.execute(
                """
                INSERT OR REPLACE
                INTO market_universe_runs
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    observed_at,
                    len(symbols),
                    len(groups),
                    json.dumps(summary)
                )
            )

        print(
            json.dumps(
                summary,
                ensure_ascii=False,
                indent=2
            )
        )

        print("\n========== ALL MARKET GROUPS ==========")

        for row in conn.execute(
            """
            SELECT
                market_unit,
                asset_group,
                COUNT(*)
            FROM market_universe
            WHERE last_seen_run = ?
            GROUP BY market_unit, asset_group
            ORDER BY market_unit
            """,
            (run_id,)
        ):

            print(*row, sep=" | ")

        print(
            "\n========== UNCLASSIFIED GROUP SAMPLES =========="
        )

        for group in sorted(groups):

            if not group.startswith(
                "UNCLASSIFIED"
            ):

                continue

            print("\nGROUP:", group)

            for row in conn.execute(
                """
                SELECT
                    isin,
                    symbol,
                    company
                FROM market_universe
                WHERE asset_group = ?
                  AND last_seen_run = ?
                LIMIT 5
                """,
                (group, run_id)
            ):

                print(*row, sep=" | ")

        print(
            "\nDATABASE_INTEGRITY:",
            conn.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]
        )

        print("STATUS: UNIVERSE_IMPORTED")


if __name__ == "__main__":

    main()

