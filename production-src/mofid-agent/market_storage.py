import os
import json
import math
import sqlite3
import re
import hashlib

from pathlib import Path
from datetime import datetime, timezone

os.umask(0o077)

HOME = Path.home()
MARKET = HOME / "market"
DATABASE = HOME / "database" / "market.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS instruments (
    isin TEXT PRIMARY KEY,
    symbol TEXT,
    company TEXT,
    asset_group TEXT,
    market_unit INTEGER,
    sector INTEGER,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_candles (
    isin TEXT NOT NULL,
    candle_time INTEGER NOT NULL,
    adjusted INTEGER NOT NULL,
    open REAL NOT NULL,
    high REAL NOT NULL,
    low REAL NOT NULL,
    close REAL NOT NULL,
    volume REAL NOT NULL,
    imported_at TEXT NOT NULL,
    source_file TEXT NOT NULL,
    PRIMARY KEY (isin, candle_time, adjusted),
    FOREIGN KEY (isin) REFERENCES instruments(isin)
);

CREATE TABLE IF NOT EXISTS market_snapshots (
    isin TEXT NOT NULL,
    snapshot_time TEXT NOT NULL,
    closing_price REAL,
    last_price REAL,
    trade_value REAL,
    last_trade_date TEXT,
    liquidity_percentile REAL,
    PRIMARY KEY (isin, snapshot_time)
);

CREATE TABLE IF NOT EXISTS financial_history (
    isin TEXT NOT NULL,
    snapshot_time TEXT NOT NULL,
    eps REAL,
    pe REAL,
    gpe REAL,
    dps REAL,
    average_volume_30 REAL,
    average_volume_90 REAL,
    raw_json TEXT,
    PRIMARY KEY (isin, snapshot_time)
);

CREATE TABLE IF NOT EXISTS fund_nav (
    isin TEXT NOT NULL,
    snapshot_time TEXT NOT NULL,
    nav_date TEXT,
    nav_cancel REAL,
    nav_issuance REAL,
    market_price REAL,
    premium_percent REAL,
    PRIMARY KEY (isin, snapshot_time)
);

CREATE TABLE IF NOT EXISTS technical_indicators (
    isin TEXT NOT NULL,
    snapshot_time TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    PRIMARY KEY (isin, snapshot_time)
);

CREATE TABLE IF NOT EXISTS scan_runs (
    run_id TEXT PRIMARY KEY,
    generated_at TEXT NOT NULL,
    market_rows INTEGER,
    deep_candidates INTEGER,
    analyzed INTEGER,
    skipped INTEGER,
    raw_json TEXT
);

CREATE TABLE IF NOT EXISTS opportunity_history (
    run_id TEXT NOT NULL,
    horizon TEXT NOT NULL,
    asset_group TEXT NOT NULL,
    isin TEXT NOT NULL,
    score REAL,
    rank INTEGER,
    raw_json TEXT NOT NULL,
    PRIMARY KEY (run_id, horizon, isin)
);

CREATE TABLE IF NOT EXISTS sync_state (
    isin TEXT NOT NULL,
    dataset TEXT NOT NULL,
    last_record_time INTEGER,
    last_success_at TEXT,
    status TEXT NOT NULL,
    PRIMARY KEY (isin, dataset)
);

CREATE TABLE IF NOT EXISTS imported_files (
    file_path TEXT NOT NULL,
    file_hash TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    records INTEGER,
    PRIMARY KEY (file_path, file_hash)
);

CREATE TABLE IF NOT EXISTS portfolio_snapshots (
    snapshot_time TEXT NOT NULL,
    symbol TEXT NOT NULL,
    quantity REAL,
    market_value REAL,
    total_profit REAL,
    raw_json TEXT NOT NULL,
    PRIMARY KEY (snapshot_time, symbol)
);

CREATE INDEX IF NOT EXISTS idx_candle_time
ON daily_candles(candle_time);

CREATE INDEX IF NOT EXISTS idx_snapshot_time
ON market_snapshots(snapshot_time);

