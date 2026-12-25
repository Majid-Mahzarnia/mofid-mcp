#!/usr/bin/env python3
"""Public aggregate-only TSETMC progress; never writes collector state."""
from contextlib import closing
import datetime as dt
import json
import os
import re
from pathlib import Path
import sqlite3
import stat
import tempfile
import tsetmc_collector as w
import tsetmc_bootstrap as b
import tsetmc_flow_queue as f
import tsetmc_evidence_audit as a
import tsetmc_catalog_refresh as r
import tsetmc_incremental as inc

PUBLIC=Path("/var/lib/portfolio-tsetmc-public")
SCHEMA="capital.tsetmc.progress.1"
TTL=180
QUEUE_STATES=b.KNOWN|{"RUNNING","BLOCKED_SOURCE_REVIEW","BLOCKED_INTERRUPTED"}
REQ_STATES={"CAPTURED","IN_FLIGHT","BLOCKED_SOURCE","BLOCKED_INTERRUPTED"}

def require(ok,why):w.require(ok,why)
def envelope(now,status):
    return {"schema_version":SCHEMA,"generated_at":now.isoformat(),
        "expires_at":(now+dt.timedelta(seconds=TTL)).isoformat(),
        "status":status,"decision":"NO_TRADE","ranking_eligible":False,
        "raw_basis_verified":False,"flow_finality_verified":False,
        "trade_actions_available":False}
def hold_state(root):
    p=root/b.HOLD
    if not os.path.lexists(p):return "NONE",None
    d,_,n=w.r.read(p)
    require(n<=4096 and d["schema_version"]=="capital.tsetmc-bootstrap-hold.1" and d["automatic_retry"] is False,"HOLD_CONTRACT")
    why=d["reason"]
    if why in ("COMBINED_RUN_IN_PROGRESS_OR_INTERRUPTED","RUN_IN_PROGRESS_OR_INTERRUPTED"):
        return "RUN_OR_INTERRUPTION",w.ts(d["started_at"])
    if why=="INITIAL_PRICE_AND_FLOW_QUEUES_EXHAUSTED":return "EXHAUSTED",None
    return "REVIEW",None
def classify(hold,age,blocked,request_failed,catalog_age,running,price_pending,flow_pending,flow_ok):
    if blocked or request_failed or hold=="REVIEW":return "BLOCKED_REVIEW"
    if catalog_age> w.AGE:return "CATALOG_STALE"
    if hold=="RUN_OR_INTERRUPTION":
        return "RUNNING_OR_INTERRUPTED" if age<=240 else "HOLD_REVIEW_REQUIRED"
    if running:return "TRANSITION_REVIEW"
    if not flow_ok:return "FLOW_LEDGER_REVIEW"
    if hold=="EXHAUSTED":
        return "INITIAL_QUEUE_EXHAUSTED" if not price_pending and not flow_pending else "STATE_REVIEW"
    return "PENDING" if price_pending or flow_pending else "INITIAL_QUEUE_EXHAUSTED"
# Public diagnostics expose only bounded, predefined aggregate reason codes.
# Never publish symbols, ISINs, endpoints, file paths or exception messages.
SAFE_FAILURE_CODES=frozenset({
    "URLError","TimeoutError","ConnectionError","ConnectionResetError",
    "ConnectionRefusedError","RemoteDisconnected","IncompleteRead","SSLError",
    "SSLCertVerificationError","JSONDecodeError","UnicodeDecodeError","OSError",
    "PermissionError","FileNotFoundError","IntegrityError","OperationalError",
    "HTTP_OR_REDIRECT","CONTENT_TYPE","DECLARED_BODY_LIMIT","BODY_LIMIT",
    "RESPONSE_OBJECT","RUN_BUDGET","TOTAL_BUDGET","CLOCK_ROLLBACK","STORAGE_BUDGET",
    "INFO_IDENTITY_REVIEW","SEED_REPLAY","SINGLE_DAY_REPLAY","SESSION_DATE_CHANGED",
    "QUEUE_TRANSITION","BLOCKED_INTERRUPTED","INTERRUPTED","ValueError",
})
def public_reason(reason):
    if isinstance(reason,str) and (reason in SAFE_FAILURE_CODES or re.fullmatch(r"HTTP_STOP_[45][0-9]{2}",reason)):
        return reason
    return "UNKNOWN" if reason is None else "OTHER"
