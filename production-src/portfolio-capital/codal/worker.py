#!/usr/bin/env python3
"""Persistent bounded metadata worker: restart from head, never trust old offsets.
Research only. Explicit single issuer per invocation. No autonomous scheduler.
"""
import argparse
from collections import Counter
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import shutil
import stat
import discovery as d
import statements as s
import incremental as i
import normalization_preflight as n
import market_map as m

VERSION="0.1.0-worker"
MAX_REQUESTS=6
SCHEDULED_DB_BYTES=128*1024*1024
SCHEDULED_MAX_RUNS=600
def require(ok,reason):
    if not ok:raise d.Stop(reason)

RECOVERABLE_NETWORK_FAILURES = {
    "NETWORK_URLError",
    "NETWORK_TimeoutError",
    "HTTP_500",
    "HTTP_502",
    "HTTP_503",
    "HTTP_504",
}

def isolated_network_failures(db):
    isolated = []

    rows = db.execute("""
        SELECT isin, last_error
        FROM queue
        WHERE status LIKE 'BLOCKED%'
    """).fetchall()

    for isin, reason in rows:
        require(
            (
                reason in RECOVERABLE_NETWORK_FAILURES
                or reason=="SYMBOL_MISMATCH"
            ),
            "BLOCKED_QUEUE_REVIEW_REQUIRED"
        )

        run = db.execute("""
            SELECT id, status, reason, ended_at
            FROM runs
            WHERE isin=?
            ORDER BY id DESC LIMIT 1
        """, (isin,)).fetchone()

        require(
            run is not None
            and run[1] == "BLOCKED_SOURCE_REVIEW"
            and run[2] == reason
            and run[3] is not None,
            "ISOLATION_RUN_EVIDENCE"
        )

        requests = db.execute("""
            SELECT status, evidence_json
            FROM requests
            WHERE run_id=?
            ORDER BY seq
        """, (run[0],)).fetchall()

        require(
            bool(requests)
            and requests[-1][0] == "STOPPED"
            and all(
                r[0] == "COMMITTED"
                for r in requests[:-1]
            ),
            "ISOLATION_REQUEST_EVIDENCE"
        )

        evidence = json.loads(requests[-1][1])

        require(
            evidence.get("reason") == reason,
            "ISOLATION_REASON_MISMATCH"
        )

        isolated.append(isin)

    return isolated

def scheduled_network_gate(db):
    isolated=isolated_network_failures(db)
    require(not db.execute("SELECT 1 FROM requests WHERE status='IN_FLIGHT' LIMIT 1").fetchone(),"IN_FLIGHT_REQUEST_REVIEW")
    return isolated

def network_cooldown(db,now):
    recent=db.execute("SELECT status,reason,ended_at FROM runs ORDER BY id DESC LIMIT 3").fetchall()
    if len(recent)!=3 or not all(status=="BLOCKED_SOURCE_REVIEW" and reason in RECOVERABLE_NETWORK_FAILURES for status,reason,_ in recent):return False
    end=dt.datetime.fromisoformat(recent[0][2]);require(end.tzinfo is not None and end<=now,"NETWORK_COOLDOWN_TIMESTAMP")
    return (now-end).total_seconds()<1800

def select_retry(db,now,isolated):
    candidates=[]
    for isin in isolated:
        row=db.execute("SELECT last_error FROM queue WHERE isin=?",(isin,)).fetchone()
        if row[0] not in RECOVERABLE_NETWORK_FAILURES:continue
        ended=db.execute("SELECT ended_at FROM runs WHERE isin=? ORDER BY id DESC LIMIT 1",(isin,)).fetchone()[0]
        end=dt.datetime.fromisoformat(ended);require(end.tzinfo is not None and end<=now,"RETRY_TIMESTAMP")
        recent=db.execute("SELECT reason FROM runs WHERE isin=? AND status='BLOCKED_SOURCE_REVIEW' AND ended_at>=?",(isin,(now-dt.timedelta(days=7)).isoformat())).fetchall()
        delay=7*86400 if sum(x[0] in RECOVERABLE_NETWORK_FAILURES for x in recent)>=2 else 86400
        if (now-end).total_seconds()>=delay:candidates.append((end,isin))
    return (min(candidates)[1],) if candidates else None

