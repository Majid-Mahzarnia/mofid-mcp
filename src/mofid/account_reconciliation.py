import os
import json
import time
import sqlite3

from pathlib import Path
from datetime import datetime, timezone

os.umask(0o077)

DATABASE = (
    Path.home() / "database" / "market.db"
)

FULL_START = "1380/01/01"

INTERVAL = 7 * 86400

DATASETS = (
    "transactions",
    "trades"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS account_reconciliation (
    dataset TEXT PRIMARY KEY,
    last_success_epoch REAL NOT NULL,
    last_success_at TEXT NOT NULL,
    source_file TEXT NOT NULL,
    source_records INTEGER NOT NULL,
    local_records INTEGER NOT NULL,
    review_status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS account_export_windows (
    dataset TEXT NOT NULL,
    source_file TEXT NOT NULL,
    requested_start TEXT NOT NULL,
    requested_end TEXT NOT NULL,
    export_epoch REAL NOT NULL,
    mode TEXT NOT NULL,
    processed INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (dataset, source_file)
);

CREATE TABLE IF NOT EXISTS account_reconciliation_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset TEXT NOT NULL,
    source_file TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    source_records INTEGER NOT NULL,
    local_records INTEGER NOT NULL,
    status TEXT NOT NULL,
    UNIQUE(dataset, source_file)
);
"""


def now():

    return datetime.now(timezone.utc).isoformat()


def connect():

    conn = sqlite3.connect(
        DATABASE,
        timeout=30
    )

    conn.execute(
        "PRAGMA busy_timeout=30000"
    )

    conn.executescript(SCHEMA)

    return conn


def validate_dataset(dataset):

    if dataset not in DATASETS:
        raise ValueError("INVALID_DATASET")


def reconciliation_due(dataset):

    validate_dataset(dataset)

    conn = connect()

    try:

        row = conn.execute(
            """
            SELECT last_success_epoch
            FROM account_reconciliation
            WHERE dataset = ?
            """,
            (dataset,)
        ).fetchone()

        if row is None:
            return True

        age = time.time() - row[0]

        return age < 0 or age >= INTERVAL

    finally:
        conn.close()


def choose_start(dataset, incremental_start):

    validate_dataset(dataset)

    if reconciliation_due(dataset):

        print(
            "EXPORT_MODE:",
            dataset,
            "WEEKLY_RECONCILIATION",
            flush=True
        )

        return FULL_START

    print(
        "EXPORT_MODE:",
        dataset,
        "INCREMENTAL",
        flush=True
    )

    return incremental_start


def register_export(
    dataset,
    source_file,
    requested_start,
    requested_end
):

    validate_dataset(dataset)

    mode = (
        "FULL"
        if requested_start == FULL_START
        else "INCREMENTAL"
    )

    conn = connect()

    try:

        with conn:

            conn.execute(
                """
                INSERT INTO account_export_windows (
                    dataset,
                    source_file,
                    requested_start,
                    requested_end,
                    export_epoch,
                    mode,
                    processed
                )
                VALUES (?, ?, ?, ?, ?, ?, 0)

                ON CONFLICT(dataset, source_file)
                DO NOTHING
                """,
                (
                    dataset,
                    Path(source_file).name,
                    requested_start,
                    requested_end,
                    time.time(),
                    mode
                )
            )

    finally:
        conn.close()


def mark_processed(
    transactions_file,
    trades_file
):

    sources = {
        "transactions": Path(transactions_file).name,
        "trades": Path(trades_file).name
    }

    conn = connect()

    try:

        with conn:

            for dataset, source in sources.items():

                window = conn.execute(
                    """
                    SELECT
                        mode,
                        export_epoch,
                        processed

                    FROM account_export_windows

                    WHERE dataset = ?
                    AND source_file = ?
                    """,
                    (dataset, source)
                ).fetchone()

                if window is None:
                    continue

                mode, exported_at, processed = window

                if processed:
                    continue

                imported = conn.execute(
                    """
                    SELECT source_records
                    FROM account_imports
                    WHERE dataset = ?
                    AND source_file = ?
                    ORDER BY imported_at DESC
                    LIMIT 1
                    """,
                    (dataset, source)
                ).fetchone()

                if imported is None:

                    raise RuntimeError(
                        "EXPORT_NOT_IMPORTED_" + dataset
                    )

                source_records = imported[0]

                table = (
                    "account_transactions"
                    if dataset == "transactions"
                    else "account_orders"
                )

                local_records = conn.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]

                if mode == "FULL":

                    review_status = (
                        "COUNTS_MATCH"
                        if source_records == local_records
                        else "COUNT_DIFFERENCE_REVIEW"
                    )

                    conn.execute(
                        """
                        INSERT INTO
                            account_reconciliation_events (
                                dataset,
                                source_file,
                                observed_at,
                                source_records,
                                local_records,
                                status
                            )
                        VALUES (?, ?, ?, ?, ?, ?)

                        ON CONFLICT(dataset, source_file)
                        DO NOTHING
                        """,
                        (
                            dataset,
                            source,
                            now(),
                            source_records,
                            local_records,
                            review_status
                        )
                    )

                    if review_status == "COUNTS_MATCH":

                        conn.execute(
                            """
                            INSERT INTO
                                account_reconciliation
                            VALUES (?, ?, ?, ?, ?, ?, ?)

                            ON CONFLICT(dataset)
                            DO UPDATE SET
                                last_success_epoch =
                                    excluded.last_success_epoch,
                                last_success_at =
                                    excluded.last_success_at,
                                source_file =
                                    excluded.source_file,
                                source_records =
                                    excluded.source_records,
                                local_records =
                                    excluded.local_records,
                                review_status =
                                    excluded.review_status
                            """,
                            (
                                dataset,
                                exported_at,
                                now(),
                                source,
                                source_records,
                                local_records,
                                review_status
                            )
                        )

                    print(
                        "RECONCILIATION:",
                        dataset,
                        review_status,
                        "SOURCE:", source_records,
                        "LOCAL:", local_records,
                        flush=True
                    )

                conn.execute(
                    """
                    UPDATE account_export_windows
                    SET processed = 1

                    WHERE dataset = ?
                    AND source_file = ?
                    """,
                    (dataset, source)
                )

    finally:
        conn.close()


def status():

    conn = connect()

    try:

        for dataset in DATASETS:

            row = conn.execute(
                """
                SELECT
                    last_success_at,
                    source_records,
                    local_records,
                    review_status

                FROM account_reconciliation

                WHERE dataset = ?
                """,
                (dataset,)
            ).fetchone()

            print(
                "DATASET:", dataset,
                "LAST_REVIEW:", row,
                "DUE:", reconciliation_due(dataset)
            )

        print(
            "DATABASE_INTEGRITY:",
            conn.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]
        )

    finally:
        conn.close()


if __name__ == "__main__":
    status()