CREATE INDEX IF NOT EXISTS idx_opportunity_score
ON opportunity_history(horizon, score DESC);
"""

def now():

    return datetime.now(timezone.utc).isoformat()


def connect():

    conn = sqlite3.connect(
        DATABASE,
        timeout=30
    )

    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")

    conn.executescript(SCHEMA)

    return conn


def read_json(path):

    return json.loads(
        path.read_text(encoding="utf-8")
    )


def encode(value):

    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False
    )


def number(value):

    if isinstance(value, bool):
        return None

    if not isinstance(value, (int, float)):
        return None

    if not math.isfinite(value):
        return None

    return value


def file_hash(path):

    digest = hashlib.sha256()

    with path.open("rb") as stream:

        for block in iter(
            lambda: stream.read(1024 * 1024),
            b""
        ):
            digest.update(block)

    return digest.hexdigest()


def already_imported(conn, path, digest):

    return conn.execute(
        """
        SELECT 1
        FROM imported_files
        WHERE file_path = ?
        AND file_hash = ?
        """,
        (str(path), digest)
    ).fetchone() is not None


def mark_imported(conn, path, digest, count):

    conn.execute(
        """
        INSERT OR IGNORE INTO imported_files
        VALUES (?, ?, ?, ?)
        """,
        (
            str(path),
            digest,
            now(),
            count
        )
    )


def instrument(conn, isin, timestamp, item=None):

    item = item or {}

    conn.execute(
        """
        INSERT INTO instruments (
            isin,
            symbol,
            company,
            asset_group,
            market_unit,
            sector,
            first_seen,
            last_seen
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)

        ON CONFLICT(isin) DO UPDATE SET
            symbol=COALESCE(
                excluded.symbol,
                instruments.symbol
            ),
            company=COALESCE(
                excluded.company,
                instruments.company
            ),
            asset_group=COALESCE(
                excluded.asset_group,
                instruments.asset_group
            ),
            market_unit=COALESCE(
                excluded.market_unit,
                instruments.market_unit
            ),
            sector=COALESCE(
                excluded.sector,
                instruments.sector
            ),
            first_seen=MIN(
                instruments.first_seen,
                excluded.first_seen
            ),
            last_seen=MAX(
                instruments.last_seen,
                excluded.last_seen
            )

        WHERE excluded.last_seen >= instruments.last_seen
        OR instruments.symbol IS NULL
        """,
        (
            isin,
            item.get("symbol"),
            item.get("company"),
            item.get("group"),
            item.get("market_unit"),
            item.get("sector"),
            timestamp,
            timestamp
        )
    )


def import_scan(conn, path):

    digest = file_hash(path)

    if already_imported(conn, path, digest):
        return 0

    data = read_json(path)

    if not isinstance(data, dict):
        return 0

    if not all(
        key in data
        for key in (
            "run_id",
            "generated_at",
            "details",
            "rankings"
        )
    ):
        return 0

    run_id = data["run_id"]
    timestamp = data["generated_at"]

    conn.execute(
        """
        INSERT OR IGNORE INTO scan_runs
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            timestamp,
            data.get("market_rows"),
            data.get("deep_candidates"),
            data.get("analyzed"),
            data.get("skipped"),
            encode(data)
        )
    )

    count = 0

    for item in data["details"]:

        isin = item.get("isin")

        if not isin:
            continue

        instrument(conn, isin, timestamp, item)

        conn.execute(
            """
            INSERT OR IGNORE INTO market_snapshots
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                isin,
                timestamp,
                number(item.get("closing_price")),
                number(item.get("last_price")),
                number(item.get("trade_value")),
                item.get("last_trade_date"),
                number(item.get("liquidity_percentile"))
            )
        )

        financial = item.get("financial") or {}

        if financial:

            conn.execute(
                """
                INSERT OR IGNORE INTO financial_history
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    isin,
                    timestamp,
                    number(financial.get("eps")),
                    number(financial.get("pe")),
                    number(financial.get("gpe")),
                    number(financial.get("dpsValue")),
                    number(financial.get("averageVolume30")),
                    number(financial.get("averageVolume90")),
                    encode(financial)
                )
            )

        technical = item.get("technical") or {}

        if technical:

            conn.execute(
                """
                INSERT OR IGNORE INTO technical_indicators
                VALUES (?, ?, ?)
                """,
                (
                    isin,
                    timestamp,
                    encode(technical)
                )
            )

        count += 1

    for horizon, groups in data["rankings"].items():

        for group, rows in groups.items():

            for item in rows:

                isin = item.get("isin")

                if not isin:
                    continue

                conn.execute(
                    """
                    INSERT OR IGNORE INTO opportunity_history
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        horizon,
                        group,
                        isin,
                        number(item.get("score")),
                        item.get("rank"),
                        encode(item)
                    )
                )

    mark_imported(conn, path, digest, count)

    return count


def find_chart(value, depth=0):

    if depth > 5:
        return None

    if not isinstance(value, dict):
        return None

    keys = ("t", "o", "h", "l", "c", "v")

    if all(
        isinstance(value.get(key), list)
        for key in keys
    ):
        return value

    for child in value.values():

        if isinstance(child, dict):

            result = find_chart(child, depth + 1)

            if result is not None:
                return result

    return None


def import_chart(conn, path):

    digest = file_hash(path)

    if already_imported(conn, path, digest):
        return 0

    data = read_json(path)
    chart = find_chart(data)

    if chart is None:
        return 0

    # Accept only a uniquely identifiable instrument.
    matches = set(
        re.findall(
            r"(?<![A-Z0-9])IR[A-Z0-9]{10}(?![A-Z0-9])",
            str(path).upper()
        )
    )

    if len(matches) != 1:

        print(
            "SKIP_UNIDENTIFIED_CHART:",
            path.name
        )

        return 0

    isin = next(iter(matches))

    keys = ("t", "o", "h", "l", "c", "v")

    lengths = {
        len(chart[key])
        for key in keys
    }

    if len(lengths) != 1:
        return 0

    timestamp = now()

    instrument(conn, isin, timestamp)

    records = []

    for row in zip(
        chart["t"],
        chart["o"],
        chart["h"],
        chart["l"],
        chart["c"],
        chart["v"]
    ):

        if any(
            number(value) is None
            for value in row
        ):
            continue

        t, o, h, l, c, v = row

        if (
            t <= 0
            or min(o, h, l, c) <= 0
            or v < 0
            or h < max(o, l, c)
            or l > min(o, h, c)
        ):
            continue

        records.append((
            isin,
            int(t),
            -1,
            o,
            h,
            l,
            c,
            v,
            timestamp,
            str(path)
        ))

    if not records:
        return 0

    # adjusted=-1 means adjustment provenance is
    # not yet verified. Never mix with adjusted data.

    conn.executemany(
        """
        INSERT OR IGNORE INTO daily_candles
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        records
    )

    mark_imported(
        conn,
        path,
        digest,
        len(records)
    )

    return len(records)


