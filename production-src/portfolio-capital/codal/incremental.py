#!/usr/bin/env python3
"""Bounded Codal pagination and versioned metadata pilot, not a coverage claim."""
import argparse
from collections import Counter
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import discovery as d
import statements as s
import normalization_preflight as n
import market_map as m

VERSION="0.1.0-incremental-pilot"
SYMBOL="فولاد"
ISIN="IRO1FOLD0001"
MAX_PAGES=4
def require(ok,reason):
    if not ok:raise d.Stop(reason)
def digest(x):
    return hashlib.sha256(n.dump_key(x).encode()).hexdigest()
def load_map(path):
    raw=n.read_fixed(path)
    p=json.loads(raw)
    require(p.get("schema_version")=="capital.codal.market-map.1" and p.get("status")=="OFFLINE_CANDIDATE_MAP_ONLY" and p.get("decision")=="NO_TRADE","MARKET_MAP_REQUIRED")
    q=p.get("queue");rows=p.get("rows")
    require(isinstance(q,list) and isinstance(rows,list) and 1<=len(q)<=len(rows)<=10000 and len(q)==p["queue_count"] and len(rows)==p["universe"],"QUEUE_SCHEMA")
    by={x["isin"]:x for x in rows}
    require(len(by)==len(rows) and len({x["isin"] for x in q})==len(q),"DUPLICATE_IDENTITY")
    for x in q:
        r=by.get(x["isin"],{})
        require(d.ISIN.fullmatch(x["isin"]) and isinstance(x["symbol"],str) and x["symbol"]==r.get("symbol") and x["status"]=="PENDING_METADATA" and x["next_page"]==1 and x["request_count"]==0 and r.get("collection_route")=="METADATA_DISCOVERY_PENDING" and r.get("candidate",{}).get("catalog_id_source")==x["catalog_id_source"],"QUEUE_EVIDENCE_MISMATCH")
    matches=[x for x in q if x["isin"]==ISIN and x["symbol"]==SYMBOL]
    require(len(matches)==1,"PILOT_NOT_QUEUED")
    issuer=by[ISIN]["candidate"]["name_source"]
    require(m.norm(issuer)==m.norm("فولاد مبارکه اصفهان"),"PILOT_ISSUER_MISMATCH")
    return q,issuer,hashlib.sha256(raw).hexdigest()

def inspect(payload,issuer,now,symbol=SYMBOL):
    require(isinstance(payload,dict) and isinstance(payload.get("Letters"),list),"SEARCH_SCHEMA")
    require(payload.get("IsAttacker") is False,"SOURCE_SECURITY_FLAG_OR_UNKNOWN")
    rows=payload["Letters"]
    require(len(rows)<=200,"PAGE_SIZE")
    require(type(payload.get("Total")) is int and payload["Total"]>=0 and type(payload.get("Page")) is int and payload["Page"]>=0,"PAGE_METADATA_SCHEMA")
    seen=set();traces=[];kept=[];counts=Counter();dates=[];previous=None;out_of_order=0
    for x in rows:
        require(isinstance(x,dict) and m.norm(x.get("Symbol"))==m.norm(symbol),"SYMBOL_MISMATCH")
        trace=x.get("TracingNo")
        require(type(trace) in (str,int) and re.fullmatch(r"[0-9]{1,20}",str(trace)),"TRACE_SCHEMA")
        trace=str(trace)
        require(trace not in seen,"DUPLICATE_TRACE_WITHIN_PAGE")
        seen.add(trace);traces.append(trace)
        date_text=x.get("PublishDateTime")
        published=s.shamsi(date_text)
        if published is None or not isinstance(date_text,str) or not re.search(r"\d{2}:\d{2}:\d{2}$",s.clean(date_text)):
            counts["UNVERIFIED_PUBLICATION_DATE"]+=1;continue
        dates.append(published.isoformat())
        if previous is not None and published>previous:out_of_order+=1
        previous=published
        if published>now:counts["FUTURE_PUBLICATION"]+=1;continue
        if published.date()<s.cutoff(now):counts["OUTSIDE_SIX_MONTH_WINDOW"]+=1;continue
        # The symbol on subsidiary reports is not sufficient issuer evidence.
        candidate,reason=s.candidate(x,symbol,now)
        name_match=m.norm(x.get("CompanyName"))==m.norm(issuer)
        if candidate is not None and name_match:state="STRICT_TITLE_AND_NAME_CANDIDATE"
        elif not name_match:state="ISSUER_NAME_REVIEW"
        else:state=reason or "TITLE_REVIEW"
        counts[state]+=1
        # Preserve source metadata for in-scope reports; never promote revision to original.
        kept.append({"tracing_no":trace,"publication_at":published.isoformat(),"source_sha256":digest(x),
                     "source_record":x,"status":state,"strict_candidate":candidate if name_match else None,
                     "restatement_chain_verified":False,"official_isin_mapping_verified":False})
    return {"trace_sequence":traces,"returned_rows":len(rows),"total_source":payload["Total"],"page_source":payload["Page"],
            "latest_publication":max(dates) if dates else None,"earliest_publication":min(dates) if dates else None,
            "publication_order_violations":out_of_order,"counts":dict(counts),"records":kept}
