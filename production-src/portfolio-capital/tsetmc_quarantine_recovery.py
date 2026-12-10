#!/usr/bin/env python3
"""One-time exact-evidence recovery under exclusive deployment lock."""
from contextlib import closing
import json
import re
import sys
import tsetmc_collector as w
import tsetmc_bootstrap as b
TARGET="IRO1ABAD0001"
DATE="2026-10-21"
EXPECTED=(0,1539,1539,1539,1539,1495,7303312,125,11239797168)
def load_capture(root,db,i,purpose,expected_id):
    req=db.execute("SELECT * FROM requests WHERE isin=? AND purpose=?",(i,purpose)).fetchone()
    w.require(req is not None and req["id"]==expected_id and req["status"]=="CAPTURED" and req["http"]==200 and req["reason"] is None,"RECOVERY_REQUEST")
    name=str(expected_id)+"-"+i+"-"+purpose+".json"
    w.require(req["evidence_file"]==name and re.fullmatch(r"[a-f0-9]{64}",req["sha256"] or ""),"RECOVERY_FILENAME")
    raw=w.read_raw(root/"evidence"/name,req["sha256"])
    w.require(len(raw)==req["bytes"],"RECOVERY_BYTES")
    return json.loads(raw),req
def recover(root):
    w.r.private_dir(root);w.r.private_dir(root/"evidence")
    hold,_,_=w.r.read(root/b.HOLD)
    w.require(hold.get("schema_version")=="capital.tsetmc-bootstrap-hold.1" and hold.get("reason")=="WORKER_SOURCE_REVIEW" and hold.get("automatic_retry") is False,"RECOVERY_HOLD")
    b.enabled(root)
    with closing(w.connect(root/"queue.db")) as db:
        w.require(db.execute("PRAGMA quick_check").fetchone()[0]=="ok","SQLITE_INTEGRITY")
        q=dict(db.execute("SELECT status,COUNT(*) FROM queue GROUP BY status"))
        w.require(q=={"BLOCKED_SOURCE_REVIEW":1,"DAILY_CANDIDATES_ONLY":3,"MISSING_MAPPING":9,"PENDING_IDENTITY":596},"RECOVERY_QUEUE_COUNTS")
        w.require(dict(db.execute("SELECT status,COUNT(*) FROM requests GROUP BY status"))=={"CAPTURED":11},"RECOVERY_REQUEST_COUNTS")
        w.require(db.execute("SELECT COUNT(*) FROM daily_candidates").fetchone()[0]==384,"RECOVERY_CANDIDATE_COUNTS")
        row=db.execute("SELECT * FROM queue WHERE isin=?",(TARGET,)).fetchone()
        w.require(row is not None and row["status"]=="BLOCKED_SOURCE_REVIEW" and row["reason"]=="EXECUTED_PRICE_GEOMETRY" and row["summary_json"] is None,"RECOVERY_TARGET")
        info,ireq=load_capture(root,db,TARGET,"identity",10)
        w.require(row["identity_sha256"]==ireq["sha256"] and w.c.confirm(info,dict(row))=="EXACT_INFO_IDENTITY_MATCH","RECOVERY_IDENTITY")
        data,dreq=load_capture(root,db,TARGET,"daily",11)
        today=w.ts(dreq["started_at"]).astimezone(w.t.TEHRAN).date()
        try:
            w.history(data,row["ins_code"],today)
        except w.GeometryReview as exc:
            w.require(exc.dates==(DATE,),"RECOVERY_GEOMETRY_DATES")
        else:raise ValueError("RECOVERY_GEOMETRY_NOT_REPRODUCED")
        bad=[x for x in data["closingPriceDaily"] if x.get("dEven")==20261021]
        w.require(len(bad)==1 and tuple(bad[0][k] for k in w.t.PRICE_KEYS)==EXPECTED,"RECOVERY_VALUES")
        w.quarantine_geometry(db,TARGET,dreq["sha256"],[DATE])
        w.gate(db)
        w.require(b.counts(db)=={"pending":596,"completed":3,"quarantined":1,"requests":11},"RECOVERY_POSTCHECK")
    print("RECOVERY: ABAD_QUARANTINED; CAPTURED_REQUESTS_PRESERVED",flush=True)
if __name__=="__main__":
    w.require(len(sys.argv)==1,"RECOVERY_ARGUMENTS")
    recover(w.ROOT)
