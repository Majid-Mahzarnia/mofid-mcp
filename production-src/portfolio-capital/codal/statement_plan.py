#!/usr/bin/env python3
"""Read-only selection of audited six-month original-label evidence; no financial validation."""
import argparse
from collections import Counter
import datetime as dt
import json
import os
from pathlib import Path
import sqlite3
import stat
import discovery as d
import restatement_inventory as r
import worker as w
import multisheet as multi

PASS=("BOUNDARY_RECHECK_PASS","EMPTY_HEAD_RECHECK_PASS")
def plan(db,map_path,now):
    audit=r.audit(db,map_path,now)
    queue,digest=w.get_queue(map_path)
    r.require(digest==audit["map_sha256"],"MAP_CHANGED")
    by={x["isin"]:x for x in queue}
    chains=audit["chains"]
    conflicts={(x["isin"],x["fiscal_end"],x["period_months"],x["scope"]) for x in chains
        if x["status"]!="ORIGINAL_LABEL_ONLY"}
    selected=[];reasons=Counter()
    for chain in chains:
        key=tuple(chain[k] for k in ("isin","fiscal_end","period_months","scope"))
        isin=key[0]
        if chain["period_months"]!=6 or chain["audit_title_label"]!="AUDITED":
            reasons["OTHER_PERIOD_OR_AUDIT_LABEL"]+=1;continue
        if key in conflicts:
            reasons["RESTATEMENT_OR_CONFLICT_REVIEW"]+=1;continue
        if chain["status"]!="ORIGINAL_LABEL_ONLY" or len(chain["versions"])!=1:
            reasons["CHAIN_REVIEW"]+=1;continue
        v=chain["versions"][0]
        if v["revision"]:
            reasons["REVISION_REVIEW"]+=1;continue
        row=db.execute("SELECT q.status,r.id,r.status FROM queue q JOIN runs r ON r.id=(SELECT MAX(id) FROM runs WHERE isin=q.isin) WHERE q.isin=?",(isin,)).fetchone()
        if not row or row[0] not in PASS or row[2]!=row[0]:
            reasons["LATEST_BOUNDARY_NOT_PASSED"]+=1;continue
        observed=db.execute("""SELECT 1 FROM sightings s JOIN requests q ON q.run_id=s.run_id AND q.seq=s.seq
            WHERE s.run_id=? AND s.isin=? AND s.trace=? AND s.source_sha256=? AND q.status='COMMITTED' LIMIT 1""",
            (row[1],isin,v["trace"],v["source_sha256"])).fetchone()
        if not observed:
            reasons["NOT_OBSERVED_IN_LATEST_PASS"]+=1;continue
        raw=db.execute("SELECT record_json FROM versions WHERE isin=? AND trace=? AND source_sha256=?",(isin,v["trace"],v["source_sha256"])).fetchone()
        r.require(raw is not None,"VERSION_MISSING")
        c=json.loads(raw[0])["strict_candidate"]
        selected.append({"isin":isin,"symbol":by[isin]["symbol"],"tracing_no":v["trace"],
            "source_sha256":v["source_sha256"],"published_at":v["published"],"fiscal_end":c["fiscal_end"],
            "period_months":6,"scope":c["scope"],"audit_title_label":"AUDITED","decision_url":c["url"],
            "sheets":[{"sheet_id":sheet,"kind":kind,"menu_label":label} for sheet,kind,label in multi.SHEETS[c["scope"]]],
            "latest_boundary_run":row[1],"status":"HTML_EVIDENCE_CANDIDATE_ONLY","financial_values_verified":False,
            "restatement_chain_verified":False,"ranking_eligible":False})
    # Deterministic ordering, not a financial or investment ranking.
    selected.sort(key=lambda x:(x["isin"],x["fiscal_end"],x["scope"],x["tracing_no"]))
    return {"schema_version":"capital.codal.statement-plan.1","generated_at":now.isoformat(),
        "status":"RESEARCH_ONLY","decision":"NO_TRADE","ranking_eligible":False,
        "official_isin_mapping_verified":False,"financial_values_verified":False,
        "restatement_chain_verified":False,"complete_six_month_coverage":False,
        "map_sha256":digest,"active_cutoff":audit["active_cutoff"],"eligible_reports":len(selected),
        "excluded_group_counts":dict(reasons),"reports":selected,"public_requests":0}
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--map",type=Path,required=True)
    parser.add_argument("--db",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    a=parser.parse_args()
    st=a.db.lstat()
    r.require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o077 and 0<st.st_size<=128*1024*1024,"STATE_FILE")
    db=sqlite3.connect(a.db.absolute().as_uri()+"?mode=ro",uri=True,timeout=3)
    try:
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        data=plan(db,a.map,dt.datetime.now(dt.timezone.utc))
    finally:db.close()
    d.write_new(a.output,data)
    print("STATEMENT_PLAN:",json.dumps({k:v for k,v in data.items() if k!="reports"},ensure_ascii=False))
    for x in data["reports"][:30]:
        print("STATEMENT_CANDIDATE:",json.dumps({k:x[k] for k in ("symbol","isin","tracing_no","fiscal_end","scope","status")},ensure_ascii=False))
if __name__=="__main__":main()
