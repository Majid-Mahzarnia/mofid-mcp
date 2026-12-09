import os
import re
import json
import hashlib

from pathlib import Path
from datetime import datetime, timezone, date, timedelta
from zoneinfo import ZoneInfo
from collections import Counter

from openpyxl import load_workbook
from market_storage import connect
from account_balances import filter_transactions

os.umask(0o077)

ROOT = Path.home() / "reports"
HISTORY = ROOT / "history"
TEHRAN = ZoneInfo("Asia/Tehran")

FULL_START = "1380/01/01"

OVERLAP = {
    "transactions": 7,
    "trades": 30
}

TERMINAL_ORDER_STATES = {
    "انجام شده",
    "حذف شده",
    "حذف",
    "منقضی شده",
    "خطا"
}

# Edited orders are not asserted to be terminal.
# They are covered by weekly historical review.

WEEKLY_REVIEW_ORDER_STATES = {
    "ویرایش",
    "ویرایش شده"
}

HEADERS = {
    "transactions": [
        "ردیف",
        "تاریخ",
        "عنوان",
        "شرح",
        "بدهکار",
        "بستانکار",
        "مانده",
        "پیگیری"
    ],
    "trades": [
        "شماره سفارش",
        "تاریخ",
        "سمت",
        "نماد",
        "حجم",
        "قیمت",
        "حجم انجام شده",
        "وضعیت",
        "مبدا سفارش"
    ]
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS account_transactions (
    transaction_key TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    occurrence INTEGER NOT NULL,
    transaction_date TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    source_file TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS account_orders (
    order_id TEXT PRIMARY KEY,
    order_date TEXT NOT NULL,
    symbol TEXT,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    source_file TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS account_order_versions (
    version_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    source_file TEXT NOT NULL,
    UNIQUE(order_id, payload_hash)
);

CREATE TABLE IF NOT EXISTS account_imports (
    dataset TEXT NOT NULL,
    source_file TEXT NOT NULL,
    file_hash TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    source_records INTEGER NOT NULL,
    inserted_records INTEGER NOT NULL,
    updated_records INTEGER NOT NULL,
    PRIMARY KEY(dataset, source_file, file_hash)
);

CREATE TABLE IF NOT EXISTS account_sync_state (
    dataset TEXT PRIMARY KEY,
    last_record_date TEXT,
    last_import_at TEXT NOT NULL,
    source_file TEXT NOT NULL,
    records INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_account_transactions_date
ON account_transactions(transaction_date);

CREATE INDEX IF NOT EXISTS idx_account_orders_date
ON account_orders(order_date);

CREATE INDEX IF NOT EXISTS idx_account_orders_status
ON account_orders(status);
"""


def now():

    return datetime.now(timezone.utc).isoformat()


def normalize(value):

    if value is None:
        return ""

    return str(value).strip().translate(
        str.maketrans(
            "يكة۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
            "یکه01234567890123456789"
        )
    )


def encode(value):

    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        default=str,
        allow_nan=False,
        separators=(",", ":")
    )


def digest(value):

    return hashlib.sha256(
        encode(value).encode("utf-8")
    ).hexdigest()


def database():

    conn = connect()
    conn.executescript(SCHEMA)

    return conn


def date_key(value):

    match = re.search(
        r"(\d{4})[/\-](\d{1,2})[/\-](\d{1,2})",
        normalize(value)
    )

    if not match:
        return None

    y, m, d = map(int, match.groups())

    if not (
        1300 <= y <= 1600
        and 1 <= m <= 12
        and 1 <= d <= 31
    ):
        return None

    if m > 6 and d > 30:
        return None

    return f"{y:04d}/{m:02d}/{d:02d}"


def gregorian_to_jalali(value):

    gy = value.year
    gm = value.month
    gd = value.day

    offsets = [
        0, 31, 59, 90, 120, 151,
        181, 212, 243, 273, 304, 334
    ]

    gy2 = gy + 1 if gm > 2 else gy

    days = (
        355666
        + 365 * gy
        + (gy2 + 3) // 4
        - (gy2 + 99) // 100
        + (gy2 + 399) // 400
        + gd
        + offsets[gm - 1]
    )

    jy = -1595 + 33 * (days // 12053)
    days %= 12053

    jy += 4 * (days // 1461)
    days %= 1461

    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365

    if days < 186:
        jm = 1 + days // 31
        jd = 1 + days % 31
    else:
        jm = 7 + (days - 186) // 30
        jd = 1 + (days - 186) % 30

    return f"{jy:04d}/{jm:02d}/{jd:02d}"


def overlap_start(jalali_date, days):

    today = datetime.now(TEHRAN).date()

    for offset in range(0, 365 * 30):

        candidate = today - timedelta(days=offset)

        if gregorian_to_jalali(candidate) == jalali_date:

            return gregorian_to_jalali(
                candidate - timedelta(days=days)
            )

    return FULL_START


def read_history(file, dataset):

    workbook = load_workbook(
        file,
        read_only=True,
        data_only=True
    )

    try:

        rows = list(workbook.active.values)

    finally:

        workbook.close()

    if len(rows) < 2:
        raise ValueError("MISSING_HISTORY_HEADERS")

    headers = [
        normalize(v)
        for v in rows[1]
    ]

    if headers != HEADERS[dataset]:
        raise ValueError(
            "HISTORY_HEADERS_CHANGED_" + dataset
        )

    records = []

    for row in rows[2:]:

        item = dict(zip(headers, row))

        record_date = date_key(
            item.get("تاریخ")
        )

        if not record_date:
            continue

        records.append(item)

    return records


def transaction_fingerprint(item):

    # Report row number is excluded because it can
    # change when the requested date range changes.

    fields = {
        key: normalize(item.get(key))

        for key in HEADERS["transactions"]

        if key != "ردیف"
    }

    return digest(fields)


def save_transactions(conn, records, source):

    records = filter_transactions(
        conn,
        records,
        source
    )

    inserted = 0
    updated = 0

    timestamp = now()

    occurrences = Counter()

    for item in records:

        fingerprint = transaction_fingerprint(item)

        occurrences[fingerprint] += 1

        occurrence = occurrences[fingerprint]

        key = f"{fingerprint}:{occurrence}"

        existing = conn.execute(
            """
            SELECT 1
            FROM account_transactions
            WHERE transaction_key = ?
            """,
            (key,)
        ).fetchone()

        conn.execute(
            """
            INSERT INTO account_transactions (
                transaction_key,
                fingerprint,
                occurrence,
                transaction_date,
                payload_json,
                first_seen_at,
                last_seen_at,
                source_file
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)

            ON CONFLICT(transaction_key)
            DO UPDATE SET
                last_seen_at=excluded.last_seen_at,
                source_file=excluded.source_file
            """,
            (
                key,
                fingerprint,
                occurrence,
                date_key(item["تاریخ"]),
                encode(item),
                timestamp,
                timestamp,
                source
            )
        )

        if existing:
            updated += 1
        else:
            inserted += 1

    return inserted, updated


def save_orders(conn, records, source):

    inserted = 0
    updated = 0

    timestamp = now()

    seen = set()

    for item in records:

        order_id = normalize(
            item.get("شماره سفارش")
        )

        if not order_id:
            raise ValueError("ORDER_ID_MISSING")

        if order_id in seen:
            raise ValueError("DUPLICATE_ORDER_ID")

        seen.add(order_id)

        status = normalize(
            item.get("وضعیت")
        )

        if not status:
            raise ValueError("ORDER_STATUS_MISSING")

        payload = encode(item)

        payload_hash = digest(item)

        existing = conn.execute(
            """
            SELECT payload_json
            FROM account_orders
            WHERE order_id = ?
            """,
            (order_id,)
        ).fetchone()

        conn.execute(
            """
            INSERT INTO account_orders (
                order_id,
                order_date,
                symbol,
                status,
                payload_json,
                first_seen_at,
                last_seen_at,
                source_file
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)

            ON CONFLICT(order_id)
            DO UPDATE SET
                order_date=excluded.order_date,
                symbol=excluded.symbol,
                status=excluded.status,
                payload_json=excluded.payload_json,
                last_seen_at=excluded.last_seen_at,
                source_file=excluded.source_file
            """,
            (
                order_id,
                date_key(item["تاریخ"]),
                normalize(item.get("نماد")),
                status,
                payload,
                timestamp,
                timestamp,
                source
            )
        )

        conn.execute(
            """
            INSERT OR IGNORE INTO account_order_versions (
                order_id,
                payload_hash,
                status,
                payload_json,
                observed_at,
                source_file
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                order_id,
                payload_hash,
                status,
                payload,
                timestamp,
                source
            )
        )

        if existing is None:
            inserted += 1

        elif existing[0] != payload:
            updated += 1

    return inserted, updated


def import_history(conn, file, dataset):

    file = Path(file)

    file_hash = hashlib.sha256(
        file.read_bytes()
    ).hexdigest()

    existing = conn.execute(
        """
        SELECT 1
        FROM account_imports
        WHERE dataset = ?
        AND source_file = ?
        AND file_hash = ?
        """,
        (
            dataset,
            file.name,
            file_hash
        )
    ).fetchone()

    if existing:
        return

    records = read_history(
        file,
        dataset
    )

    if dataset == "transactions":

        inserted, updated = save_transactions(
            conn,
            records,
            file.name
        )

        table = "account_transactions"
        column = "transaction_date"

    else:

        inserted, updated = save_orders(
            conn,
            records,
            file.name
        )

        table = "account_orders"
        column = "order_date"

    total, latest_date = conn.execute(
        f"SELECT COUNT(*), MAX({column}) FROM {table}"
    ).fetchone()

    timestamp = now()

    conn.execute(
        """
        INSERT INTO account_imports
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            dataset,
            file.name,
            file_hash,
            timestamp,
            len(records),
            inserted,
            updated
        )
    )

    conn.execute(
        """
        INSERT INTO account_sync_state
        VALUES (?, ?, ?, ?, ?)

        ON CONFLICT(dataset)
        DO UPDATE SET
            last_record_date=excluded.last_record_date,
            last_import_at=excluded.last_import_at,
            source_file=excluded.source_file,
            records=excluded.records
        """,
        (
            dataset,
            latest_date,
            timestamp,
            file.name,
            total
        )
    )

    print(
        "ACCOUNT_SYNC:",
        dataset,
        "SOURCE_RECORDS:", len(records),
        "INSERTED:", inserted,
        "UPDATED:", updated,
        "TOTAL:", total,
        flush=True
    )


def get_start_date(dataset):

    conn = database()

    try:

        row = conn.execute(
            """
            SELECT last_record_date
            FROM account_sync_state
            WHERE dataset = ?
            """,
            (dataset,)
        ).fetchone()

        if not row or not row[0]:
            return FULL_START

        start = overlap_start(
            row[0],
            OVERLAP[dataset]
        )

        if dataset == "trades":

            orders = conn.execute(
                """
                SELECT order_date, status
                FROM account_orders
                """
            ).fetchall()

            unresolved_dates = [
                order_date
                for order_date, status in orders

                if status not in TERMINAL_ORDER_STATES
                and status not in WEEKLY_REVIEW_ORDER_STATES
            ]

            if unresolved_dates:

                start = min(
                    start,
                    min(unresolved_dates)
                )

        return max(start, FULL_START)

    finally:
        conn.close()


def load_account_history(
    transactions_file,
    trades_file
):

    conn = database()

    try:

        with conn:

            import_history(
                conn,
                transactions_file,
                "transactions"
            )

            import_history(
                conn,
                trades_file,
                "trades"
            )

            transactions = [
                json.loads(row[0])

                for row in conn.execute(
                    """
                    SELECT payload_json
                    FROM account_transactions
                    ORDER BY
                        transaction_date DESC,
                        first_seen_at DESC,
                        rowid
                    """
                )
            ]

            orders = [
                json.loads(row[0])

                for row in conn.execute(
                    """
                    SELECT payload_json
                    FROM account_orders
                    ORDER BY
                        order_date DESC,
                        order_id DESC
                    """
                )
            ]

        # Row numbers are display-only.
        # Regenerate them for the merged report.

        for index, item in enumerate(
            transactions,
            start=1
        ):

            item["ردیف"] = str(index)

        return transactions, orders

    finally:
        conn.close()


def seed():

    assert gregorian_to_jalali(
        date(2026, 12, 8)
    ) == "1405/09/17"

    assert gregorian_to_jalali(
        date(2025, 3, 21)
    ) == "1404/01/01"

    conn = database()

    try:

        for dataset in ("transactions", "trades"):

            files = sorted(
                HISTORY.glob(
                    dataset + "-history-*.xlsx"
                ),
                key=lambda p: p.name
            )

            if not files:
                raise RuntimeError(
                    "HISTORICAL_FILES_MISSING"
                )

            # Import the latest complete export.
            # Older original files remain untouched.

            with conn:

                import_history(
                    conn,
                    files[-1],
                    dataset
                )

        stats = {}

        for table in (
            "account_transactions",
            "account_orders",
            "account_order_versions",
            "account_imports",
            "account_sync_state"
        ):

            stats[table] = conn.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]

        stats["completed_orders"] = conn.execute(
            """
            SELECT COUNT(*)
            FROM account_orders
            WHERE status = ?
            """,
            ("انجام شده",)
        ).fetchone()[0]

        stats["integrity"] = conn.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        print(
            json.dumps(
                stats,
                ensure_ascii=False,
                indent=2
            )
        )

        if stats["integrity"] != "ok":
            raise RuntimeError("DATABASE_INTEGRITY_FAILED")

    finally:
        conn.close()

    for dataset in ("transactions", "trades"):

        print(
            "NEXT_START_DATE:",
            dataset,
            get_start_date(dataset)
        )


if __name__ == "__main__":
    seed()