def import_portfolio(conn):

    path = HOME / "reports" / "mofid-report.json"

    if not path.is_file():
        return 0

    data = read_json(path)

    timestamp = data.get("generated_at")

    if not timestamp:
        return 0

    count = 0

    for item in data.get("portfolio", []):

        symbol = item.get("symbol")

        if not symbol:
            continue

        conn.execute(
            """
            INSERT OR IGNORE INTO portfolio_snapshots
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                timestamp,
                symbol,
                number(item.get("quantity")),
                number(item.get("market_value")),
                number(item.get("total_profit")),
                encode(item)
            )
        )

        count += 1

    return count


def statistics(conn):

    tables = [
        "instruments",
        "daily_candles",
        "market_snapshots",
        "financial_history",
        "fund_nav",
        "technical_indicators",
        "scan_runs",
        "opportunity_history",
        "portfolio_snapshots",
        "sync_state",
        "imported_files"
    ]

    result = {}

    for table in tables:

        result[table] = conn.execute(
            f"SELECT COUNT(*) FROM {table}"
        ).fetchone()[0]

    result["symbols_with_history"] = conn.execute(
        """
        SELECT COUNT(DISTINCT isin)
        FROM daily_candles
        """
    ).fetchone()[0]

    result["history_by_adjustment"] = [
        {
            "adjusted": row[0],
            "records": row[1]
        }
        for row in conn.execute(
            """
            SELECT adjusted, COUNT(*)
            FROM daily_candles
            GROUP BY adjusted
            """
        )
    ]

    result["history_range"] = conn.execute(
        """
        SELECT
            datetime(MIN(candle_time), 'unixepoch'),
            datetime(MAX(candle_time), 'unixepoch')
        FROM daily_candles
        """
    ).fetchone()

    result["integrity"] = conn.execute(
        "PRAGMA integrity_check"
    ).fetchone()[0]

    return result


def migrate():

    with connect() as conn:

        scan_count = 0
        chart_count = 0
        errors = []

        files = sorted(
            MARKET.rglob("*.json")
        )

        print("JSON_FILES_FOUND:", len(files))

        # Import scan reports first.
        for path in files:

            try:

                with conn:
                    scan_count += import_scan(conn, path)

            except Exception as exc:

                errors.append({
                    "file": path.name,
                    "error": type(exc).__name__
                })

        # Import locally stored OHLCV data.
        for path in files:

            try:

                with conn:
                    chart_count += import_chart(conn, path)

            except Exception as exc:

                errors.append({
                    "file": path.name,
                    "error": type(exc).__name__
                })

        with conn:
            portfolio_count = import_portfolio(conn)

        print("SCAN_RECORDS_IMPORTED:", scan_count)
        print("CANDLE_RECORDS_PROCESSED:", chart_count)
        print("PORTFOLIO_RECORDS_IMPORTED:", portfolio_count)

        print("========== DATABASE STATISTICS ==========")

        print(
            json.dumps(
                statistics(conn),
                indent=2,
                ensure_ascii=False
            )
        )

        print("IMPORT_ERRORS:", len(errors))

        for error in errors[:20]:
            print(encode(error))

        if statistics(conn)["integrity"] != "ok":
            raise RuntimeError("Database integrity failure")


if __name__ == "__main__":
    migrate()
