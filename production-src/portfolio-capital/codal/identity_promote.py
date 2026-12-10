#!/usr/bin/env python3
"""Offline, root-controlled promotion of an unchanged issuer queue; timers must be stopped."""
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import shutil
import sqlite3
import stat
import tempfile
import discovery as d
import identity_refresh as r
import identity_migration as migration
import worker as w

def require(ok,reason):
    if not ok:raise d.Stop(reason)
def read(path,uid,limit,private=False):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_uid==uid and not st.st_mode&0o022
                and (not private or not st.st_mode&0o077) and 0<st.st_size<=limit,"UNSAFE_FILE")
        raw=f.read(limit+1)
    require(len(raw)<=limit,"FILE_BUDGET")
    return raw
def syncdir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
def atomic(path,raw,uid,gid,mode):
    fd,tmp=tempfile.mkstemp(prefix=".identity-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            os.fchown(f.fileno(),uid,gid);os.fchmod(f.fileno(),mode)
            f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path);syncdir(path.parent)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def no_sidecars(db):
    require(not any(os.path.lexists(str(db)+suffix) for suffix in ("-wal","-shm","-journal")),"SQLITE_SIDECAR_REVIEW")
def db_open(path):
    db=sqlite3.connect(path.absolute().as_uri()+"?mode=ro",uri=True,timeout=3)
    db.execute("PRAGMA query_only=ON")
    return db
