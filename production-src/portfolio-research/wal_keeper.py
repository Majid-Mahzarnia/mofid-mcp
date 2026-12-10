import os
import signal
import socket
import sqlite3
import threading
from pathlib import Path

DATABASES = (
    Path("/home/mofid-agent/database/market.db"),
    Path("/var/lib/portfolio-research/research.db"),
)

STOP = threading.Event()


def shutdown(signum, frame):
    STOP.set()


def notify(message):
    address = os.environ.get("NOTIFY_SOCKET")

    if not address:
        return

    if address.startswith("@"):
        address = "\0" + address[1:]

    with socket.socket(
        socket.AF_UNIX,
        socket.SOCK_DGRAM
    ) as sock:
        sock.sendto(message.encode(), address)


def connect(path):
    if not path.is_file():
        raise FileNotFoundError(str(path))

    db = sqlite3.connect(
        path.as_uri() + "?mode=rw",
        uri=True,
        timeout=15,
        isolation_level=None
    )

    try:
        db.execute("PRAGMA query_only=ON")

        mode = db.execute(
            "PRAGMA journal_mode"
        ).fetchone()[0].lower()

        if mode != "wal":
            raise RuntimeError(
                f"UNEXPECTED_JOURNAL_MODE: {path.name}: {mode}"
            )

        db.execute(
            "SELECT COUNT(*) FROM sqlite_master"
        ).fetchone()

        if db.in_transaction:
            raise RuntimeError("UNEXPECTED_TRANSACTION")

        for suffix in ("-wal", "-shm"):
            if not Path(str(path) + suffix).is_file():
                raise RuntimeError(
                    f"WAL_SIDECAR_MISSING: {path.name}{suffix}"
                )

        print(
            f"WAL_READY: {path.name}",
            flush=True
        )

        return db

    except Exception:
        db.close()
        raise


def main():
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    connections = []

    try:
        for path in DATABASES:
            connections.append(connect(path))

        notify(
            "READY=1\n"
            "STATUS=Both WAL databases available"
        )

        print("WAL_KEEPER_READY", flush=True)

        while not STOP.wait(30):
            for path, db in zip(DATABASES, connections):

                db.execute(
                    "SELECT COUNT(*) FROM sqlite_master"
                ).fetchone()

                if db.in_transaction:
                    raise RuntimeError("UNEXPECTED_TRANSACTION")

                for suffix in ("-wal", "-shm"):
                    if not Path(str(path) + suffix).is_file():
                        raise RuntimeError(
                            f"WAL_SIDECAR_LOST: {path.name}{suffix}"
                        )

            notify("WATCHDOG=1")

    finally:
        notify("STOPPING=1")

        for db in reversed(connections):
            db.close()


if __name__ == "__main__":
    main()
