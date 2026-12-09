import os
import time
import sqlite3

from pathlib import Path
from datetime import datetime, timezone


DB = Path.home() / "database/market.db"


def get_live_progress(state=None):

    state = state or {}

    result = {
        "status": "AVAILABLE",
        "observed_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "scope": "LOCAL_DATABASE_LIVE_COUNTS"
    }

    try:

        with sqlite3.connect(
            DB.as_uri() + "?mode=ro",
            uri=True,
            timeout=5
        ) as conn:

            conn.execute("PRAGMA query_only=ON")
            conn.execute("BEGIN")

            queries = {

                "universe_symbols":
                    "SELECT COUNT(*) FROM market_universe",

                "history_symbols":
                    """
                    SELECT COUNT(DISTINCT isin)
                    FROM daily_candles
                    WHERE adjusted=1
                    """,

                "standard_analyzed_symbols":
                    """
                    SELECT COUNT(*)
                    FROM global_symbol_analysis
                    """,

                "extended_processed_symbols":
                    """
                    SELECT COUNT(*)
                    FROM extended_asset_state
                    """,

                "stored_daily_candles":
                    """
                    SELECT COUNT(*)
                    FROM daily_candles
                    WHERE adjusted=1
                    """,

                "universe_with_history":
                    """
                    SELECT COUNT(DISTINCT u.isin)
                    FROM market_universe u
                    JOIN daily_candles c
                      ON c.isin=u.isin
                    WHERE c.adjusted=1
                    """,

                "universe_standard_analyzed":
                    """
                    SELECT COUNT(DISTINCT u.isin)
                    FROM market_universe u
                    JOIN global_symbol_analysis a
                      ON a.isin=u.isin
                    """,

                "universe_processed":
                    """
                    SELECT COUNT(*)
                    FROM market_universe u
                    WHERE EXISTS (
                        SELECT 1
                        FROM global_symbol_analysis a
                        WHERE a.isin=u.isin
                    )
                    OR EXISTS (
                        SELECT 1
                        FROM extended_asset_state e
                        WHERE e.isin=u.isin
                    )
                    """

            }

            for name, query in queries.items():

                result[name] = conn.execute(
                    query
                ).fetchone()[0]

            result["extended_statuses"] = dict(
                conn.execute(
                    """
                    SELECT status, COUNT(*)
                    FROM extended_asset_state
                    GROUP BY status
                    """
                ).fetchall()
            )

            conn.rollback()

        total = result["universe_symbols"]

        def percent(value):

            return round(
                value * 100 / total,
                2
            ) if total else None

        result["history_coverage_percent"] = percent(
            result["universe_with_history"]
        )

        result["standard_analysis_coverage_percent"] = percent(
            result["universe_standard_analyzed"]
        )

        result["processed_coverage_percent"] = percent(
            result["universe_processed"]
        )

        result["remaining_without_history"] = max(
            0,
            total - result["universe_with_history"]
        )

        result["remaining_unprocessed"] = max(
            0,
            total - result["universe_processed"]
        )

        result["database_size_mb"] = round(
            DB.stat().st_size / 1048576,
            2
        )

        result["scan_status"] = state.get(
            "status", "UNKNOWN"
        )

        result["scan_stage"] = state.get(
            "stage"
        )

        result["request_id"] = state.get(
            "request_id"
        )

        if state.get("status") == "RUNNING":

            start = state.get(
                "last_attempt_epoch"
            )

            if isinstance(start, (int, float)):

                result["elapsed_seconds"] = round(
                    max(0, time.time() - start),
                    1
                )

        result["limitations"] = [
            "Counts include historical stored results.",
            "Processed does not mean successfully analyzed.",
            "History coverage is not investment ranking coverage.",
            "Universe inventory may lag the current scan.",
            "Per-batch symbol progress is not instrumented.",
            "Full market completion is not inferred."
        ]

        return result

    except Exception as exc:

        return {
            "status": "UNAVAILABLE",
            "error_type": type(exc).__name__
        }
