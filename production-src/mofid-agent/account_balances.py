import os
import json
import hashlib

from datetime import datetime, timezone

os.umask(0o077)

SCHEMA = """
CREATE TABLE IF NOT EXISTS account_opening_balances (
    balance_key TEXT PRIMARY KEY,
    balance_date TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    source_file TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);
"""


def normalize(value):

    if value is None:
        return ""

    return " ".join(
        str(value).strip().translate(
            str.maketrans(
                "يكة۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
                "یکه01234567890123456789"
            )
        ).split()
    )


def is_opening_balance(item):

    return (
        normalize(item.get("عنوان")) == "مانده"
        and normalize(item.get("شرح")) == "مانده نقل از قبل"
    )


def initialize(conn):

    conn.execute(SCHEMA)


def store_balance(conn, item, source):

    initialize(conn)

    payload = json.dumps(
        item,
        ensure_ascii=False,
        sort_keys=True,
        default=str,
        allow_nan=False
    )

    identity = {
        key: normalize(value)
        for key, value in item.items()
        if key != "ردیف"
    }

    key = hashlib.sha256(
        json.dumps(
            identity,
            ensure_ascii=False,
            sort_keys=True
        ).encode("utf-8")
    ).hexdigest()

    timestamp = datetime.now(
        timezone.utc
    ).isoformat()

    conn.execute(
        """
        INSERT INTO account_opening_balances (
            balance_key,
            balance_date,
            payload_json,
            source_file,
            first_seen_at,
            last_seen_at
        )
        VALUES (?, ?, ?, ?, ?, ?)

        ON CONFLICT(balance_key)
        DO UPDATE SET
            last_seen_at=excluded.last_seen_at,
            source_file=excluded.source_file
        """,
        (
            key,
            normalize(item.get("تاریخ")),
            payload,
            source,
            timestamp,
            timestamp
        )
    )


def filter_transactions(conn, records, source):

    initialize(conn)

    window = conn.execute(
        """
        SELECT mode
        FROM account_export_windows
        WHERE dataset = 'transactions'
        AND source_file = ?
        """,
        (source,)
    ).fetchone()

    if window is None:

        raise RuntimeError(
            "TRANSACTION_EXPORT_WINDOW_MISSING"
        )

    mode = window[0]

    if mode == "FULL":
        return records

    if mode != "INCREMENTAL":
        raise RuntimeError("UNKNOWN_EXPORT_MODE")

    result = []
    excluded = 0

    for item in records:

        if is_opening_balance(item):

            store_balance(
                conn,
                item,
                source
            )

            excluded += 1

        else:

            result.append(item)

    print(
        "OPENING_BALANCES_EXCLUDED:",
        excluded,
        flush=True
    )

    return result
