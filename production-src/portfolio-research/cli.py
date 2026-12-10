#!/usr/bin/env python3
# PORTFOLIO_RESEARCH_V9

import argparse
import datetime as dt
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import time

DB = pathlib.Path(
    "/var/lib/portfolio-research/research.db"
)

IRAN = dt.timezone(
    dt.timedelta(hours=3, minutes=30)
)

COMMANDS = [
    "research",
    "research-dashboard",
    "research-list",
    "research-gaps",
    "research-symbol",
    "research-export",
    "research-refresh",
    "research-health",
    "research-version"
]


def connect():

    db = sqlite3.connect(
        DB.as_uri() + "?mode=ro",
        uri=True,
        timeout=5
    )

    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")

    return db


def summary(db):

    row = db.execute("""
        SELECT value
        FROM research_meta
        WHERE key = 'summary'
    """).fetchone()

    if not row:

        raise RuntimeError(
            "NO_COMPLETED_RESEARCH_RUN"
        )

    value = json.loads(row[0])

    generated = dt.datetime.fromisoformat(
        value["generated_at"]
    )

    value["report_age_seconds"] = round(
        (
            dt.datetime.now(dt.timezone.utc)
            - generated
        ).total_seconds()
    )

    value["report_stale"] = (
        value["report_age_seconds"] > 1800
    )

    return value


def print_json(data):

    print(json.dumps(
        data,
        ensure_ascii=False,
        indent=2
    ))


def unit_status(name):

    p = subprocess.run(
        [
            "systemctl", "show", name,
            "-p", "ActiveState",
            "-p", "SubState",
            "-p", "Result"
        ],
        capture_output=True,
        text=True,
        timeout=5
    )

    return dict(
        line.split("=", 1)
        for line in p.stdout.splitlines()
        if "=" in line
    )


def result_rows(db, where="", params=()):

    sql = """
        SELECT payload_json
        FROM historical_analysis
    """

    rows = db.execute(
        sql + where,
        params
    )

    return [
        json.loads(row[0])
        for row in rows
    ]


def show_bar(label, count, total):

    if not total:

        print(label, "N/A")
        return

    percent = 100 * count / total

    filled = max(
        0, min(30, round(percent * 0.3))
    )

    bar = (
        "#" * filled
        + "-" * (30 - filled)
    )

    print(
        f"{label:<24}"
        f"[{bar}] "
        f"{percent:6.2f}% "
        f"{count:,}/{total:,}"
    )


def dashboard(interval, once):

    while True:

        if sys.stdout.isatty():

            print(
                "\033[2J\033[H",
                end=""
            )

        print("=" * 78)
        print(
            "PORTFOLIO V9 | "
            "HISTORICAL RESEARCH ENGINE"
        )

        print(
            "IRAN TIME:",
            dt.datetime.now(IRAN).isoformat(
                timespec="seconds"
            )
        )

        print("=" * 78)

        try:

            with connect() as db:

                s = summary(db)

            total = s["universe_symbols"]

            show_bar(
                "Standard analysis",
                s["standard_analyzed"],
                total
            )

            show_bar(
                "Historical analysis",
                s["historical_analyzed"],
                total
            )

            show_bar(
                "Combined unique",
                s["combined_unique_research_coverage"],
                total
            )

            print("-" * 78)

            for label, key in [
                ("New research coverage",
                 "historical_without_standard"),
                ("Standard overlap",
                 "historical_standard_overlap"),
                ("Stale histories",
                 "historical_stale"),
                ("Invalid histories",
                 "historical_invalid"),
                ("Cached analyses",
                 "cached_analyses"),
                ("Recalculated",
                 "recalculated_analyses"),
                ("Duration seconds",
                 "duration_seconds"),
                ("Report age seconds",
                 "report_age_seconds")
            ]:

                print(
                    f"{label:<25}",
                    s.get(key, "-")
                )

            print(
                "REPORT_STALE:",
                s["report_stale"]
            )

            print(
                "EXTERNAL_API_REQUESTS: 0"
            )

            print(
                "TRADING_RANKINGS: UNCHANGED"
            )

        except Exception as exc:

            print("RESEARCH_ERROR:", str(exc))

        print(
            "RESEARCH_SERVICE:",
            unit_status(
                "portfolio-research.service"
            )
        )

        print(
            "RESEARCH_TIMER:",
            unit_status(
                "portfolio-research.timer"
            )
        )

        if once:
            return

        print(
            f"Refresh: {interval}s | Ctrl+C to exit",
            flush=True
        )

        time.sleep(interval)