def open_db(path,queue,map_hash,now,scheduled=False):
    if not path.exists():
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600);os.close(fd)
        db=sqlite3.connect(path)
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript("""CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE queue(isin TEXT PRIMARY KEY,symbol TEXT NOT NULL,catalog_id TEXT NOT NULL,issuer TEXT NOT NULL,priority INTEGER NOT NULL,status TEXT NOT NULL,attempts INTEGER NOT NULL DEFAULT 0,last_error TEXT);
CREATE TABLE runs(id INTEGER PRIMARY KEY,isin TEXT REFERENCES queue(isin),started_at TEXT NOT NULL,ended_at TEXT,status TEXT NOT NULL,request_budget INTEGER NOT NULL,reason TEXT);
CREATE TABLE requests(run_id INTEGER REFERENCES runs(id),seq INTEGER,requested_page INTEGER NOT NULL,purpose TEXT NOT NULL,status TEXT NOT NULL,evidence_json TEXT,PRIMARY KEY(run_id,seq));
CREATE TABLE versions(isin TEXT REFERENCES queue(isin),trace TEXT,source_sha256 TEXT,publication_at TEXT NOT NULL,status TEXT NOT NULL,record_json TEXT NOT NULL,PRIMARY KEY(isin,trace,source_sha256));
CREATE TABLE sightings(run_id INTEGER,seq INTEGER,isin TEXT,trace TEXT,source_sha256 TEXT,PRIMARY KEY(run_id,seq,isin,trace,source_sha256),FOREIGN KEY(run_id,seq) REFERENCES requests(run_id,seq),FOREIGN KEY(isin,trace,source_sha256) REFERENCES versions(isin,trace,source_sha256));""")
        with db:
            db.executemany("INSERT INTO meta VALUES(?,?)",[(k,str(v)) for k,v in {"version":VERSION,"map_sha256":map_hash,"cutoff":s.cutoff(now).isoformat(),"as_of_iran_date":now.astimezone(s.TEHRAN).date().isoformat(),"decision":"NO_TRADE"}.items()])
            db.executemany("INSERT INTO queue(isin,symbol,catalog_id,issuer,priority,status) VALUES(?,?,?,?,?,?)",[(q["isin"],q["symbol"],q["catalog_id_source"],q["issuer"],q["priority"],"PENDING") for q in queue])
        return db
    st=path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o077 and st.st_size<=(SCHEDULED_DB_BYTES if scheduled else 32*1024*1024),"STATE_FILE_UNSAFE")
    db=sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys=ON")
    meta=dict(db.execute("SELECT key,value FROM meta"))
    require(meta.get("version")==VERSION and meta.get("map_sha256")==map_hash and meta.get("decision")=="NO_TRADE","STATE_SOURCE_MISMATCH")
    if not scheduled:
        require(meta.get("as_of_iran_date")==now.astimezone(s.TEHRAN).date().isoformat(),"NEW_DATE_REVALIDATION_REQUIRED")
    return db
def get_queue(path):
    queue,_,map_hash=i.load_map(path)
    raw=n.read_fixed(path)
    require(hashlib.sha256(raw).hexdigest()==map_hash,"MAP_CHANGED")
    p=json.loads(raw)
    by={r["isin"]:r for r in p["rows"]}
    for q in queue:
        row=by[q["isin"]];c=row.get("candidate") or {}
        require(row.get("identity")=="PRIMARY_EQUITY_CANDIDATE" and row.get("match_status")=="EXACT_SYMBOL_AND_NAME_CANDIDATE"
                and c.get("industry_status")=="UNIQUE_CATALOG_ID" and m.norm(c.get("name_source"))==m.norm(row.get("company")) and m.norm(c.get("symbol_source"))==m.norm(q["symbol"]),"QUEUE_IDENTITY_REVIEW")
        q["issuer"]=c["name_source"]
    return queue,map_hash
