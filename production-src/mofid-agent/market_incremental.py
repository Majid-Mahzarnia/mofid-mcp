import os
import sys
import re
import json
import math
import time

from pathlib import Path
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from market_storage import (
    connect,
    instrument,
    now
)

os.umask(0o077)

HOME = Path.home()
MARKET = HOME / "market"

TEHRAN = ZoneInfo("Asia/Tehran")

OVERLAP_DAYS = 7
FINANCIAL_TTL = 86400

FIELDS = ("t", "o", "h", "l", "c", "v")

SCHEMA = """
CREATE TABLE IF NOT EXISTS financial_cache (
    isin TEXT PRIMARY KEY,
    fetched_epoch REAL NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS incremental_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    isin TEXT NOT NULL,
    dataset TEXT NOT NULL,
    action TEXT NOT NULL,
    records INTEGER,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_incremental_run
ON incremental_events(run_id, dataset, action);
"""

def database():

    conn = connect()
    conn.executescript(SCHEMA)

    return conn

def valid_number(value):

    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )

def candle_rows(chart):

    if not isinstance(chart, dict):
        raise ValueError("INVALID_CHART_OBJECT")

    if chart.get("s") != "ok":
        raise ValueError("INVALID_CHART_STATUS")

    if not all(
        isinstance(chart.get(field), list)
        for field in FIELDS
    ):
        raise ValueError("INVALID_CHART_FIELDS")

    lengths = {
        len(chart[field])
        for field in FIELDS
    }

    if len(lengths) != 1:
        raise ValueError("CHART_LENGTH_MISMATCH")

    result = []
    previous_time = 0

    for row in zip(
        *(chart[field] for field in FIELDS)
    ):

        if not all(valid_number(v) for v in row):
            raise ValueError("INVALID_CANDLE_NUMBER")

        t, o, h, l, c, v = row

        if (
            t != int(t)
            or t <= previous_time
            or min(o, h, l, c) <= 0
            or v < 0
            or h < max(o, l, c)
            or l > min(o, h, c)
        ):
            raise ValueError("INVALID_CANDLE")

        previous_time = int(t)

        result.append((
            int(t), o, h, l, c, v
        ))

    dates = [
        datetime.fromtimestamp(row[0], TEHRAN).date()
        for row in result
    ]

    if len(dates) != len(set(dates)):
        raise ValueError("DUPLICATE_DAILY_CANDLE")

    return result

def chart_object(rows):

    result = {"s": "ok"}

    for index, field in enumerate(FIELDS):

        result[field] = [
            row[index]
            for row in rows
        ]

    return result