def promote(old,candidate,source,backup,expected_old,expected_new,uid,gid,now,replace=atomic):
    require(backup.is_dir() and not backup.is_symlink() and backup.stat().st_uid==os.geteuid()
        and not backup.stat().st_mode&0o077 and not any(backup.iterdir()),"BACKUP_DIRECTORY")
    require(old.parent.lstat().st_uid==os.geteuid() and not old.parent.stat().st_mode&0o022,"APP_DIRECTORY")
    require(source.parent.lstat().st_uid==uid and not source.parent.stat().st_mode&0o077,"STATE_DIRECTORY")
    lock=os.open(source.parent/"worker.lock",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        st=os.fstat(lock)
        require(stat.S_ISREG(st.st_mode) and st.st_uid==uid and not st.st_mode&0o077,"LOCK_FILE")
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise d.Stop("COLLECTOR_BUSY") from None
        no_sidecars(source)
        before=read(old,os.geteuid(),16*1024*1024)
        after=read(candidate,uid,16*1024*1024,True)
        require(hashlib.sha256(before).hexdigest()==expected_old and hashlib.sha256(after).hexdigest()==expected_new,"PINNED_MAP_HASH")
        # Freeze the candidate in the root-owned backup before parsing it.
        old_copy=backup/"old-map.json";new_copy=backup/"new-map.json"
        atomic(old_copy,before,os.geteuid(),os.getegid(),0o600)
        atomic(new_copy,after,os.geteuid(),os.getegid(),0o600)
        report=r.compare(old_copy,new_copy)
        require(report["status"]=="UNCHANGED_QUEUE_CANDIDATE","IDENTITY_DIFF_REVIEW")
        for field in ("market_export_at","catalog_discovery_at"):
            a=r.stamp(report["previous_"+field]);b=r.stamp(report["candidate_"+field])
            require(a<b<=now and (now-b).total_seconds()<=3600,"CANDIDATE_FRESHNESS")
        queue,digest=w.get_queue(new_copy)
        require(digest==expected_new,"MAP_HASH")
        raw=read(source,uid,128*1024*1024,True)
        require(shutil.disk_usage(backup).free>=512*1024*1024+4*len(raw),"DISK_RESERVE")
        old_db=backup/"old.sqlite3";new_db=backup/"new.sqlite3"
        atomic(old_db,raw,os.geteuid(),os.getegid(),0o600)
        atomic(new_db,raw,os.geteuid(),os.getegid(),0o600)
        a=db_open(old_db)
        b=sqlite3.connect(new_db)
        try:
            migration.integrity(a);migration.integrity(b)
            meta=dict(a.execute("SELECT key,value FROM meta"))
            require(meta.get("map_sha256")==expected_old and meta.get("decision")=="NO_TRADE"
                    and meta.get("version")==w.VERSION,"STATE_SOURCE_MISMATCH")
            expected={(q["isin"],q["symbol"],q["catalog_id_source"],q["issuer"],q["priority"]) for q in queue}
            require(set(a.execute("SELECT isin,symbol,catalog_id,issuer,priority FROM queue"))==expected,"QUEUE_IDENTITY_MISMATCH")
            require(not a.execute("SELECT 1 FROM runs WHERE status='RUNNING' LIMIT 1").fetchone()
                and not a.execute("SELECT 1 FROM requests WHERE status='IN_FLIGHT' LIMIT 1").fetchone()
                and not a.execute("SELECT 1 FROM queue WHERE status='RUNNING' LIMIT 1").fetchone(),"RUN_IN_PROGRESS")
            require(not a.execute("SELECT 1 FROM queue WHERE status LIKE 'BLOCKED%' LIMIT 1").fetchone(),"BLOCKED_QUEUE_REVIEW_REQUIRED")
            with b:
                require(b.execute("UPDATE meta SET value=? WHERE key='map_sha256' AND value=?",(expected_new,expected_old)).rowcount==1,"MAP_HASH_MIGRATION")
            migration.integrity(b)
            counts={}
            b.execute("ATTACH DATABASE ? AS prior",(old_db.absolute().as_uri()+"?mode=ro",))
            for table in migration.TABLES:
                for left,right in (("main","prior"),("prior","main")):
                    require(b.execute(f"SELECT * FROM {left}.{table} EXCEPT SELECT * FROM {right}.{table} LIMIT 1").fetchone() is None,"HISTORY_MISMATCH")
                counts[table]=b.execute(f"SELECT COUNT(*) FROM main.{table}").fetchone()[0]
            require(dict(b.execute("SELECT key,value FROM main.meta"))=={**meta,"map_sha256":expected_new},"META_MISMATCH")
        finally:b.close();a.close()
        no_sidecars(new_db);no_sidecars(source)
        updated=read(new_db,os.geteuid(),128*1024*1024,True)
        require(read(source,uid,128*1024*1024,True)==raw and read(old,os.geteuid(),16*1024*1024)==before,"ACTIVE_SOURCE_CHANGED")
        audit={"schema_version":"capital.codal.identity-promotion.1","status":"PREPARED",
            "previous_map_sha256":expected_old,"candidate_map_sha256":expected_new,
            "old_db_sha256":hashlib.sha256(raw).hexdigest(),"new_db_sha256":hashlib.sha256(updated).hexdigest(),
            "preserved_counts":counts,"generated_at":now.isoformat(),"decision":"NO_TRADE","ranking_eligible":False}
        def log(status):
            atomic(backup/"promotion.json",json.dumps({**audit,"status":status},indent=2).encode(),os.geteuid(),os.getegid(),0o600)
        log("PREPARED")
        try:
            replace(old,after,os.geteuid(),gid,0o640)
            replace(source,updated,uid,gid,0o600)
            require(read(old,os.geteuid(),16*1024*1024)==after and read(source,uid,128*1024*1024,True)==updated,"POST_COPY")
            check=db_open(source)
            try:
                migration.integrity(check)
                require(dict(check.execute("SELECT key,value FROM meta"))=={**meta,"map_sha256":expected_new},"POST_META")
            finally:check.close()
            log("PROMOTED")
        except BaseException:
            atomic(source,raw,uid,gid,0o600)
            atomic(old,before,os.geteuid(),gid,0o640)
            require(read(source,uid,128*1024*1024,True)==raw and read(old,os.geteuid(),16*1024*1024)==before,"ROLLBACK_FAILED")
            log("ROLLED_BACK")
            raise
        print("IDENTITY_PROMOTION:",json.dumps({**audit,"status":"PROMOTED"}),flush=True)
        return counts
    finally:os.close(lock)
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--candidate",type=Path,required=True)
    p.add_argument("--backup",type=Path,required=True)
    p.add_argument("--old-hash",required=True)
    p.add_argument("--new-hash",required=True)
    a=p.parse_args()
    require(os.geteuid()==0,"ROOT_REQUIRED")
    user=pwd.getpwnam("portfolio-codal")
    promote(Path("/opt/portfolio-codal-collector/market-map.json"),a.candidate,
            Path("/var/lib/portfolio-codal-collector/persistent-collection.sqlite3"),a.backup,
            a.old_hash,a.new_hash,user.pw_uid,user.pw_gid,dt.datetime.now(dt.timezone.utc))
if __name__=="__main__":main()