def inspect_page(payload,symbol,issuer,now):
    info=i.inspect(payload,issuer,now,symbol)
    require(not info["publication_order_violations"],"WITHIN_PAGE_DATE_ORDER")
    require(not info["counts"].get("UNVERIFIED_PUBLICATION_DATE") and not info["counts"].get("FUTURE_PUBLICATION"),"PUBLICATION_DATE_REVIEW")
    require(info["returned_rows"]<=20,"UNEXPECTED_PAGE_SIZE")
    # Hash canonical decoded JSON, not the wire bytes. Both hashes are retained.
    return info,i.digest(payload)
def finish(db,rid,isin,status,reason):
    with db:
        db.execute("UPDATE runs SET ended_at=?,status=?,reason=? WHERE id=?",(dt.datetime.now(dt.timezone.utc).isoformat(),status,reason,rid))
        db.execute("UPDATE queue SET status=?,last_error=? WHERE isin=?",(status,reason,isin))
def rolling_run_count(db,now):
    cutoff=(now-dt.timedelta(days=3)).isoformat()
    return db.execute("SELECT COUNT(*) FROM runs WHERE started_at>=?",(cutoff,)).fetchone()[0]

def select_revisit(db,now):
    """Oldest successfully checked issuer, only after the initial pending queue."""
    candidates=[]
    for isin,ended in db.execute("""SELECT q.isin,r.ended_at FROM queue q JOIN runs r
        ON r.id=(SELECT MAX(id) FROM runs WHERE isin=q.isin)
        WHERE q.status IN ('BOUNDARY_RECHECK_PASS','EMPTY_HEAD_RECHECK_PASS')
        AND r.status=q.status"""):
        require(isinstance(ended,str),"REVISIT_TIMESTAMP")
        stamp=dt.datetime.fromisoformat(ended)
        require(stamp.tzinfo is not None and stamp<=now,"REVISIT_TIMESTAMP")
        if (now-stamp).total_seconds()>=3*86400:candidates.append((stamp,isin))
    return (min(candidates)[1],) if candidates else None
