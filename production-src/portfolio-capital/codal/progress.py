#!/usr/bin/env python3
"""Read-only, aggregate-only Codal collection progress. No trading inputs."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile

STATE=Path("/var/lib/portfolio-codal-collector/persistent-collection.sqlite3")
MAP=Path("/opt/portfolio-codal-collector/market-map.json")
PUBLIC=Path("/var/lib/portfolio-codal-public")
SCHEMA="capital.codal.progress.1"
MAX_DB=128*1024*1024
MAX_MAP=16*1024*1024
PASS_STATES={"BOUNDARY_RECHECK_PASS","EMPTY_HEAD_RECHECK_PASS"}
REVIEW_STATES={"BUDGET_REVIEW_REQUIRED","BUDGET_CHECKPOINT"}
BLOCK_STATES={"BLOCKED_SOURCE_REVIEW","BLOCKED_INTERRUPTED"}
QUEUE_STATES=PASS_STATES|REVIEW_STATES|BLOCK_STATES|{"PENDING","RUNNING"}
REQUEST_STATES={"COMMITTED","STOPPED","IN_FLIGHT"}
def require(ok,reason):
    if not ok:raise ValueError(reason)
def timestamp(value):
    x=dt.datetime.fromisoformat(value)
    require(x.tzinfo is not None,"TIMESTAMP")
    return x
def envelope(now,status):
    return {"schema_version":SCHEMA,"generated_at":now.isoformat(),
            "status":status,"decision":"NO_TRADE","ranking_eligible":False,
            "complete_six_month_coverage":False,"financial_values_verified":False,
            "trade_actions_available":False}
def read_map(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        require(stat.S_ISREG(st.st_mode) and not st.st_mode&0o022 and 0<st.st_size<=MAX_MAP,"MAP_FILE")
        raw=f.read(MAX_MAP+1)
    require(len(raw)<=MAX_MAP,"MAP_SIZE")
    return json.loads(raw),hashlib.sha256(raw).hexdigest()
def snapshot(path,map_path,now):
    st=path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o077 and 0<st.st_size<=MAX_DB,"STATE_FILE")
    mapping,map_hash=read_map(map_path)
    db=sqlite3.connect(path.absolute().as_uri()+"?mode=ro",uri=True,timeout=3)
    try:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        meta=dict(db.execute("SELECT key,value FROM meta"))
        require(meta.get("version")=="0.1.0-worker" and meta.get("decision")=="NO_TRADE" and meta.get("map_sha256")==map_hash,"STATE_SOURCE")
        queue=dict(db.execute("SELECT status,COUNT(*) FROM queue GROUP BY status"))
        req=dict(db.execute("SELECT status,COUNT(*) FROM requests GROUP BY status"))
        require(set(queue)<=QUEUE_STATES and set(req)<=REQUEST_STATES,"UNKNOWN_STATE")
        total=sum(queue.values())
        require(1<=total<=10000 and total==mapping["queue_count"],"QUEUE_COUNT")
        completed=sum(queue.get(k,0) for k in PASS_STATES)
        review=sum(queue.get(k,0) for k in REVIEW_STATES)
        blocked=sum(queue.get(k,0) for k in BLOCK_STATES)
        pending=queue.get("PENDING",0)
        running=queue.get("RUNNING",0)
        require(running<=1,"RUNNING_COUNT")
        runs=db.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        versions=db.execute("SELECT COUNT(*) FROM versions").fetchone()[0]
        sightings=db.execute("SELECT COUNT(*) FROM sightings").fetchone()[0]
        active_versions=db.execute("SELECT COUNT(*) FROM versions WHERE substr(publication_at,1,10)>=?",(meta["cutoff"],)).fetchone()[0]
        last=db.execute("SELECT id,started_at,ended_at,status FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        last_info=None
        if last:
            require(last[3] in QUEUE_STATES,"RUN_STATUS")
            started=timestamp(last[1])
            ended=timestamp(last[2]) if last[2] else None
            require(started<=now and (ended is None or started<=ended<=now),"RUN_TIMESTAMP")
            last_info={"id":last[0],"started_at":started.isoformat(),"ended_at":ended.isoformat() if ended else None,"status":last[3]}
        exports={k:timestamp(mapping[k]) for k in ("market_export_at","catalog_discovery_at")}
        ages=[(now-x).total_seconds() for x in exports.values()]
        require(all(a>=0 for a in ages),"MAP_FUTURE")
        map_status="FRESH" if max(ages)<=7*86400 else "STALE"
        isolated=0
        gate_verified=False
        if blocked:
            try:
                import worker
                isolated=len(worker.scheduled_network_gate(db))
                gate_verified=True
            except Exception:
                pass
        unresolved_blocked=blocked-isolated
        status=("BLOCKED_REVIEW" if unresolved_blocked else "MAP_STALE" if map_status=="STALE" else
                "RUNNING" if running else "PENDING" if pending else
                "BUDGET_REVIEW" if review else "FIRST_PASS_IDLE")
        if status=="PENDING" and isolated and gate_verified:
            status="PENDING_WITH_ISOLATED_ERRORS"
        return {**envelope(now,status),"queue_total":total,
                "expires_at":(now+dt.timedelta(seconds=180)).isoformat(),
                "isolated":isolated,
                "unresolved_blocked":unresolved_blocked,"boundary_checked":completed,
                "pending":pending,"running":running,"blocked":blocked,"budget_review":review,
                "queue_status_counts":queue,"progress_percent":round(100*completed/total,4),
                "runs":runs,"requests_total":sum(req.values()),"requests_committed":req.get("COMMITTED",0),
                "requests_stopped":req.get("STOPPED",0),"requests_in_flight":req.get("IN_FLIGHT",0),
                "versions":versions,"active_versions_at_stored_cutoff":active_versions,"sightings":sightings,
                "stored_cutoff":dt.date.fromisoformat(meta["cutoff"]).isoformat(),
                "last_run":last_info,"identity_map_status":map_status,
                **{k:v.isoformat() for k,v in exports.items()}}
    finally:db.close()
def publish(data,target=PUBLIC):
    st=target.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o022,"PUBLIC_DIRECTORY")
    raw=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    require(len(raw)<=16384,"PUBLIC_SIZE")
    fd,tmp=tempfile.mkstemp(prefix=".progress-",dir=target)
    try:
        with os.fdopen(fd,"wb") as f:
            os.fchmod(f.fileno(),0o644)
            f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(tmp,target/"latest.json")
        dfd=os.open(target,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(dfd)
        finally:os.close(dfd)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def main():
    now=dt.datetime.now(dt.timezone.utc)
    try:
        data=snapshot(STATE,MAP,now)
        publish(data)
        print("CODAL_PROGRESS:",data["status"],data["boundary_checked"],"/",data["queue_total"])
    except (OSError,ValueError,TypeError,KeyError,AttributeError,sqlite3.Error) as ex:
        try:publish(envelope(now,"UNAVAILABLE"))
        except (OSError,ValueError):pass
        print("CODAL_PROGRESS: UNAVAILABLE",type(ex).__name__)
        return 1
    return 0
if __name__=="__main__":raise SystemExit(main())