def create_db(path,queue,map_hash,now):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600);os.close(fd)
    db=sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript("""CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE queue(isin TEXT PRIMARY KEY,symbol TEXT NOT NULL,catalog_id TEXT NOT NULL,priority INTEGER NOT NULL,next_page INTEGER NOT NULL,status TEXT NOT NULL,request_count INTEGER NOT NULL,complete_six_month_coverage INTEGER NOT NULL,last_error TEXT);
CREATE TABLE pages(isin TEXT REFERENCES queue(isin),page_number INTEGER,received_at TEXT,body_sha256 TEXT,body_bytes INTEGER,evidence_json TEXT,PRIMARY KEY(isin,page_number));
CREATE TABLE report_versions(isin TEXT REFERENCES queue(isin),trace TEXT,source_sha256 TEXT,publication_at TEXT,status TEXT,source_json TEXT,first_page INTEGER,PRIMARY KEY(isin,trace,source_sha256));
CREATE TABLE occurrences(isin TEXT,trace TEXT,source_sha256 TEXT,page_number INTEGER,PRIMARY KEY(isin,trace,source_sha256,page_number),FOREIGN KEY(isin,trace,source_sha256) REFERENCES report_versions(isin,trace,source_sha256),FOREIGN KEY(isin,page_number) REFERENCES pages(isin,page_number));""")
    with db:
        db.executemany("INSERT INTO metadata VALUES(?,?)",[(k,n.dump_key(v)) for k,v in {"version":VERSION,"map_sha256":map_hash,"created_at":now.isoformat(),"cutoff":s.cutoff(now).isoformat(),"decision":"NO_TRADE","ranking_eligible":False}.items()])
        db.executemany("INSERT INTO queue VALUES(?,?,?,?,?,?,?,?,?)",[(x["isin"],x["symbol"],x["catalog_id_source"],x["priority"],1,"PENDING_METADATA",0,0,None) for x in queue])
    return db