import collector_run as telemetry
def _run(map_path,out,isin,budget,client,now,scheduled=False,revisit_completed=False):
    require(not revisit_completed or scheduled,"REVISIT_REQUIRES_SCHEDULER")
    require(1<=budget<=MAX_REQUESTS,"REQUEST_BUDGET")
    require(out.is_dir() and not out.is_symlink() and out.stat().st_uid==os.geteuid() and not out.stat().st_mode&0o077,"STATE_DIRECTORY_UNSAFE")
    lockfd=os.open(out/"worker.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    try:
        try:fcntl.flock(lockfd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise d.Stop("WORKER_ALREADY_RUNNING") from None
        queue,map_hash=get_queue(map_path)
        db=open_db(out/"persistent-collection.sqlite3",queue,map_hash,now,scheduled=scheduled)
        try:
            if scheduled:
                require(shutil.disk_usage(out).free>=512*1024*1024,"DISK_RESERVE_REQUIRED")
                size=db.execute("PRAGMA page_size").fetchone()[0]
                require(db.execute("PRAGMA page_count").fetchone()[0]<=SCHEDULED_DB_BYTES//size,"DATABASE_BUDGET")
                db.execute("PRAGMA max_page_count="+str(SCHEDULED_DB_BYTES//size))
                require(rolling_run_count(db,now)<SCHEDULED_MAX_RUNS,"ROLLING_RUN_BUDGET_REVIEW_REQUIRED")
            require(db.execute("PRAGMA quick_check").fetchall()==[("ok",)],"SQLITE_PRECHECK")
            # An interrupted in-flight attempt is not automatically repeated.
            interrupted=db.execute("SELECT id,isin FROM runs WHERE status='RUNNING'").fetchall()
            if interrupted:
                for rid,target in interrupted:finish(db,rid,target,"BLOCKED_INTERRUPTED","PREVIOUS_RUN_INTERRUPTED_REVIEW_REQUIRED")
                raise d.Stop("INTERRUPTED_RUN_REVIEW_REQUIRED")
            if scheduled:
                isolated = scheduled_network_gate(db)
                print("ISOLATED_NETWORK_SYMBOLS:", len(isolated), flush=True)
                if network_cooldown(db,now):
                    print("SCHEDULER_WAIT_NETWORK_COOLDOWN",flush=True);return 0
            else:
                require(not db.execute("SELECT 1 FROM queue WHERE status LIKE 'BLOCKED%' LIMIT 1").fetchone(),"BLOCKED_QUEUE_REVIEW_REQUIRED")
            if scheduled:
                iran_date=now.astimezone(s.TEHRAN).date()
                require(s.SHAMSI_FIRST_YEAR<=s.current_shamsi_year(iran_date)<=s.SHAMSI_LAST_YEAR,"CALENDAR_YEAR_REVIEW")
                meta=dict(db.execute("SELECT key,value FROM meta"))
                require(meta["as_of_iran_date"]<=iran_date.isoformat(),"CLOCK_ROLLBACK")
                # Expired observations are excluded from active candidates. Keep audit history,
                # with hard file/storage caps; do not reinterpret old offsets on a new day.
                with db:
                    db.execute("UPDATE meta SET value=? WHERE key='as_of_iran_date'",(iran_date.isoformat(),))
                    db.execute("UPDATE meta SET value=? WHERE key='cutoff'",(s.cutoff(now).isoformat(),))
                # Fail closed on old state, rather than silently using a stale identity map.
                raw=n.read_fixed(map_path)
                require(hashlib.sha256(raw).hexdigest()==map_hash,"MAP_CHANGED")
                mp=json.loads(raw)
                exported=dt.datetime.fromisoformat(mp["market_export_at"])
                catalog=dt.datetime.fromisoformat(mp["catalog_discovery_at"])
                require(all(x.tzinfo is not None and 0<=(now-x).total_seconds()<=7*86400 for x in (exported,catalog)),"IDENTITY_MAP_REFRESH_REQUIRED")
                # One attempt per issuer per pass; budget-exhausted issuers require review.
                # This avoids endlessly replaying the first six pages of a busy issuer.
                target=db.execute("SELECT isin FROM queue WHERE status='PENDING' ORDER BY priority,isin LIMIT 1").fetchone()
                if not target and revisit_completed:
                    target=select_retry(db,now,isolated)
                if not target and revisit_completed:
                    target=select_revisit(db,now)
                if not target:
                    print("SCHEDULER_IDLE: NO_PENDING_OR_DUE_ISSUER; NO_TRADE" if revisit_completed else "SCHEDULER_IDLE: NO_PENDING_ISSUER; NO_TRADE",flush=True)
                    return 0
                isin=target[0]
            selected=db.execute("SELECT symbol,issuer,status FROM queue WHERE isin=?",(isin,)).fetchone()
            require(selected is not None,"ISSUER_NOT_QUEUED")
            symbol,issuer,previous=selected
            retry=(scheduled and previous=="BLOCKED_SOURCE_REVIEW" and isin in isolated and db.execute("SELECT last_error FROM queue WHERE isin=?",(isin,)).fetchone()[0] in RECOVERABLE_NETWORK_FAILURES)
            require(retry or previous in ("PENDING","BUDGET_CHECKPOINT","BOUNDARY_RECHECK_PASS","EMPTY_HEAD_RECHECK_PASS"),"QUEUE_STATE_REVIEW")
            before=db.execute("SELECT COUNT(*) FROM versions").fetchone()[0]
            with db:
                rid=db.execute("INSERT INTO runs(isin,started_at,status,request_budget) VALUES(?,?,?,?)",(isin,now.isoformat(),"RUNNING",budget)).lastrowid
                db.execute("UPDATE queue SET status='RUNNING',last_error=NULL WHERE isin=?",(isin,))
            seen=set();head=None;head_total=None;head_page=None;earliest=None;boundary=None;page=1
            status="BUDGET_CHECKPOINT";reason=None;new_versions=0;pages=[]
            for seq in range(1,budget+1):
                purpose="HEAD_RECHECK" if boundary else "SCAN"
                requested=1 if boundary else page
                with db:
                    db.execute("INSERT INTO requests VALUES(?,?,?,?,?,NULL)",(rid,seq,requested,purpose,"IN_FLIGHT"))
                    db.execute("UPDATE queue SET attempts=attempts+1 WHERE isin=?",(isin,))
                try:
                    payload,wire_hash,size=client.get("v2/q",{"Symbol":symbol,"PageNumber":requested,"LetterType":6,"search":"true"})
                    info,fp=inspect_page(payload,symbol,issuer,now)
                    traces=info["trace_sequence"]
                    if head is None:head=fp;head_total=info["total_source"];head_page=info["page_source"]
                    require((info["total_source"],info["page_source"])==(head_total,head_page),"PAGE_SOURCE_CHANGED")
                    if purpose=="HEAD_RECHECK":require(fp==head,"HEAD_CHANGED_DURING_SCAN")
                    else:
                        require(not seen.intersection(traces),"PAGE_OVERLAP_OR_REPEAT")
                        require(earliest is None or info["latest_publication"] is None or dt.datetime.fromisoformat(info["latest_publication"])<=dt.datetime.fromisoformat(earliest),"CROSS_PAGE_DATE_ORDER")
                    if purpose=="SCAN" and not traces and not (requested==1 and head_total==0):raise d.Stop("EMPTY_NONZERO_OR_LATER_PAGE_REVIEW")
                    summary={k:v for k,v in info.items() if k not in ("records","trace_sequence")}
                    summary.update(requested_page=requested,purpose=purpose,canonical_body_sha256=fp,http_body_sha256=wire_hash,bytes=size,sequence=seq)
                    with db:
                        db.execute("UPDATE requests SET status='COMMITTED',evidence_json=? WHERE run_id=? AND seq=?",(n.dump_key(summary),rid,seq))
                        for rec in info["records"]:
                            new_versions+=db.execute("INSERT OR IGNORE INTO versions VALUES(?,?,?,?,?,?)",(isin,rec["tracing_no"],rec["source_sha256"],rec["publication_at"],rec["status"],n.dump_key(rec))).rowcount
                            db.execute("INSERT INTO sightings VALUES(?,?,?,?,?)",(rid,seq,isin,rec["tracing_no"],rec["source_sha256"]))
                    telemetry.progress()
                    pages.append(summary)
                    print("WORKER_PAGE:",json.dumps({"run":rid,"symbol":symbol,**summary},ensure_ascii=False),flush=True)
                    if purpose=="HEAD_RECHECK":
                        status="EMPTY_HEAD_RECHECK_PASS" if boundary=="EMPTY_HEAD" else "BOUNDARY_RECHECK_PASS"
                        break
                    seen.update(traces);earliest=info["earliest_publication"];page+=1
                    # An entire older page, or an observed empty page, is a candidate boundary.
                    # Never declare complete history from this undocumented API.
                    if traces and info["counts"].get("OUTSIDE_SIX_MONTH_WINDOW",0)==len(traces):boundary="OLDER_PAGE"
                    elif not traces and requested==1 and head_total==0:boundary="EMPTY_HEAD"
                    elif scheduled and traces and head_total==len(seen) and head_page==requested and head_page==(head_total+19)//20:
                        boundary="OBSERVED_LAST_PAGE"

                except d.Stop as ex:
                    telemetry.failure()
                    reason=str(ex);status="BLOCKED_SOURCE_REVIEW"
                    with db:db.execute("UPDATE requests SET status='STOPPED',evidence_json=COALESCE(evidence_json,?) WHERE run_id=? AND seq=?",(n.dump_key({"reason":reason}),rid,seq))
                    break
            if scheduled and status=="BUDGET_CHECKPOINT":status="BUDGET_REVIEW_REQUIRED"
            finish(db,rid,isin,status,reason)
            require(db.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"SQLITE_INTEGRITY")
            require(not db.execute("PRAGMA foreign_key_check").fetchall(),"SQLITE_FOREIGN_KEYS")
            counts={t:db.execute("SELECT COUNT(*) FROM "+t).fetchone()[0] for t in ("queue","runs","requests","versions","sightings")}
            require(counts["versions"]==before+new_versions,"VERSION_COUNT_MISMATCH")
            cands=[]
            for (raw,) in db.execute("SELECT record_json FROM versions WHERE isin=? AND status='STRICT_TITLE_AND_NAME_CANDIDATE' AND substr(publication_at,1,10)>=? ORDER BY publication_at DESC LIMIT 20",(isin,s.cutoff(now).isoformat())):
                cands.append(json.loads(raw)["strict_candidate"])
            summary={"schema_version":"capital.codal.worker.1","version":VERSION,"run_id":rid,"symbol":symbol,"isin":isin,"status":status,"previous_status":previous,"requests":client.count,"new_versions":new_versions,"versions_before":before,"sqlite_counts":counts,"boundary":boundary,"head_recheck_pass":status in ("BOUNDARY_RECHECK_PASS","EMPTY_HEAD_RECHECK_PASS"),"stop_reason":reason,"decision":"NO_TRADE","ranking_eligible":False,"complete_six_month_coverage":False,"official_isin_mapping_verified":False,"restatement_chain_verified":False,"strict_candidates":cands,"queue_status_counts":dict(db.execute("SELECT status,COUNT(*) FROM queue GROUP BY status"))}
            summary["scheduled_mode"]=scheduled
            summary["active_cutoff"]=s.cutoff(now).isoformat()
            summary["active_versions"]=db.execute("SELECT COUNT(*) FROM versions WHERE substr(publication_at,1,10)>=?",(s.cutoff(now).isoformat(),)).fetchone()[0]
            d.write_new(out/("worker-run-%06d.json"%rid),summary)
            print(json.dumps(summary,ensure_ascii=False))
            print("SQLITE_INTEGRITY: PASS",counts)
            if scheduled and reason and (reason in RECOVERABLE_NETWORK_FAILURES or reason=="SYMBOL_MISMATCH"):
                require(isin in isolated_network_failures(db),"ISOLATION_POSTCHECK")
                return 0
            return 2 if reason else 0
        finally:db.close()
    finally:os.close(lockfd)
def run(map_path,out,isin,budget,client,now,scheduled=False,revisit_completed=False):
    return telemetry.invoke(out,"CODAL",lambda:_run(map_path,out,isin,budget,client,now,scheduled,revisit_completed))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--map",type=Path,required=True);p.add_argument("--state-dir",type=Path,required=True)
    p.add_argument("--isin");p.add_argument("--scheduled",action="store_true");p.add_argument("--budget",type=int,required=True)
    p.add_argument("--revisit-completed",action="store_true")
    a=p.parse_args()
    require((a.scheduled and a.isin is None) or (not a.scheduled and isinstance(a.isin,str) and d.ISIN.fullmatch(a.isin)),"INVALID_MODE_OR_ISIN")
    return run(a.map,a.state_dir,a.isin,a.budget,d.Client(),dt.datetime.now(dt.timezone.utc),scheduled=a.scheduled,revisit_completed=a.revisit_completed)
if __name__=="__main__":raise SystemExit(main())
