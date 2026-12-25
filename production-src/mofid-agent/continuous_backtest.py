import os
import sys
import json
import fcntl
import hashlib
import sqlite3
import tempfile
import subprocess

from pathlib import Path
from datetime import datetime, timezone
from collections import Counter
from contextlib import closing

os.umask(0o077)

VERSION = "1.3.0"

ROOT = Path("/opt/mofid-agent")
HOME = Path("/home/mofid-agent")
MARKET = HOME / "market"

DATABASE = (
    "file:/home/mofid-agent/database/market.db?mode=ro"
)

INPUT = MARKET / "full-backtest-input.json"
STATE = MARKET / "continuous-backtest-state.json"
GENERATION = MARKET / "continuous-backtest-generation.json"
LOCK = MARKET / ".continuous-backtest.lock"

MODELS = {
    "market_backtest": MARKET / "backtest-report.json",
    "market_backtest_v2": MARKET / "backtest-v2-report.json"
}

SOURCE_FILES = (
    "continuous_backtest.py",
    "market_backtest.py",
    "market_backtest_v2.py",
    "market_trade_levels.py",
    "market_storage.py"
)


def now():

    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, value):

    fd, tmp = tempfile.mkstemp(
        prefix=".backtest-",
        dir=path.parent
    )

    try:

        with os.fdopen(fd, "w") as stream:

            json.dump(
                value,
                stream,
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":")
            )

            stream.flush()
            os.fsync(stream.fileno())

        os.replace(tmp, path)

    finally:

        if os.path.exists(tmp):
            os.unlink(tmp)


def inventory(snapshot_path=None):

    digest = hashlib.sha256()

    for name in SOURCE_FILES:

        digest.update(name.encode())
        digest.update((ROOT / name).read_bytes())

    symbols = {}
    counts = Counter()

    with closing(sqlite3.connect(
        DATABASE,
        uri=True,
        timeout=30
    )) as db:

        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA busy_timeout=30000")
        db.execute("BEGIN")

        rows = db.execute("""
            SELECT
                u.isin,
                u.symbol,
                u.asset_group,
                c.candle_time,
                c.open,
                c.high,
                c.low,
                c.close,
                c.volume
            FROM daily_candles c
            JOIN market_universe u
              ON u.isin = c.isin
            WHERE c.adjusted = 1
              AND c.isin IN (
                  SELECT isin
                  FROM daily_candles
                  WHERE adjusted = 1
                  GROUP BY isin
                  HAVING COUNT(*) >= 60
              )
            ORDER BY u.isin, c.candle_time
        """)

        total = 0

        snapshot = None

        if snapshot_path is not None:

            snapshot = sqlite3.connect(snapshot_path)

            snapshot.execute("""
                CREATE TABLE daily_candles (
                    isin TEXT NOT NULL,
                    adjusted INTEGER NOT NULL,
                    candle_time INTEGER NOT NULL,
                    open REAL,
                    high REAL,
                    low REAL,
                    close REAL,
                    volume REAL,
                    PRIMARY KEY (
                        isin, adjusted, candle_time
                    )
                )
            """)

        pending = []

        for row in rows:

            isin, symbol, group = row[:3]

            digest.update(
                repr(tuple(row)).encode("utf-8")
            )

            digest.update(b"\n")

            if snapshot is not None:

                pending.append((
                    isin, 1, *row[3:]
                ))

                if len(pending) >= 5000:

                    snapshot.executemany(
                        "INSERT INTO daily_candles "
                        "VALUES (?,?,?,?,?,?,?,?)",
                        pending
                    )

                    pending.clear()

            counts[isin] += 1
            total += 1

            symbols[isin] = {
                "isin": isin,
                "symbol": symbol,
                "group": group or "UNKNOWN"
            }

        if snapshot is not None:

            if pending:

                snapshot.executemany(
                    "INSERT INTO daily_candles "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    pending
                )

            snapshot.commit()

            actual = snapshot.execute(
                "SELECT COUNT(*) FROM daily_candles"
            ).fetchone()[0]

            if actual != total:
                raise RuntimeError(
                    "SNAPSHOT_COUNT_MISMATCH"
                )

            if snapshot.execute(
                "PRAGMA quick_check"
            ).fetchone()[0] != "ok":
                raise RuntimeError(
                    "SNAPSHOT_INTEGRITY_FAILED"
                )

            snapshot.close()

            os.chmod(snapshot_path, 0o400)

            print(
                "SNAPSHOT_CANDLES:", actual,
                flush=True
            )

            print(
                "SNAPSHOT_INTEGRITY: OK",
                flush=True
            )

    details = [
        symbols[isin]
        for isin in sorted(symbols)
        if counts[isin] >= 60
    ]

    return digest.hexdigest(), details, total


def read_state():

    try:

        value = json.loads(STATE.read_text())

        if isinstance(value, dict):
            return value

    except (OSError, ValueError):
        pass

    return {}