def event(
    conn,
    run_id,
    isin,
    dataset,
    action,
    records
):

    conn.execute(
        """
        INSERT INTO incremental_events (
            run_id, isin, dataset,
            action, records, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            isin,
            dataset,
            action,
            records,
            now()
        )
    )

def update_sync_state(
    conn,
    isin,
    dataset,
    last_record_time,
    action
):

    conn.execute(
        """
        INSERT INTO sync_state (
            isin, dataset,
            last_record_time,
            last_success_at,
            status
        )
        VALUES (?, ?, ?, ?, ?)

        ON CONFLICT(isin, dataset)
        DO UPDATE SET
            last_record_time=excluded.last_record_time,
            last_success_at=excluded.last_success_at,
            status=excluded.status
        """,
        (
            isin,
            dataset,
            last_record_time,
            now(),
            action
        )
    )

def store_candles(
    conn,
    isin,
    rows,
    source,
    replace=False
):

    if not rows:
        raise ValueError("EMPTY_HISTORY")

    timestamp = now()

    instrument(conn, isin, timestamp)

    if replace:

        conn.execute(
            """
            DELETE FROM daily_candles
            WHERE isin = ?
            AND adjusted = 1
            """,
            (isin,)
        )

    conn.executemany(
        """
        INSERT INTO daily_candles (
            isin,
            candle_time,
            adjusted,
            open,
            high,
            low,
            close,
            volume,
            imported_at,
            source_file
        )
        VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?)

        ON CONFLICT(isin, candle_time, adjusted)
        DO UPDATE SET
            open=excluded.open,
            high=excluded.high,
            low=excluded.low,
            close=excluded.close,
            volume=excluded.volume,
            imported_at=excluded.imported_at,
            source_file=excluded.source_file
        """,
        [
            (
                isin,
                t, o, h, l, c, v,
                timestamp,
                source
            )

            for t, o, h, l, c, v in rows
        ]
    )

def load_candles(conn, isin):

    return conn.execute(
        """
        SELECT
            candle_time,
            open,
            high,
            low,
            close,
            volume

        FROM daily_candles

        WHERE isin = ?
        AND adjusted = 1

        ORDER BY candle_time
        """,
        (isin,)
    ).fetchall()

def financial_valid(payload, isin):

    return (
        isinstance(payload, dict)
        and payload.get("isSuccess") is True
        and isinstance(payload.get("data"), dict)
        and payload["data"].get("symbolIsin") == isin
    )

def store_financial(
    conn,
    isin,
    payload,
    fetched_epoch
):

    conn.execute(
        """
        INSERT INTO financial_cache (
            isin, fetched_epoch, payload_json
        )
        VALUES (?, ?, ?)

        ON CONFLICT(isin)
        DO UPDATE SET
            fetched_epoch=excluded.fetched_epoch,
            payload_json=excluded.payload_json

        WHERE excluded.fetched_epoch
        >= financial_cache.fetched_epoch
        """,
        (
            isin,
            fetched_epoch,
            json.dumps(
                payload,
                ensure_ascii=False,
                allow_nan=False
            )
        )
    )

def seed_existing_history():

    conn = database()

    imported_symbols = 0
    imported_candles = 0
    imported_financial = 0

    try:

        files = sorted(
            (MARKET / "scans").glob("*/*-daily.json"),
            key=lambda p: p.parent.name,
            reverse=True
        )

        for path in files:

            if not re.fullmatch(
                r"\d{8}-\d{6}",
                path.parent.name
            ):
                continue

            match = re.fullmatch(
                r"([A-Z0-9]{12})-daily\.json",
                path.name
            )

            if not match:
                continue

            isin = match.group(1)

            existing = conn.execute(
                """
                SELECT 1
                FROM daily_candles
                WHERE isin = ?
                AND adjusted = 1
                LIMIT 1
                """,
                (isin,)
            ).fetchone()

            if existing:
                continue

            try:

                chart = json.loads(
                    path.read_text(encoding="utf-8")
                )

                rows = candle_rows(chart)

                if len(rows) < 60:
                    continue

                with conn:

                    store_candles(
                        conn,
                        isin,
                        rows,
                        str(path),
                        replace=True
                    )

                    update_sync_state(
                        conn,
                        isin,
                        "DAILY_ADJUSTED",
                        rows[-1][0],
                        "IMPORTED"
                    )

                imported_symbols += 1
                imported_candles += len(rows)

            except (ValueError, OSError) as exc:

                print(
                    "SKIP_INVALID_HISTORY:",
                    isin,
                    type(exc).__name__
                )

        files = sorted(
            (MARKET / "scans").glob(
                "*/*-financial.json"
            ),
            key=lambda p: p.parent.name,
            reverse=True
        )

        for path in files:

            match = re.fullmatch(
                r"([A-Z0-9]{12})-financial\.json",
                path.name
            )

            if not match:
                continue

            if not re.fullmatch(
                r"\d{8}-\d{6}",
                path.parent.name
            ):
                continue

            isin = match.group(1)

            try:

                payload = json.loads(
                    path.read_text(encoding="utf-8")
                )

                if not financial_valid(payload, isin):
                    continue

                fetched = path.stat().st_mtime

                with conn:

                    store_financial(
                        conn,
                        isin,
                        payload,
                        fetched
                    )

                imported_financial += 1

            except (ValueError, OSError):
                continue

        print("IMPORTED_SYMBOLS:", imported_symbols)
        print("IMPORTED_ADJUSTED_CANDLES:", imported_candles)
        print("PROCESSED_FINANCIAL_FILES:", imported_financial)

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
            "VERIFIED_HISTORY_RECORDS:",
            conn.execute(
                """
                SELECT COUNT(*)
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

    finally:
        conn.close()

def validate_latest_date(rows, trade_date):

    # Storage validation must remain independent
    # of minimum analytical history requirements.

    if not rows:
        raise ValueError("EMPTY_HISTORY")

    last_date = datetime.fromtimestamp(
        rows[-1][0],
        TEHRAN
    ).date().isoformat()

    if last_date != trade_date:
        raise ValueError("PRICE_DATE_MISMATCH")

