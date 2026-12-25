import os
import json
import sqlite3
import tempfile
from datetime import datetime, timezone

DB = "/home/mofid-agent/database/market.db"
DIR = "/var/lib/portfolio-monthly"

db = sqlite3.connect(
    f"file:{DB}?mode=ro",
    uri=True,
    timeout=15
)

db.row_factory = sqlite3.Row
db.execute("PRAGMA query_only=ON")
db.execute("BEGIN")

def rows(sql):
    result = []

    for row in db.execute(sql):
        item = dict(row)

        for key in ("payload_json", "raw_json"):
            if key in item:
                item[key] = json.loads(item[key])

        result.append(item)

    return result

data = {
    "schema_version": "2.0",
    "generated_at": datetime.now(
        timezone.utc
    ).isoformat(),

    "orders": rows("""
        SELECT
            order_id,
            order_date,
            symbol,
            status,
            payload_json,
            source_file
        FROM account_orders
    """),

    "transactions": rows("""
        SELECT
            transaction_key,
            transaction_date,
            payload_json,
            source_file
        FROM account_transactions
    """),

    "opening_balances": rows("""
        SELECT *
        FROM account_opening_balances
    """),

    "portfolio_coverage": rows("""
        SELECT
            MIN(snapshot_time) AS first_snapshot,
            MAX(snapshot_time) AS last_snapshot,
            COUNT(DISTINCT snapshot_time) AS snapshots,
            COUNT(*) AS records
        FROM portfolio_snapshots
    """)[0],

    "earliest_portfolio": rows("""
        SELECT *
        FROM portfolio_snapshots
        WHERE snapshot_time = (
            SELECT MIN(snapshot_time)
            FROM portfolio_snapshots
        )
    """),

    "export_windows": rows("""
        SELECT *
        FROM account_export_windows
        ORDER BY export_epoch DESC
        LIMIT 100
    """),

    "reconciliation": rows("""
        SELECT *
        FROM account_reconciliation
    """),

    "sync_state": rows("""
        SELECT *
        FROM account_sync_state
    """)
}

db.commit()
db.close()

fd, tmp = tempfile.mkstemp(
    prefix=".evidence-",
    dir=DIR
)

try:
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(
            data,
            f,
            ensure_ascii=False,
            separators=(",", ":")
        )

        f.flush()
        os.fsync(f.fileno())

    os.chmod(tmp, 0o640)

    os.replace(
        tmp,
        os.path.join(DIR, "evidence.json")
    )

except BaseException:
    if os.path.exists(tmp):
        os.unlink(tmp)
    raise

print(
    "EVIDENCE_EXPORT_OK",
    len(data["transactions"]),
    len(data["orders"])
)
