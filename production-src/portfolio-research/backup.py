import os
import json
import time
import shutil
import sqlite3
import tarfile
import hashlib

from pathlib import Path
from datetime import datetime, timezone

os.umask(0o077)

ROOT = Path("/var/backups/portfolio")
ROOT.mkdir(mode=0o700, exist_ok=True)

STAMP = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

TEMP = ROOT / (".pending-" + STAMP)
FINAL = ROOT / ("auto-" + STAMP)

TEMP.mkdir(mode=0o700)

SOURCES = {
    "market.db":
        "/home/mofid-agent/database/market.db",
    "research.db":
        "/var/lib/portfolio-research/research.db"
}

try:

    for name, path in SOURCES.items():

        src = sqlite3.connect(
            "file:" + path + "?mode=ro",
            uri=True,
            timeout=10
        )

        dst = sqlite3.connect(TEMP / name)

        try:

            src.execute("PRAGMA query_only=ON")
            src.execute("BEGIN")
            src.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()

            deadline = time.monotonic() + 60

            def progress(status, remaining, total):
                if time.monotonic() > deadline:
                    raise TimeoutError("SQLITE_BACKUP_TIMEOUT")

            print("BACKUP_START:", name, flush=True)

            src.backup(
                dst,
                pages=256,
                progress=progress,
                sleep=0.1
            )

            src.rollback()

            if dst.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0] != "ok":

                raise RuntimeError(
                    "BACKUP_INTEGRITY_FAILED"
                )

        finally:
            dst.close()
            src.close()

        print("BACKUP_PASS:", name, flush=True)

    roots = (
        "mofid-agent",
        "mofid-auth-web",
        "portfolio-mcp",
        "portfolio-cli",
        "portfolio-research",
        "portfolio-status"
    )

    with tarfile.open(
        TEMP / "source.tar.gz", "w:gz"
    ) as archive:

        for name in roots:

            directory = Path("/opt") / name

            for p in directory.glob("*.py"):

                if p.is_file() and not p.is_symlink():

                    archive.add(
                        p,
                        arcname=str(p.relative_to("/opt"))
                    )

        for pattern in (
            "portfolio-*.service",
            "portfolio-*.timer",
            "mofid-*.service",
            "mofid-*.timer"
        ):

            for p in Path(
                "/etc/systemd/system"
            ).glob(pattern):

                if p.is_file() and not p.is_symlink():

                    archive.add(
                        p,
                        arcname="systemd/" + p.name
                    )

                    dropin = Path(str(p) + ".d")

                    for conf in dropin.glob("*.conf"):

                        if conf.is_file() \
                           and not conf.is_symlink():

                            archive.add(
                                conf,
                                arcname=(
                                    "systemd/" +
                                    p.name + ".d/" +
                                    conf.name
                                )
                            )

    with tarfile.open(
        TEMP / "source.tar.gz", "r:gz"
    ) as archive:
        assert archive.getmembers()

    hashes = {}

    for name in (
        "market.db",
        "research.db",
        "source.tar.gz"
    ):

        with (TEMP / name).open("rb") as f:
            hashes[name] = hashlib.file_digest(
                f, "sha256"
            ).hexdigest()

    (TEMP / "SHA256SUMS").write_text(
        "".join(
            digest + "  " + name + "\n"
            for name, digest in hashes.items()
        )
    )

    TEMP.rename(FINAL)

except BaseException:

    shutil.rmtree(TEMP, ignore_errors=True)
    raise

# Retain seven successful automatic backups.
# Existing manual backups are not removed.

backups = sorted(
    (
        p for p in ROOT.glob("auto-*")
        if p.is_dir()
        and not p.is_symlink()
        and (p / "SHA256SUMS").is_file()
    ),
    key=lambda p: p.name,
    reverse=True
)

for p in backups[7:]:
    shutil.rmtree(p)

print(json.dumps({
    "status": "SUCCESS",
    "backup_path": str(FINAL),
    "retention": 7,
    "manual_backups_preserved": True,
    "external_upload": False
}))