def price_changed(old, new):

    return any(
        not math.isclose(
            a,
            b,
            rel_tol=0.000001,
            abs_tol=0.01
        )

        for a, b in zip(old[1:5], new[1:5])
    )

def adjustment_changed(old_rows, new_rows):

    # The latest cached candle may have been incomplete.
    # Do not use it to identify adjustment changes.

    old = {
        row[0]: row
        for row in old_rows[:-1]
    }

    new = {
        row[0]: row
        for row in new_rows
    }

    common = set(old).intersection(new)

    if not common:
        return True

    if any(
        price_changed(old[t], new[t])
        for t in common
    ):
        return True

    first = new_rows[0][0]
    last = new_rows[-1][0]

    for timestamp in old:

        if (
            first <= timestamp <= last
            and timestamp not in new
        ):
            return True

    return False

def _incremental_chart_original(
    request_data,
    context,
    isin,
    start,
    end,
    trade_date,
    run_id
):

    conn = database()

    try:

        cached = load_candles(conn, isin)

        def fetch(from_time, countback):

            chart = request_data(
                context,
                "GET",
                "charts/history",
                params={
                    "symbol": isin,
                    "resolution": "D",
                    "from": str(from_time),
                    "to": str(end),
                    "adjusted": "true",
                    "countback": str(countback)
                }
            )

            rows = candle_rows(chart)

            if not rows:
                raise ValueError("EMPTY_HISTORY")

            if rows[-1][0] > end:
                raise ValueError("FUTURE_CANDLE")

            return rows

        if (
            len(cached) < 60
            or cached[-1][0] < start
        ):

            received = fetch(start, 520)

            validate_latest_date(
                received,
                trade_date
            )

            merged = received

            action = "FULL"
            replace = True

        else:

            latest = cached[-1][0]

            from_time = max(
                start,
                latest - OVERLAP_DAYS * 86400
            )

            countback = min(
                520,
                max(
                    10,
                    math.ceil(
                        (end - from_time) / 86400
                    ) + 2
                )
            )

            received = fetch(
                from_time,
                countback
            )

            if adjustment_changed(
                cached,
                received
            ):

                received = fetch(start, 520)

                validate_latest_date(
                    received,
                    trade_date
                )

                merged = received

                action = "REBUILD"
                replace = True

            else:

                combined = {
                    row[0]: row
                    for row in cached
                }

                combined.update({
                    row[0]: row
                    for row in received
                })

                merged = sorted(
                    combined.values(),
                    key=lambda row: row[0]
                )

                validate_latest_date(
                    merged,
                    trade_date
                )

                action = "INCREMENTAL"
                replace = False

        # Preserve the full database, while retaining the
        # scanner's two-year calculation window.

        calculation_rows = [
            row for row in merged
            if row[0] >= start - 86400
        ][-520:]

        validate_latest_date(
            calculation_rows,
            trade_date
        )

        # Reject destructive replacement when the
        # new response does not cover stored history.

        if replace and cached:

            old_times = {row[0] for row in cached}
            new_times = {row[0] for row in received}

            if not old_times.issubset(new_times):

                print(
                    "HISTORY_REPLACEMENT_BLOCKED",
                    isin,
                    "EXISTING", len(cached),
                    "RECEIVED", len(received),
                    "MISSING_EXISTING",
                    len(old_times - new_times),
                    file=sys.stderr,
                    flush=True
                )

                raise ValueError(
                    "INCOMPLETE_HISTORY_REPLACEMENT"
                )

        with conn:

            store_candles(
                conn,
                isin,
                received,
                "MOFID_API:" + run_id,
                replace=replace
            )

            update_sync_state(
                conn,
                isin,
                "DAILY_ADJUSTED",
                merged[-1][0],
                action
            )

            event(
                conn,
                run_id,
                isin,
                "DAILY_ADJUSTED",
                action,
                len(received)
            )

        if len(calculation_rows) < 60:

            print(
                "LIMITED_HISTORY_STORED",
                isin,
                "CANDLES",
                len(calculation_rows),
                "ANALYSIS_ELIGIBLE",
                False,
                file=sys.stderr,
                flush=True
            )

        print(
            "HISTORY_SYNC",
            isin,
            action,
            "DOWNLOADED",
            len(received),
            "LOCAL_HISTORY",
            len(calculation_rows),
            file=sys.stderr,
            flush=True
        )

        return chart_object(
            calculation_rows
        )

    finally:
        conn.close()