def normalize_symbol(value):

    return value.translate(
        str.maketrans({
            "ي": "ی",
            "ك": "ک",
            "\u200c": "",
            " ": ""
        })
    ).casefold()


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "command",
        choices=COMMANDS
    )

    parser.add_argument(
        "target",
        nargs="?"
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=30
    )

    parser.add_argument(
        "--interval",
        type=int,
        default=15
    )

    parser.add_argument(
        "--once",
        action="store_true"
    )

    parser.add_argument("--output")

    args = parser.parse_args()

    if args.command == "research-version":

        print("Portfolio Research 9.0.0")
        return

    if args.command == "research-refresh":

        subprocess.run(
            [
                "systemctl",
                "start",
                "--no-block",
                "portfolio-research.service"
            ],
            check=True
        )

        print("RESEARCH_REFRESH: REQUESTED")
        return

    if args.command == "research-dashboard":

        if args.interval < 5:

            parser.error(
                "Minimum interval: 5 seconds"
            )

        dashboard(
            args.interval,
            args.once
        )

        return

    if not 1 <= args.limit <= 10000:

        parser.error(
            "Limit must be between 1 and 10000"
        )

    with connect() as db:

        if args.command == "research":

            print_json(summary(db))
            return

        if args.command == "research-health":

            print_json({
                "summary": summary(db),
                "database_quick_check": [
                    r[0]
                    for r in db.execute(
                        "PRAGMA quick_check"
                    )
                ],
                "service": unit_status(
                    "portfolio-research.service"
                ),
                "timer": unit_status(
                    "portfolio-research.timer"
                )
            })

            return

        if args.command == "research-symbol":

            if not args.target:

                parser.error(
                    "Symbol or ISIN is required"
                )

            key = normalize_symbol(
                args.target
            )

            matches = [
                row
                for row in result_rows(db)
                if key in {
                    normalize_symbol(
                        row.get("symbol") or ""
                    ),
                    normalize_symbol(
                        row["isin"]
                    )
                }
            ]

            if not matches:

                raise RuntimeError(
                    "SYMBOL_NOT_FOUND"
                )

            print_json({
                "report": summary(db),
                "results": matches
            })

            return

        if args.command == "research-export":

            if not args.output:

                parser.error(
                    "--output is required"
                )

            payload = {
                "summary": summary(db),
                "results": result_rows(
                    db,
                    " ORDER BY symbol, isin"
                )
            }

            fd = os.open(
                args.output,
                os.O_WRONLY |
                os.O_CREAT |
                os.O_EXCL |
                os.O_NOFOLLOW,
                0o600
            )

            with os.fdopen(
                fd, "w", encoding="utf-8"
            ) as f:

                json.dump(
                    payload,
                    f,
                    ensure_ascii=False,
                    indent=2
                )

            print("EXPORTED:", args.output)
            return

        where = " WHERE status = 'VALID'"

        if args.command == "research-gaps":

            where += " AND standard_available = 0"

        where += " ORDER BY symbol, isin LIMIT ?"

        rows = result_rows(
            db, where, (args.limit,)
        )

        output = []

        for row in rows:

            i = row["indicators"]

            output.append({
                "symbol": row["symbol"],
                "isin": row["isin"],
                "asset_group": row["asset_group"],
                "last_close": i.get("last_close"),
                "rsi14": i.get("rsi14"),
                "trend": i.get("trend"),
                "momentum20_percent": i.get(
                    "momentum20_percent"
                ),
                "last_candle_date": row.get(
                    "last_candle_date"
                ),
                "standard_available": row.get(
                    "standard_available"
                ),
                "trading_eligible": False
            })

        print_json({
            "report": summary(db),
            "returned": len(output),
            "order": "SYMBOL_NOT_RANKING",
            "results": output
        })


if __name__ == "__main__":

    try:

        main()

    except KeyboardInterrupt:

        print("\nResearch dashboard closed")

    except Exception as exc:

        print(
            "ERROR:", str(exc),
            file=sys.stderr
        )

        sys.exit(1)
