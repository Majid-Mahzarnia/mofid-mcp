import os
import re
import json
import stat
import uuid
import hashlib
import difflib
import tempfile
import time
from pathlib import Path

SOURCE = Path(
    "/var/lib/portfolio-capital-audit/"
    "tsetmc-collector-v1/code"
)

STORE = Path("/var/lib/atlas-admin/patches")

FILES = frozenset({
    "tsetmc_collector.py",
    "tsetmc_catalog_refresh.py",
    "tsetmc_combined_bootstrap.py",
    "tsetmc_bootstrap.py",
    "tsetmc_progress.py",
    "tsetmc_flow_queue.py",
    "tsetmc_evidence_audit.py",
    "tsetmc_quarantine_recovery.py",
})

MAX_SIZE = 262144
MAX_PATCHES = 100

def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def target(name):
    require(name in FILES, "FILE_SCOPE")
    p = SOURCE / name
    require(p.resolve() == p, "SYMLINK_DENIED")
    return p

def read_file(p):
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        require(stat.S_ISREG(st.st_mode), "FILE_TYPE")
        require(st.st_uid == 0, "FILE_OWNER")
        require(not st.st_mode & 0o022, "FILE_PERMISSIONS")
        require(st.st_size <= MAX_SIZE, "FILE_SIZE")
        data = f.read(MAX_SIZE + 1)
        require(len(data) <= MAX_SIZE, "FILE_SIZE")
    return data

def sync_dir(p):
    fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

def atomic(p, data, mode=0o600, uid=0, gid=0):
    fd, tmp = tempfile.mkstemp(
        prefix=".atlas-", dir=p.parent
    )
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), mode)
            os.fchown(f.fileno(), uid, gid)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
        sync_dir(p.parent)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def metadata(folder, record):
    atomic(
        folder / "metadata.json",
        json.dumps(
            record, ensure_ascii=False
        ).encode()
    )

def load_record(rid):
    require(
        isinstance(rid, str)
        and re.fullmatch(r"[a-f0-9]{32}", rid),
        "PATCH_ID"
    )
    folder = STORE / rid
    require(folder.resolve() == folder, "PATCH_PATH")
    record = json.loads(
        read_file(folder / "metadata.json")
    )
    require(record["id"] == rid, "PATCH_RECORD")
    return folder, record

def create_record(name, before, after=None):
    require(
        len(list(STORE.iterdir())) < MAX_PATCHES,
        "BACKUP_LIMIT"
    )

    rid = uuid.uuid4().hex
    folder = STORE / rid
    folder.mkdir(mode=0o700)

    p = target(name)
    st = p.stat()

    record = {
        "id": rid,
        "name": name,
        "created": time.time(),
        "before_sha256": sha(before),
        "after_sha256": (
            sha(after) if after is not None else None
        ),
        "mode": stat.S_IMODE(st.st_mode),
        "uid": st.st_uid,
        "gid": st.st_gid,
        "status": (
            "PREPARED" if after is not None
            else "BACKUP"
        )
    }

    atomic(folder / "before", before)

    if after is not None:
        atomic(folder / "after", after)

    metadata(folder, record)
    sync_dir(STORE)
    return record

def handle(d):
    action = d.get("action")

    if action == "file_inventory":
        result = []

        for name in sorted(FILES):
            data = read_file(target(name))
            result.append({
                "name": name,
                "bytes": len(data),
                "sha256": sha(data)
            })

        return {"status": "OK", "files": result}

    if action == "backup_list":
        records = []

        for p in sorted(STORE.iterdir()):
            if re.fullmatch(r"[a-f0-9]{32}", p.name):
                _, record = load_record(p.name)
                records.append(record)

        return {"status": "OK", "records": records}

    if action == "backup_create":
        name = d.get("name")
        before = read_file(target(name))
        return create_record(name, before)

    if action == "patch_prepare":
        name = d.get("name")
        p = target(name)
        before = read_file(p)

        require(
            sha(before) == d.get("expected_sha256"),
            "SOURCE_CHANGED"
        )

        old = d.get("old")
        new = d.get("new")

        require(
            isinstance(old, str)
            and isinstance(new, str)
            and old and old != new,
            "PATCH_ARGUMENTS"
        )

        source = before.decode("utf-8")

        require(source.count(old) == 1, "PATCH_MATCH")

        updated = source.replace(old, new, 1)
        after = updated.encode("utf-8")

        require(len(after) <= MAX_SIZE, "PATCH_SIZE")

        compile(updated, name, "exec")

        record = create_record(name, before, after)

        diff = "".join(difflib.unified_diff(
            source.splitlines(keepends=True),
            updated.splitlines(keepends=True),
            fromfile=name + ".before",
            tofile=name + ".after"
        ))

        return {
            **record,
            "syntax": "PASS",
            "diff": diff[:12000],
            "diff_truncated": len(diff) > 12000
        }

    if action in ("patch_apply", "patch_rollback"):
        folder, record = load_record(d.get("id"))
        p = target(record["name"])
        current = read_file(p)

        require(
            d.get("expected_sha256") == sha(current),
            "CURRENT_SOURCE_CHANGED"
        )

        if action == "patch_apply":
            require(
                record["status"] == "PREPARED",
                "PATCH_STATE"
            )

            require(
                sha(current) == record["before_sha256"],
                "BASELINE_CHANGED"
            )

            data = read_file(folder / "after")

            require(
                sha(data) == record["after_sha256"],
                "PATCH_INTEGRITY"
            )

            final_status = "APPLIED"

        else:
            require(
                record["status"] == "APPLIED",
                "ROLLBACK_STATE"
            )

            require(
                sha(current) == record["after_sha256"],
                "ROLLBACK_CONFLICT"
            )

            data = read_file(folder / "before")

            require(
                sha(data) == record["before_sha256"],
                "BACKUP_INTEGRITY"
            )

            final_status = "ROLLED_BACK"

        compile(
            data.decode("utf-8"),
            record["name"],
            "exec"
        )

        record["status"] = "CHANGE_IN_PROGRESS"
        metadata(folder, record)

        atomic(
            p, data,
            record["mode"],
            record["uid"],
            record["gid"]
        )

        require(
            sha(read_file(p)) == sha(data),
            "POST_WRITE_CHECK"
        )

        record["status"] = final_status
        record["updated"] = time.time()
        metadata(folder, record)

        return {
            **record,
            "current_sha256": sha(data),
            "service_restart": False
        }

    raise PermissionError("ACTION_SCOPE")
