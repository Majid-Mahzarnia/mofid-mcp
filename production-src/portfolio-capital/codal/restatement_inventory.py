#!/usr/bin/env python3
"""Read-only inventory of possible restatement chains. Titles are not proof."""
import argparse
from collections import Counter,defaultdict
import datetime as dt
import json
import os
from pathlib import Path
import sqlite3
import stat
import discovery as d
import incremental as i
import market_map as m
import statements as s
import worker as w

def require(ok,reason):
    if not ok:raise d.Stop(reason)
def classify(items):
    counts=Counter(x["trace"] for x in items)
    if any(n>1 for n in counts.values()):return "TRACE_VERSION_CONFLICT_REVIEW"
    original=[x for x in items if not x["revision"]]
    revision=[x for x in items if x["revision"]]
    if not revision:return "ORIGINAL_LABEL_ONLY" if len(original)==1 else "MULTIPLE_ORIGINAL_LABELS_REVIEW"
    if not original:return "ORIGINAL_NOT_OBSERVED"
    if len(original)!=1:return "AMBIGUOUS_ORIGINAL_REVIEW"
    stamps=[x["published"] for x in items]
    if len(set(stamps))!=len(stamps) or any(x["published"]<=original[0]["published"] for x in revision):
        return "PUBLICATION_SEQUENCE_REVIEW"
    return "TITLE_SEQUENCE_CANDIDATE_ONLY"
def audit(db,map_path,now):
    q,digest=w.get_queue(map_path)
    by={x["isin"]:x for x in q}
    meta=dict(db.execute("SELECT key,value FROM meta"))
    require(meta.get("map_sha256")==digest and meta.get("decision")=="NO_TRADE","STATE_SOURCE_MISMATCH")
    require(db.execute("PRAGMA quick_check").fetchall()==[("ok",)],"SQLITE_INTEGRITY")
    require(not db.execute("PRAGMA foreign_key_check").fetchall(),"SQLITE_FOREIGN_KEYS")
    groups=defaultdict(list);seen=Counter();traces=Counter()
    cutoff=s.cutoff(now).isoformat()
    for isin,trace,sha,pub,state,raw in db.execute("SELECT isin,trace,source_sha256,publication_at,status,record_json FROM versions"):
        x=json.loads(raw)
        require(isin in by and x["tracing_no"]==trace and x["source_sha256"]==sha and x["publication_at"]==pub and x["status"]==state and i.digest(x["source_record"])==sha,"VERSION_EVIDENCE_MISMATCH")
        seen[state]+=1
        if pub[:10]<cutoff:continue
        traces[(isin,trace)]+=1
        if state!="STRICT_TITLE_AND_NAME_CANDIDATE":continue
        issuer=by[isin]
        c,reason=s.candidate(x["source_record"],issuer["symbol"],now)
        require(c is not None and c==x["strict_candidate"] and m.norm(c["company_name"])==m.norm(issuer["issuer"]),"STRICT_CANDIDATE_MISMATCH")
        key=(isin,c["fiscal_end"],c["period_months"],c["scope"],c["audit_title_label"])
        published=dt.datetime.fromisoformat(pub)
        require(published.tzinfo is not None and published<=now,"PUBLICATION_TIMESTAMP")
        groups[key].append({"trace":trace,"source_sha256":sha,"published":published,"revision":c["revision_title_label"]})
    chains=[];counts=Counter()
    for key,items in sorted(groups.items()):
        status=classify(items)
        if any(traces[(key[0],x["trace"])]>1 for x in items):status="TRACE_VERSION_CONFLICT_REVIEW"
        counts[status]+=1
        chains.append({"isin":key[0],"fiscal_end":key[1],"period_months":key[2],"scope":key[3],"audit_title_label":key[4],
            "status":status,"restatement_chain_verified":False,
            "versions":[{**x,"published":x["published"].isoformat()} for x in sorted(items,key=lambda x:(x["published"],x["trace"],x["source_sha256"]))]})
    return {"schema_version":"capital.codal.restatement-inventory.1","generated_at":now.isoformat(),
        "status":"RESEARCH_ONLY","decision":"NO_TRADE","ranking_eligible":False,"restatement_chain_verified":False,
        "official_isin_mapping_verified":False,"financial_values_verified":False,"complete_six_month_coverage":False,
        "active_cutoff":cutoff,"map_sha256":digest,"stored_version_counts":dict(seen),
        "active_trace_version_conflicts":sum(v>1 for v in traces.values()),"group_counts":dict(counts),"chains":chains}
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--map",type=Path,required=True)
    parser.add_argument("--db",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    a=parser.parse_args()
    st=a.db.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o077 and 0<st.st_size<=128*1024*1024,"STATE_FILE")
    db=sqlite3.connect(a.db.absolute().as_uri()+"?mode=ro",uri=True,timeout=3)
    try:
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        result=audit(db,a.map,dt.datetime.now(dt.timezone.utc))
    finally:db.close()
    d.write_new(a.output,result)
    print("RESTATEMENT_INVENTORY:",json.dumps({k:v for k,v in result.items() if k!="chains"},ensure_ascii=False))
if __name__=="__main__":main()