def report_evidence(path,source_id):
    try:
        raw=path.read_bytes()
        report=json.loads(raw)
        generated=datetime.fromisoformat(report["generated_at"])
        if (report.get("source_market_run")!=source_id or not isinstance(report.get("run_id"),str)
            or report.get("mode") not in ("EXPLORATORY_BACKTEST","EXPLORATORY_TEMPORAL_SPLIT")
            or type(report.get("symbols")) is not int or report["symbols"]<=0
            or not isinstance(report.get("results"),dict) or not report["results"]
            or generated.tzinfo is None or generated>datetime.now(timezone.utc)):
            return None
        return {"file":path.name,"sha256":hashlib.sha256(raw).hexdigest(),"run_id":report["run_id"],"generated_at":generated.isoformat(),"symbols":report["symbols"],"mode":report["mode"]}
    except (OSError,ValueError,TypeError,KeyError):return None

def report_matches(path,source_id):
    return report_evidence(path,source_id) is not None


def run_snapshot(snapshot_path):

    print("CONTINUOUS_BACKTEST_VERSION:", VERSION)

    fingerprint, details, candles = inventory(
        snapshot_path
    )

    if not details:

        raise RuntimeError("NO_ELIGIBLE_HISTORY")

    source_id = "FULL_HISTORY_" + fingerprint

    print("FINGERPRINT:", fingerprint)
    print("UNIVERSE_SYMBOLS:", len(details))
    print("SOURCE_CANDLES:", candles)

    groups = Counter(
        item["group"]
        for item in details
    )

    print("ASSET_GROUPS:", dict(groups))

    state = read_state()

    atomic_json(INPUT, {
        "run_id": source_id,
        "generated_at": now(),
        "scope": "FULL_STORED_HISTORY_UNIVERSE",
        "details": details
    })

    for model, report_path in MODELS.items():

        previous = state.get(model, {})

        if (
            previous.get("fingerprint") == fingerprint
            and report_matches(report_path, source_id)
        ):

            print(
                model,
                "SKIPPED_UNCHANGED_DATA",
                flush=True
            )

            continue

        print(
            "STARTING_MODEL:",
            model,
            flush=True
        )

        command = (
            "import importlib,sys;"
            "from pathlib import Path;"
            "m=importlib.import_module(sys.argv[1]);"
            "import sqlite3;"
            "m.REPORT=Path(sys.argv[2]);"
            "snapshot=sqlite3.connect("
            "Path(sys.argv[3]).as_uri()+'?mode=ro',uri=True);"
            "snapshot.execute('PRAGMA query_only=ON');"
            "loader_name='load_candles' if "
            "sys.argv[1]=='market_backtest' "
            "else 'load_all_candles';"
            "loader=getattr(m,loader_name);"
            "setattr(m,loader_name,"
            "lambda conn,isin: loader(snapshot,isin));"
            "m.main();snapshot.close()"
        )

        subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                command,
                model,
                str(INPUT),
                str(snapshot_path)
            ],
            cwd=ROOT,
            check=True
        )

        if not report_matches(
            report_path,
            source_id
        ):

            raise RuntimeError(
                "MODEL_REPORT_MISMATCH"
            )

        print(
            "MODEL_SOURCE: IMMUTABLE_SNAPSHOT",
            flush=True
        )

        state[model] = {
            "fingerprint": fingerprint,
            "completed_at": now(),
            "symbols": len(details),
            "report": report_path.name
        }

        atomic_json(STATE, state)

        print(
            "MODEL_COMPLETED:",
            model,
            flush=True
        )

    reports={model:report_evidence(path,source_id) for model,path in MODELS.items()}
    if not all(reports.values()):raise RuntimeError("BACKTEST_GENERATION_INCOMPLETE")
    atomic_json(GENERATION,{"schema_version":"atlas.backtest-generation.1","generated_at":now(),"source_market_run":source_id,"fingerprint":fingerprint,"source_candles":candles,"eligible_symbols":len(details),"reports":reports,"status":"EXPLORATORY_RESEARCH_ONLY","decision":"NO_TRADE","ranking_eligible":False,"independent_holdout_verified":False})
    print("BACKTEST_GENERATION: PASS",source_id,flush=True)
    print("EXTERNAL_REQUESTS: NONE")
    print("TRADING_ACTIONS: NONE")
    print("STATUS: CONTINUOUS_BACKTEST_COMPLETED")


def main():

    with tempfile.TemporaryDirectory(
        prefix=".backtest-snapshot-",
        dir=MARKET
    ) as directory:

        snapshot_path = (
            Path(directory) / "candles.sqlite"
        )

        run_snapshot(snapshot_path)


if __name__ == "__main__":

    with LOCK.open("a") as lock:

        try:

            fcntl.flock(
                lock,
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )

        except BlockingIOError:

            print("SKIPPED_ALREADY_RUNNING")
            sys.exit(0)

        main()