# HISTORY_RETRY_CONTROL_V1

HISTORY_RETRY_DELAYS = {
    "LIMITED_HISTORY": 21600,
    "INSUFFICIENT_HISTORY": 21600,
    "EMPTY_HISTORY": 43200,
    "PRICE_DATE_MISMATCH": 7200,
    "INVALID_CHART_STATUS": 7200,
    "INCOMPLETE_HISTORY_REPLACEMENT": 21600
}


def history_retry_database():

    conn = database()

    try:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS history_retry_state (
                isin TEXT PRIMARY KEY,
                trade_date TEXT NOT NULL,
                reason TEXT NOT NULL,
                attempted_epoch REAL NOT NULL,
                retry_after_epoch REAL NOT NULL
            )
        """)

        conn.commit()

        return conn

    except Exception:

        conn.close()
        raise


def history_retry_record(isin, trade_date, reason):

    delay = HISTORY_RETRY_DELAYS[reason]
    epoch = time.time()

    conn = history_retry_database()

    try:

        with conn:

            conn.execute("""
                INSERT INTO history_retry_state (
                    isin,
                    trade_date,
                    reason,
                    attempted_epoch,
                    retry_after_epoch
                )
                VALUES (?, ?, ?, ?, ?)

                ON CONFLICT(isin)
                DO UPDATE SET
                    trade_date=excluded.trade_date,
                    reason=excluded.reason,
                    attempted_epoch=excluded.attempted_epoch,
                    retry_after_epoch=excluded.retry_after_epoch
            """, (
                isin,
                trade_date,
                reason,
                epoch,
                epoch + delay
            ))

    finally:

        conn.close()


def incremental_chart(
    request_data,
    context,
    isin,
    start,
    end,
    trade_date,
    run_id
):

    conn = history_retry_database()

    try:

        state = conn.execute("""
            SELECT
                trade_date,
                reason,
                attempted_epoch,
                retry_after_epoch
            FROM history_retry_state
            WHERE isin = ?
        """, (isin,)).fetchone()

        epoch = time.time()

        if (
            state
            and state[0] == trade_date
            and state[2] <= epoch < state[3]
        ):

            print(
                "HISTORY_COOLDOWN_SKIP:",
                isin,
                state[1],
                file=sys.stderr,
                flush=True
            )

            raise ValueError("HISTORY_COOLDOWN_ACTIVE")

    finally:

        conn.close()

    try:

        chart = _incremental_chart_original(
            request_data,
            context,
            isin,
            start,
            end,
            trade_date,
            run_id
        )

    except ValueError as exc:

        reason = str(exc)

        if reason in HISTORY_RETRY_DELAYS:

            history_retry_record(
                isin,
                trade_date,
                reason
            )

        raise

    if len(chart["c"]) < 60:

        history_retry_record(
            isin,
            trade_date,
            "LIMITED_HISTORY"
        )

    else:

        conn = history_retry_database()

        try:

            with conn:

                conn.execute("""
                    DELETE FROM history_retry_state
                    WHERE isin = ?
                """, (isin,))

        finally:

            conn.close()

    return chart


def cached_financial(
    request_data,
    context,
    isin,
    run_id
):

    conn = database()

    try:

        row = conn.execute(
            """
            SELECT fetched_epoch, payload_json
            FROM financial_cache
            WHERE isin = ?
            """,
            (isin,)
        ).fetchone()

        if row:

            age = time.time() - row[0]

            if 0 <= age < FINANCIAL_TTL:

                payload = json.loads(row[1])

                if financial_valid(payload, isin):

                    with conn:

                        event(
                            conn,
                            run_id,
                            isin,
                            "FINANCIAL",
                            "CACHE_HIT",
                            0
                        )

                    return payload

        payload = request_data(
            context,
            "GET",
            "Rlc/FinancialStats",
            params={
                "symbolIsin": isin
            }
        )

        if not financial_valid(payload, isin):
            raise ValueError("INVALID_FINANCIAL_DATA")

        with conn:

            store_financial(
                conn,
                isin,
                payload,
                time.time()
            )

            update_sync_state(
                conn,
                isin,
                "FINANCIAL",
                None,
                "UPDATED"
            )

            event(
                conn,
                run_id,
                isin,
                "FINANCIAL",
                "UPDATED",
                1
            )

        return payload

    finally:
        conn.close()

if __name__ == "__main__":
    seed_existing_history()
