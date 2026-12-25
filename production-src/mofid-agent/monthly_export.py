import os
import json
import sqlite3
import tempfile
from pathlib import Path
from datetime import datetime, timezone

DB = "/home/mofid-agent/database/market.db"
DEST = Path("/var/lib/portfolio-monthly")

QUERIES = {
    "transactions": """
        SELECT transaction_key, transaction_date, payload_json
        FROM account_transactions
    """,
    "opening_balances": """
        SELECT balance_date, payload_json
        FROM account_opening_balances
    """,
    "portfolio": """
        SELECT snapshot_time, symbol, raw_json
        FROM portfolio_snapshots
    """,
    "asset_groups": """
        SELECT DISTINCT symbol, asset_group
        FROM instruments
        WHERE asset_group IS NOT NULL
    """,
    "reconciliation": """
        SELECT dataset, last_success_at,
               source_records, local_records, review_status
        FROM account_reconciliation
    """,
    "sync_state": """
        SELECT dataset, last_record_date,
               last_import_at, records
        FROM account_sync_state
    """,
    "export_windows": """
        SELECT dataset, requested_start,
               requested_end, mode, processed
        FROM account_export_windows
    """
}

def main():
    result = {
        "schema_version": "1.1",
        "currency": "IRR",
        "generated_at": datetime.now(timezone.utc).isoformat()
    }

    with sqlite3.connect(
        f"file:{DB}?mode=ro", uri=True, timeout=15
    ) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN")

        for key, query in QUERIES.items():
            rows = []
            for row in conn.execute(query):
                item = dict(row)
                for field in ("payload_json", "raw_json"):
                    if field in item:
                        item["payload"] = json.loads(item.pop(field))
                rows.append(item)
            result[key] = rows

    fd, temp = tempfile.mkstemp(prefix=".monthly-", dir=DEST)

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())

        os.chmod(temp, 0o640)
        os.replace(temp, DEST / "snapshot.json")
    finally:
        if os.path.exists(temp):
            os.unlink(temp)

    print(
        "MONTHLY_EXPORT_OK",
        len(result["transactions"]),
        len(result["portfolio"])
    )

if __name__ == "__main__":
    main()