def failure_counts(db):
    queue={};requests={}
    for why,n in db.execute("SELECT reason,COUNT(*) FROM queue WHERE status IN ('BLOCKED_SOURCE_REVIEW','BLOCKED_INTERRUPTED') GROUP BY reason"):
        key=public_reason(why);queue[key]=queue.get(key,0)+n
    for purpose,why,http,n in db.execute("SELECT purpose,reason,http,COUNT(*) FROM requests WHERE status IN ('BLOCKED_SOURCE','BLOCKED_INTERRUPTED') GROUP BY purpose,reason,http"):
        safe_purpose=purpose if purpose in ('identity','daily','adjustments','single') else 'OTHER'
        code=public_reason(why)
        status=str(http) if type(http) is int and 100<=http<=599 else 'NONE'
        key=safe_purpose+':'+code+':'+status
        requests[key]=requests.get(key,0)+n
    return {"queue_reason_counts":queue,"request_failure_counts":requests}
def snapshot(root,now):
    w.r.private_dir(root)
    st=(root/"queue.db").lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid==0 and not st.st_mode&0o077 and 0<st.st_size<=w.MAX_DB,"QUEUE_FILE")
    before=hold_state(root)
    with closing(a.ro(root/"queue.db")) as db:
        meta=dict(db.execute("SELECT key,value FROM meta"))
        require(meta.get("schema")=="1" and meta.get("initialized")=="1","QUEUE_SCHEMA")
        rows=r.original(db)
        require(w.digest(rows)==meta["mapping_sha256"] and meta["universe_sha256"]==w.r.UNIVERSE_PIN,"MAPPING_DIGEST")
        q=dict(db.execute("SELECT status,COUNT(*) FROM queue GROUP BY status"))
        req=dict(db.execute("SELECT status,COUNT(*) FROM requests GROUP BY status"))
        require(set(q)<=QUEUE_STATES and sum(q.values())==609 and set(req)<=REQ_STATES,"QUEUE_COUNTS")
        require(q.get("MISSING_MAPPING",0)==9 and q.get("RUNNING",0)<=1 and req.get("IN_FLIGHT",0)<=1,"QUEUE_INVENTORY")
        require(sum(req.values())<=w.MAX_TOTAL_REQUESTS,"REQUEST_BUDGET")
        diagnostics=failure_counts(db)
        isolated_verified=False
        isolated_price=0
        try:
            w.isolated_http_failures(db)
            isolated_verified=True
            isolated_price=q.get("BLOCKED_SOURCE_REVIEW",0)
        except Exception:
            pass
        days=db.execute("SELECT COUNT(*) FROM daily_candidates").fetchone()[0]
        require(0<=days<=600*190,"DAILY_COUNT")
        completed=q.get("DAILY_CANDIDATES_ONLY",0)
        excluded=w.catalog_excluded(db)
        deferred=sum(
            x[0] in excluded for x in db.execute(
                "SELECT isin FROM queue WHERE status IN ('IDENTITY_READY','PENDING_IDENTITY')"
            )
        )
        pending=sum(q.get(k,0) for k in b.PENDING)-deferred
        quarantined=q.get("QUARANTINED_GEOMETRY",0)
        blocked=sum(v for k,v in q.items() if k.startswith("BLOCKED"))
        running=q.get("RUNNING",0)
        age=(now-w.ts(meta["catalog_at"])).total_seconds()
        require(age>=0,"CATALOG_FUTURE")
        seq=None
        # A refresh can create files before the SQLite metadata commit. Do not
        # misrepresent that transitional state as a successful proof.
        if before[0] in ("NONE","EXHAUSTED"):
            try:seq=r.proof(root,db,meta)
            except (OSError,ValueError,TypeError,KeyError,AttributeError,sqlite3.Error):pass
        incremental=inc.summary(db,excluded,now,root)
        db.rollback()
    flow=None
    try:
        x=f.ledger(root)
        if x["completed"]+x["review"]+len(x["pending"])+x["deferred"]+x.get("isolated",0)==completed:
            flow={"completed":x["completed"],"review":x["review"],"pending":len(x["pending"]),"deferred":x["deferred"],
                  "isolated":x.get("isolated",0),
                  "failed_attempts":x.get("failed_attempts",0),
                  "matched_days":x["matched_days"],"network_requests":x["network_requests"],
                  "reserved_failed_requests":x.get("reserved_failed_requests",0),"archive_bytes":x["archive_bytes"]}
    except (OSError,ValueError,TypeError,KeyError,AttributeError,sqlite3.Error):pass
    after=hold_state(root)
    if before!=after:
        return envelope(now,"SNAPSHOT_TRANSITION")
    kind,started=after
    hold_age=(now-started).total_seconds() if started else 0
    require(hold_age>=0,"HOLD_FUTURE")
    unresolved_blocked=blocked-isolated_price
    unresolved_requests=(
        0 if isolated_verified else
        req.get("BLOCKED_SOURCE",0)
        +req.get("BLOCKED_INTERRUPTED",0)
    )
    status=classify(kind,hold_age,unresolved_blocked,unresolved_requests,age,running,pending+deferred,
                    flow["pending"]+flow["deferred"] if flow else None,flow is not None)
    if kind in ("NONE","EXHAUSTED") and seq is None and status in ("PENDING","INITIAL_QUEUE_EXHAUSTED"):
        status="CATALOG_PROOF_REVIEW"
    if status=="PENDING" and (
        isolated_price or (flow and flow["isolated"])
    ):
        status="PENDING_WITH_ISOLATED_ERRORS"
    if status=="INITIAL_QUEUE_EXHAUSTED" and kind=="NONE":
        status="INCREMENTAL_ACTIVE"
    return {**envelope(now,status),"incremental":incremental,"universe":609,"mapped":600,"missing_mapping":9,
        "price":{"completed":completed,"quarantined":quarantined,"pending":pending,"deferred":deferred,"running":running,
            "blocked":blocked,
            "isolated":isolated_price,
            "unresolved_blocked":unresolved_blocked,
            "candidate_days":days,
            "candidate_coverage_percent":round(100*completed/609,4),"processed_percent":round(100*(completed+quarantined)/600,4),
            "requests_total":sum(req.values()),"requests_captured":req.get("CAPTURED",0),"requests_in_flight":req.get("IN_FLIGHT",0)},
        "diagnostics":diagnostics,"flow":flow,"catalog_excluded":len(excluded),"catalog":{"captured_at":meta["catalog_at"],"age_seconds":int(age),
            "refresh_sequence_verified":seq,"fresh":age<=w.AGE},"hold":kind}
def publish(data,target=PUBLIC):
    st=target.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid==0 and not st.st_mode&0o022 and target.resolve()==target,"PUBLIC_DIRECTORY")
    raw=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    require(0<len(raw)<=16384,"PUBLIC_SIZE")
    fd,tmp=tempfile.mkstemp(prefix=".progress-",dir=target)
    try:
        with os.fdopen(fd,"wb") as file:
            os.fchmod(file.fileno(),0o644);file.write(raw);file.flush();os.fsync(file.fileno())
        os.replace(tmp,target/"latest.json")
        b.fsync_dir(target)
    finally:
        if os.path.lexists(tmp):os.unlink(tmp)
def main():
    require(os.geteuid()==0,"ROOT_REQUIRED")
    now=w.now()
    try:
        data=snapshot(w.ROOT,now)
    except Exception as exc:
        data=envelope(now,"UNAVAILABLE")
        print("TSETMC_PROGRESS_REVIEW:",w.reason(exc),flush=True)
    publish(data)
    print("TSETMC_PROGRESS:",json.dumps(data,ensure_ascii=False,indent=2),flush=True)
    return 1 if data["status"]=="UNAVAILABLE" else 0
if __name__=="__main__":raise SystemExit(main())