def run(map_path,out,client,now):
    queue,issuer,map_hash=load_map(map_path)
    db=create_db(out/"incremental-collection.sqlite3",queue,map_hash,now)
    pages=[];seen=set();fingerprints=set();reason=None
    try:
        for page in range(1,MAX_PAGES+1):
            # Record attempt before network I/O; no automatic retry.
            with db:db.execute("UPDATE queue SET request_count=request_count+1,status='REQUEST_IN_PROGRESS' WHERE isin=?",(ISIN,))
            try:
                payload,sha,size=client.get("v2/q",{"Symbol":SYMBOL,"PageNumber":page,"LetterType":6,"search":"true"})
                info=inspect(payload,issuer,now)
                traces=info["trace_sequence"];fingerprint=digest(traces)
                require(fingerprint not in fingerprints,"REPEATED_PAGE")
                overlap=len(seen.intersection(traces))
                require(not traces or overlap<len(traces),"NO_NEW_TRACE_ON_PAGE")
                summary={k:v for k,v in info.items() if k not in ("records","trace_sequence")}
                summary.update(requested_page=page,http_body_sha256=sha,bytes=size,overlap_with_prior_pages=overlap,
                               trace_sequence_sha256=fingerprint,new_trace_count=len(traces)-overlap)
                # Transaction commits evidence and next cursor together. The original map stays unchanged.
                with db:
                    db.execute("INSERT INTO pages VALUES(?,?,?,?,?,?)",(ISIN,page,dt.datetime.now(dt.timezone.utc).isoformat(),sha,size,n.dump_key(summary)))
                    for r in info["records"]:
                        db.execute("INSERT OR IGNORE INTO report_versions VALUES(?,?,?,?,?,?,?)",(ISIN,r["tracing_no"],r["source_sha256"],r["publication_at"],r["status"],n.dump_key(r),page))
                        db.execute("INSERT INTO occurrences VALUES(?,?,?,?)",(ISIN,r["tracing_no"],r["source_sha256"],page))
                    db.execute("UPDATE queue SET next_page=?,status='CHECKPOINT_ONLY',last_error=NULL WHERE isin=?",(page+1,ISIN))
                fingerprints.add(fingerprint);seen.update(traces);pages.append(summary)
                print("PAGE:",json.dumps(summary,ensure_ascii=False),flush=True)
                # Empty page is observed, not proof of completeness.
                if not traces:break
            except d.Stop as e:
                reason=str(e)
                with db:db.execute("UPDATE queue SET status='STOPPED',last_error=? WHERE isin=?",(reason,ISIN))
                break
        require(db.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"SQLITE_INTEGRITY")
        require(not db.execute("PRAGMA foreign_key_check").fetchall(),"SQLITE_FOREIGN_KEYS")
        counts={t:db.execute("SELECT COUNT(*) FROM "+t).fetchone()[0] for t in ("queue","pages","report_versions","occurrences")}
        cands=[]
        for (raw,) in db.execute("SELECT source_json FROM report_versions WHERE status='STRICT_TITLE_AND_NAME_CANDIDATE' ORDER BY publication_at DESC LIMIT 20"):
            cands.append(json.loads(raw)["strict_candidate"])
        checkpoint=db.execute("SELECT next_page,status,request_count,last_error FROM queue WHERE isin=?",(ISIN,)).fetchone()
        report={"schema_version":"capital.codal.incremental-pilot.1","version":VERSION,"generated_at":now.isoformat(),
                "status":"STOPPED_INCOMPLETE" if reason else "PAGINATION_PILOT_ONLY","decision":"NO_TRADE","ranking_eligible":False,
                "symbol":SYMBOL,"isin":ISIN,"history_cutoff":s.cutoff(now).isoformat(),"request_count":client.count,"pages":pages,
                "queue_count":len(queue),"sqlite_counts":counts,"strict_candidates":cands,"stop_reason":reason,
                "checkpoint":{"next_page":checkpoint[0],"status":checkpoint[1],"attempts":checkpoint[2],"last_error":checkpoint[3]},
                "complete_six_month_coverage":False,"page_source_semantics_verified":False,"safe_cross_run_resume_verified":False,
                "restatement_chain_verified":False,"official_isin_mapping_verified":False,
                "limitations":["PageNumber live contract requires verification","Page and Total source meanings not assumed","Mutable paging requires revalidation before resuming","Only in-window publication records persisted; comparison dates not independent history"]}
        d.write_new(out/"incremental-pilot.json",report)
        print(json.dumps({k:v for k,v in report.items() if k!="pages"},ensure_ascii=False))
        print("SQLITE_INTEGRITY: PASS",counts)
        print("CODAL_INCREMENTAL:",report["status"])
        return 2 if reason else 0
    finally:db.close()
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--map",type=Path,required=True);p.add_argument("--output-dir",type=Path,required=True)
    a=p.parse_args()
    require(a.output_dir.is_dir() and not a.output_dir.is_symlink() and not any(a.output_dir.iterdir()),"NEW_OUTPUT_DIRECTORY_REQUIRED")
    return run(a.map,a.output_dir,d.Client(),dt.datetime.now(dt.timezone.utc))
if __name__=="__main__":raise SystemExit(main())
