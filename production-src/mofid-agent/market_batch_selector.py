import os
import re
import json
import math
import time

from pathlib import Path
from collections import defaultdict, Counter
from datetime import datetime, timezone
from contextlib import closing

from market_storage import connect

os.umask(0o077)

HOME = Path.home()

PORTFOLIO = HOME / "reports/mofid-report.json"

BATCH_SIZE = 68

# MARKET_COVERAGE_OPTIMIZATION_V3

STANDARD_REFRESH_RESERVE = 24
MISSING_RETRY_SECONDS = 1800

# INDEPENDENT_FINANCIAL_COLLECTION_V95A
NEW_HISTORY_RESERVE = 8

PRIMARY_HISTORY_RESERVE = 4

MAX_PORTFOLIO_AGE_SECONDS = 86400

GROUPS = {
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
CREATE TABLE IF NOT EXISTS market_batch_state (
    isin TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    market_unit INTEGER NOT NULL,
    last_selected_epoch REAL NOT NULL,
    last_selected_at TEXT NOT NULL,
    selection_count INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS market_batch_history (
    run_id TEXT NOT NULL,
    isin TEXT NOT NULL,
    symbol TEXT NOT NULL,
    market_unit INTEGER NOT NULL,
    priority TEXT NOT NULL,
    selected_at TEXT NOT NULL,
    PRIMARY KEY (run_id, isin)
);
"""


def database():

    conn = connect()
    conn.executescript(SCHEMA)

    return conn


def normalize(value):

    return (
        str(value)
        .replace("ي", "ی")
        .replace("ك", "ک")
        .replace("\u200c", "")
        .replace(" ", "")
        .strip()
    )


def positive(value):

    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
    )


def load_holdings():

    if not PORTFOLIO.is_file():

        return set(), "UNAVAILABLE"

    try:

        data = json.loads(
            PORTFOLIO.read_text(
                encoding="utf-8"
            )
        )

        timestamp = datetime.fromisoformat(
            data["generated_at"].replace(
                "Z", "+00:00"
            )
        )

        if timestamp.tzinfo is None:

            return set(), "UNVERIFIED_TIMESTAMP"

        age = (
            datetime.now(timezone.utc)
            - timestamp
        ).total_seconds()

        if age < -300:

            return set(), "INVALID_TIMESTAMP"

        if age > MAX_PORTFOLIO_AGE_SECONDS:

            return set(), "STALE_PORTFOLIO"

        holdings = {
            normalize(item["symbol"])
            for item in data["portfolio"]
            if item.get("symbol")
            and positive(item.get("quantity"))
        }

        return holdings, "AVAILABLE"

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError
    ):

        return set(), "INVALID_PORTFOLIO"


def eligible_row(row):

    if not isinstance(row, dict):
        return False

    isin = row.get("symbolIsin")

    return (
        isinstance(isin, str)
        and re.fullmatch(
            r"[A-Z0-9]{12}",
            isin
        ) is not None
        and bool(row.get("symbolName"))
        and row.get("marketUnit") in GROUPS
        and positive(row.get("price"))
        and positive(row.get("value"))
    )


def select_batch(rows, run_id):

    import sys
    rejected = Counter()
    unique = {}

    for row in rows:

        if not eligible_row(row):
            if not isinstance(row, dict):
                rejected['invalid_row'] += 1
            elif not isinstance(row.get('symbolIsin'), str) or not re.fullmatch(r'[A-Z0-9]{12}', row['symbolIsin']):
                rejected['invalid_isin'] += 1
            elif not row.get('symbolName'):
                rejected['missing_name'] += 1
            elif row.get('marketUnit') not in GROUPS:
                rejected['unsupported_group'] += 1
            elif not positive(row.get('price')):
                rejected['invalid_price'] += 1
            else:
                rejected['invalid_value'] += 1
            continue

        isin = row["symbolIsin"]

        if (
            isin not in unique
            or row["value"] > unique[isin]["value"]
        ):

            unique[isin] = row

    print('ATLAS_BATCH_INPUT:', 'rows', len(rows), 'eligible', len(unique),
          'invalid_row', rejected['invalid_row'], 'invalid_isin', rejected['invalid_isin'],
          'missing_name', rejected['missing_name'], 'unsupported_group', rejected['unsupported_group'],
          'invalid_price', rejected['invalid_price'], 'invalid_value', rejected['invalid_value'],
          file=sys.stderr, flush=True)
    holdings, portfolio_status = load_holdings()

    name_counts = Counter(
        normalize(row["symbolName"])
        for row in unique.values()
    )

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

        selected_before = {
            row[0]: {
                "last_selected_epoch": row[1],
                "selection_count": row[2]
            }
            for row in conn.execute(
                """
                SELECT
                    isin,
                    last_selected_epoch,
                    selection_count
                FROM market_batch_state
                """
            )
        }

        standard_ids = {
            row[0]
            for row in conn.execute(
                "SELECT isin FROM global_symbol_analysis"
            )
        }

        # FINANCIAL_FRESHNESS_V96

        v96_epoch = time.time()

        v96_financial_rows = conn.execute(
            "SELECT isin, fetched_epoch "
            "FROM financial_cache"
        ).fetchall()

        financial_existing = {
            r[0] for r in v96_financial_rows
        }

        financial_ids = {
            r[0] for r in v96_financial_rows
            if isinstance(r[1], (int, float))
            and 0 <= v96_epoch - r[1] < 86400
        }

        financial_stale_ids = (
            financial_existing - financial_ids
        )

        selection_epoch = time.time()

        active_history_cooldowns = set()

        if conn.execute("""
            SELECT 1 FROM sqlite_master
            WHERE type='table'
              AND name='history_retry_state'
        """).fetchone():

            active_history_cooldowns = {
                row[0]
                for row in conn.execute("""
                    SELECT isin
                    FROM history_retry_state
                    WHERE attempted_epoch <= ?
                      AND retry_after_epoch > ?
                """, (
                    selection_epoch,
                    selection_epoch
                ))
            }

        secondary_ids = {
            row[0]
            for row in conn.execute("""
                SELECT u.isin
                FROM market_universe u
                JOIN market_universe p
                  ON p.isin=SUBSTR(u.isin,1,11)||'1'
                WHERE u.asset_group='EQUITY'
                  AND p.asset_group='EQUITY'
                  AND SUBSTR(u.isin,-1)='3'
                  AND u.symbol=p.symbol||'3'
                  AND u.company=p.company
                  AND p.company<>''
            """)
        }

        def history_priority(row):

            isin = row["symbolIsin"]

            if (
                row["marketUnit"] == 1
                and isin.endswith("1")
            ):
                return 0

            if isin in secondary_ids:
                return 2

            return 1

        selected = []
        selected_ids = set()
        priorities = {}

        def add(row, priority):

            isin = row["symbolIsin"]

            if (
                isin in selected_ids
                or len(selected) >= BATCH_SIZE
            ):

                return False

            selected.append(row)
            selected_ids.add(isin)
            priorities[isin] = priority

            return True

        # Priority 1: portfolio holdings.

        held_rows = []

        for row in unique.values():

            name = normalize(
                row["symbolName"]
            )

            if name not in holdings:
                continue

            if name_counts[name] != 1:

                print(
                    "AMBIGUOUS_HOLDING:",
                    row["symbolName"]
                )

                continue

            held_rows.append(row)

        held_rows.sort(
            key=lambda row: row["value"],
            reverse=True
        )

        for row in held_rows:

            add(row, "PORTFOLIO")

        # Priority 2: missing standard analysis.

        coverage_limit = BATCH_SIZE - STANDARD_REFRESH_RESERVE

        queues = defaultdict(list)

        for row in unique.values():

            isin = row["symbolIsin"]

            if isin in selected_ids:
                continue

            if isin in standard_ids:
                continue

            previous = selected_before.get(isin, {})

            last_selected = previous.get(
                "last_selected_epoch", 0
            )

            if (
                last_selected
                and selection_epoch - last_selected
                < MISSING_RETRY_SECONDS
            ):
                continue

            queues[row["marketUnit"]].append(row)

        for queue in queues.values():

            queue.sort(
                key=lambda row: (
                    0 if history.get(
                        row["symbolIsin"], 0
                    ) >= 60 else 1,

                    history_priority(row)
                        if history.get(
                            row["symbolIsin"], 0
                        ) < 60 else 0,

                    row["symbolIsin"]
                        in active_history_cooldowns,

                    selected_before.get(
                        row["symbolIsin"], {}
                    ).get("last_selected_epoch", 0),

                    -row["value"],
                    row["symbolIsin"]
                )
            )


        # STANDARD_ANALYSIS_PRIORITY_V4

        # Give missing history a bounded share
        # of the existing coverage budget.

        history_reserved = 0

        history_target = min(
            NEW_HISTORY_RESERVE,
            max(0, coverage_limit - len(selected))
        )

        primary_candidates = [
            row for row in queues.get(1, [])
            if row["symbolIsin"].endswith("1")
            and history.get(row["symbolIsin"], 0) < 60
            and row["symbolIsin"]
                not in active_history_cooldowns
        ]

        primary_candidates.sort(
            key=lambda row: (
                selected_before.get(
                    row["symbolIsin"], {}
                ).get("last_selected_epoch", 0),
                -row["value"],
                row["symbolIsin"]
            )
        )

        primary_selected = 0

        for row in primary_candidates:

            if primary_selected >= min(
                PRIMARY_HISTORY_RESERVE,
                history_target
            ):
                break

            if add(row, "PRIMARY_HISTORY_PRIORITY"):

                queues[1].remove(row)
                history_reserved += 1
                primary_selected += 1

        import sys

        print(
            "PRIMARY_HISTORY_RESERVED:",
            primary_selected,
            file=sys.stderr,
            flush=True
        )

        while history_reserved < history_target:

            progress = False

            for unit in GROUPS:

                queue = queues.get(unit, [])

                candidate = next(
                    (
                        row for row in queue
                        if history.get(
                            row["symbolIsin"], 0
                        ) < 60
                        and row["symbolIsin"]
                            not in selected_ids
                        and row["symbolIsin"]
                            not in active_history_cooldowns
                    ),
                    None
                )

                if candidate is None:
                    continue

                if add(candidate, "V95_NEW_HISTORY"):

                    queue.remove(candidate)
                    history_reserved += 1
                    progress = True

                if history_reserved >= history_target:
                    break

            if not progress:
                break

        ready_missing = [
            row
            for queue in queues.values()
            for row in queue
            if history.get(
                row["symbolIsin"], 0
            ) >= 60
        ]

        ready_missing.sort(
            key=lambda row: (
                0 if row["symbolIsin"]
                    not in financial_ids else 1,
                selected_before.get(
                    row["symbolIsin"], {}
                ).get("last_selected_epoch", 0),
                -row["value"],
                row["symbolIsin"]
            )
        )

        import sys

        print(
            "V95_HISTORY_RESERVED:",
            history_reserved,
            "FINANCIAL_MISSING:",
            sum(
                row["symbolIsin"]
                    not in financial_ids
                for row in ready_missing
            ),
            file=sys.stderr,
            flush=True
        )

        print(
            "V96_FINANCIAL_PRIORITY:",
            "NEW",
            sum(
                row["symbolIsin"] not in financial_existing
                for row in ready_missing
            ),
            "STALE",
            sum(
                row["symbolIsin"] in financial_stale_ids
                for row in ready_missing
            ),
            file=sys.stderr,
            flush=True
        )

        ready_selected = 0

        for row in ready_missing:

            if len(selected) >= coverage_limit:
                break

            if add(row, "READY_STANDARD_FIRST"):
                ready_selected += 1

        # Remove selected rows before normal rotation.

        for unit in list(queues):

            queues[unit] = [
                row for row in queues[unit]
                if row["symbolIsin"]
                not in selected_ids
            ]

        print(
            "STANDARD_PRIORITY_V4:",
            "HISTORY_READY",
            len(ready_missing),
            "SELECTED",
            ready_selected,
            file=sys.stderr,
            flush=True
        )

        while len(selected) < coverage_limit:

            progress = False

            for unit in GROUPS:

                queue = queues.get(unit, [])

                if not queue:
                    continue

                row = queue.pop(0)
                isin = row["symbolIsin"]

                priority = (
                    "MISSING_STANDARD"
                    if history.get(isin, 0) >= 60
                    else "NEW_HISTORY"
                )

                if add(row, priority):
                    progress = True

                if len(selected) >= coverage_limit:
                    break

            if not progress:
                break


        # Priority 3: least recently selected
        # symbols, including previous failures.

        remaining = [
            row for row in unique.values()
            if row["symbolIsin"] not in selected_ids
        ]

        remaining = [
            row for row in remaining
            if (
                row["symbolIsin"] in standard_ids
                or selection_epoch
                - selected_before.get(
                    row["symbolIsin"], {}
                ).get("last_selected_epoch", 0)
                >= MISSING_RETRY_SECONDS
            )
        ]

        remaining.sort(
            key=lambda row: (
                0 if row["symbolIsin"]
                in standard_ids else 1,

                selected_before.get(
                    row["symbolIsin"], {}
                ).get(
                    "last_selected_epoch", 0
                ),
                -row["value"],
                row["symbolIsin"]
            )
        )

        for row in remaining:

            if len(selected) >= BATCH_SIZE:
                break

            add(row, "ROTATING_REFRESH")

        retry_deferred = sum(
            isin not in standard_ids and selection_epoch - selected_before.get(isin, {}).get('last_selected_epoch', 0) < MISSING_RETRY_SECONDS
            for isin in unique
        )
        print('ATLAS_BATCH_COVERAGE:', 'history_ready', sum(history.get(i, 0) >= 60 for i in unique),
              'standard', sum(i in standard_ids for i in unique), 'retry_deferred', retry_deferred,
              'history_cooldown', sum(i in active_history_cooldowns for i in unique),
              'selected', len(selected), file=sys.stderr, flush=True)
        now = datetime.now(timezone.utc)

        observed_at = now.isoformat()

        epoch = now.timestamp()

        with conn:

            for row in selected:

                isin = row["symbolIsin"]

                conn.execute(
                    """
                    INSERT INTO market_batch_state (
                        isin,
                        symbol,
                        market_unit,
                        last_selected_epoch,
                        last_selected_at,
                        selection_count
                    )
                    VALUES (?, ?, ?, ?, ?, 1)
                    ON CONFLICT(isin)
                    DO UPDATE SET
                        symbol=excluded.symbol,
                        market_unit=excluded.market_unit,
                        last_selected_epoch=
                            excluded.last_selected_epoch,
                        last_selected_at=
                            excluded.last_selected_at,
                        selection_count=
                            market_batch_state.selection_count + 1
                    """,
                    (
                        isin,
                        row["symbolName"],
                        row["marketUnit"],
                        epoch,
                        observed_at
                    )
                )

                conn.execute(
                    """
                    INSERT OR REPLACE
                    INTO market_batch_history (
                        run_id,
                        isin,
                        symbol,
                        market_unit,
                        priority,
                        selected_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        isin,
                        row["symbolName"],
                        row["marketUnit"],
                        priorities[isin],
                        observed_at
                    )
                )

    eligible_holdings = {
        normalize(row["symbolName"])
        for row in held_rows
    }

    print(
        "\n========== BATCH SELECTION =========="
    )

    print("ELIGIBLE_UNIVERSE:", len(unique))
    print("BATCH_LIMIT:", BATCH_SIZE)
    print("SELECTED:", len(selected))

    import sys

    print(
        "COVERAGE_OPTIMIZATION:",
        "SELECTED", len(selected),
        "MISSING_STANDARD",
        sum(
            row["symbolIsin"] not in standard_ids
            for row in selected
        ),
        "EXISTING_STANDARD",
        sum(
            row["symbolIsin"] in standard_ids
            for row in selected
        ),
        file=sys.stderr,
        flush=True
    )
    print("PORTFOLIO_STATUS:", portfolio_status)
    print("PORTFOLIO_HOLDINGS:", len(holdings))
    print("ELIGIBLE_HOLDINGS:", len(eligible_holdings))

    print(
        "PRIORITY_COUNTS:",
        json.dumps(
            dict(
                Counter(
                    priorities.values()
                )
            )
        )
    )

    for row in selected:

        isin = row["symbolIsin"]

        if priorities[isin] == "PORTFOLIO":

            print(
                "PORTFOLIO_PRIORITY:",
                row["symbolName"],
                isin
            )

    for symbol in sorted(
        holdings - eligible_holdings
    ):

        print(
            "PORTFOLIO_NOT_ELIGIBLE:",
            symbol
        )

    for unit, count in sorted(
        Counter(
            row["marketUnit"]
            for row in selected
        ).items()
    ):

        print(
            "SELECTED_GROUP:",
            GROUPS[unit],
            count
        )

    return selected


def status():

    with closing(database()) as conn:

        print(
            "BATCH_SELECTED_SYMBOLS:",
            conn.execute(
                """
                SELECT COUNT(*)
                FROM market_batch_state
                """
            ).fetchone()[0]
        )

        print(
            "BATCH_HISTORY_RECORDS:",
            conn.execute(
                """
                SELECT COUNT(*)
                FROM market_batch_history
                """
            ).fetchone()[0]
        )

        print(
            "VERIFIED_HISTORY_SYMBOLS:",
            conn.execute(
                """
                SELECT COUNT(DISTINCT isin)
                FROM daily_candles
                WHERE adjusted = 1
                """
            ).fetchone()[0]
        )

        print(
            "DATABASE_INTEGRITY:",
            conn.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]
        )


if __name__ == "__main__":

    status()

