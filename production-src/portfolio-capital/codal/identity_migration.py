#!/usr/bin/env python3
"""Offline migration rehearsal. Never modifies the active map or source database."""
import argparse
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import stat
import discovery as d
import identity_refresh as r
import worker as w

TABLES=("queue","runs","requests","versions","sightings")
def require(ok,reason):
    if not ok:raise d.Stop(reason)
def integrity(db):
    require(db.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"SQLITE_INTEGRITY")
    require(not db.execute("PRAGMA foreign_key_check").fetchall(),"SQLITE_FOREIGN_KEYS")
def rehearse(old,new,source,out,now):
    require(out.is_dir() and not out.is_symlink() and out.stat().st_uid==os.geteuid()
        and not out.stat().st_mode&0o077 and not any(out.iterdir()),"NEW_PRIVATE_OUTPUT_REQUIRED")
    report=r.compare(old,new)
    require(report["status"]=="UNCHANGED_QUEUE_CANDIDATE","IDENTITY_DIFF_REVIEW")
    for field in ("market_export_at","catalog_discovery_at"):
        before=r.stamp(report["previous_"+field]);after=r.stamp(report["candidate_"+field])
        require(before<after<=now and (now-after).total_seconds()<=3600,"CANDIDATE_FRESHNESS")
    queue,new_hash=w.get_queue(new)
    require(new_hash==report["candidate_map_sha256"],"CANDIDATE_CHANGED")
    st=source.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o077
            and 0<st.st_size<=128*1024*1024,"STATE_FILE")
    lock=os.open(source.parent/"worker.lock",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise d.Stop("COLLECTOR_BUSY") from None
        a=sqlite3.connect(source.absolute().as_uri()+"?mode=ro",uri=True,timeout=3)
        try:
            a.execute("PRAGMA query_only=ON")
            integrity(a)
            meta=dict(a.execute("SELECT key,value FROM meta"))
            require(meta.get("map_sha256")==report["previous_map_sha256"] and meta.get("decision")=="NO_TRADE"
                    and meta.get("version")==w.VERSION,"STATE_SOURCE_MISMATCH")
            expected={(q["isin"],q["symbol"],q["catalog_id_source"],q["issuer"],q["priority"]) for q in queue}
            actual=set(a.execute("SELECT isin,symbol,catalog_id,issuer,priority FROM queue"))
            require(actual==expected,"QUEUE_IDENTITY_MISMATCH")
            require(not a.execute("SELECT 1 FROM runs WHERE status='RUNNING' LIMIT 1").fetchone()
                    and not a.execute("SELECT 1 FROM requests WHERE status='IN_FLIGHT' LIMIT 1").fetchone()
                    and not a.execute("SELECT 1 FROM queue WHERE status='RUNNING' LIMIT 1").fetchone(),"RUN_IN_PROGRESS")
            dst=out/"persistent-collection.sqlite3"
            fd=os.open(dst,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600);os.close(fd)
            b=sqlite3.connect(dst)
            try:
                a.backup(b)
                with b:
                    require(b.execute("UPDATE meta SET value=? WHERE key='map_sha256' AND value=?",
                        (new_hash,meta["map_sha256"])).rowcount==1,"MAP_HASH_MIGRATION")
                integrity(b)
                b.execute("ATTACH DATABASE ? AS prior",(source.absolute().as_uri()+"?mode=ro",))
                counts={}
                for table in TABLES:
                    for left,right in (("main","prior"),("prior","main")):
                        require(b.execute(f"SELECT * FROM {left}.{table} EXCEPT SELECT * FROM {right}.{table} LIMIT 1").fetchone() is None,"HISTORY_MISMATCH")
                    counts[table]=b.execute(f"SELECT COUNT(*) FROM main.{table}").fetchone()[0]
                    require(counts[table]==a.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0],"ROW_COUNT")
                require(dict(b.execute("SELECT key,value FROM main.meta"))=={**meta,"map_sha256":new_hash},"META_MISMATCH")
            finally:b.close()
            check=w.open_db(dst,queue,new_hash,now,scheduled=True)
            try:integrity(check)
            finally:check.close()
            require(dict(a.execute("SELECT key,value FROM meta"))==meta,"SOURCE_MODIFIED")
            result={"schema_version":"capital.codal.identity-migration-rehearsal.1","status":"REHEARSAL_PASS",
                "generated_at":now.isoformat(),"previous_map_sha256":meta["map_sha256"],"candidate_map_sha256":new_hash,
                "preserved_counts":counts,"decision":"NO_TRADE","ranking_eligible":False,
                "active_map_modified":False,"active_database_modified":False,"promotion_authorized":False,"public_requests":0}
            d.write_new(out/"migration-report.json",result)
            print("IDENTITY_MIGRATION:",json.dumps(result),flush=True)
            return result
        finally:a.close()
    finally:os.close(lock)
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--old-map",type=Path,required=True)
    p.add_argument("--candidate-map",type=Path,required=True)
    p.add_argument("--source-db",type=Path,required=True)
    p.add_argument("--output-dir",type=Path,required=True)
    a=p.parse_args()
    rehearse(a.old_map,a.candidate_map,a.source_db,a.output_dir,dt.datetime.now(dt.timezone.utc))
if __name__=="__main__":main()
