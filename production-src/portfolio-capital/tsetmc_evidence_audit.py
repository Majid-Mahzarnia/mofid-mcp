#!/usr/bin/env python3
"""Read-only replay of completed TSETMC captures and Mofid price evidence."""
import argparse
from collections import Counter
from contextlib import closing
import datetime as dt
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
import tsetmc_collector as w

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"portfolio-research"))
import engine as legacy
MAX_ROWS=10000
MAX_TOTAL_BYTES=256*1024*1024
def require(ok,reason):
    if not ok:raise ValueError(reason)
def ro(path):
    require(path.is_file() and not path.is_symlink(),"SOURCE_DATABASE")
    db=sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)
    db.row_factory=sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    return db
def capture(root,row,req,purpose,budget):
    i=row["isin"]
    require(req["isin"]==i and req["purpose"]==purpose and req["status"]=="CAPTURED" and req["http"]==200 and req["reason"] is None,"REQUEST_CONTRACT")
    name=str(req["id"])+"-"+i+"-"+purpose+".json"
    require(req["evidence_file"]==name and isinstance(req["sha256"],str) and re.fullmatch(r"[a-f0-9]{64}",req["sha256"]),"REQUEST_FILENAME")
    size=req["bytes"];require(type(size) is int and 0<size<=w.t.MAX_BODY,"REQUEST_SIZE")
    budget[0]+=size;require(budget[0]<=MAX_TOTAL_BYTES,"ARCHIVE_BUDGET")
    raw=w.read_raw(root/"evidence"/name,req["sha256"])
    require(len(raw)==size,"CAPTURE_LENGTH")
    return json.loads(raw)
def replay(root,row,requests,stored,budget):
    i=row["isin"];code=row["ins_code"]
    require(w.c.isin(i)==i and w.c.code(code)==code and row["status"]=="DAILY_CANDIDATES_ONLY","QUEUE_IDENTITY")
    req={x["purpose"]:x for x in requests}
    require(len(req)==len(requests) and set(req) in ({"identity","daily","adjustments","single"},{"daily","adjustments","single"}),"REQUEST_INVENTORY")
    if "identity" in req:
        obj=capture(root,row,req["identity"],"identity",budget)
        require(req["identity"]["endpoint"]==w.endpoint(code,"identity") and req["identity"]["sha256"]==row["identity_sha256"],"IDENTITY_PROVENANCE")
    else:
        require(i in w.SEEDS and w.SEEDS[i][0]==code and w.SEEDS[i][2]==row["identity_sha256"],"SEED_PROVENANCE")
        raw=w.read_raw(root/"evidence"/(i+"-identity-seed.json"),row["identity_sha256"])
        budget[0]+=len(raw);require(budget[0]<=MAX_TOTAL_BYTES,"ARCHIVE_BUDGET")
        obj=json.loads(raw)
    require(w.c.confirm(obj,dict(row))=="EXACT_INFO_IDENTITY_MATCH","IDENTITY_REPLAY")
    today=w.ts(req["daily"]["started_at"]).astimezone(w.t.TEHRAN).date()
    require(today<=w.now().astimezone(w.t.TEHRAN).date(),"FUTURE_CAPTURE")
    require(req["daily"]["endpoint"]==w.endpoint(code,"daily"),"DAILY_ENDPOINT")
    rows,traded,n=w.history(capture(root,row,req["daily"],"daily",budget),code,today)
    require(req["adjustments"]["endpoint"]==w.endpoint(code,"adjustments"),"ADJUSTMENT_ENDPOINT")
    obj=capture(root,row,req["adjustments"],"adjustments",budget)
    a=w.adjust(obj,code,today)
    latest=max(traded)
    require(req["single"]["endpoint"]==w.endpoint(code,"single",latest),"SINGLE_ENDPOINT")
    one=capture(root,row,req["single"],"single",budget)
    require(w.row_record(one["closingPriceDaily"],code,today)==traded[latest],"SINGLE_REPLAY")
    expected=[(i,*v,req["daily"]["sha256"]) for _,v in sorted(rows.items())]
    require(expected==[tuple(x) for x in stored],"CANDIDATE_DATABASE_REPLAY")
    summary=json.loads(row["summary_json"])
    require(summary["isin"]==i and summary["status"]=="DAILY_CANDIDATES_ONLY" and summary["raw_basis_verified"] is False
        and summary["ranking_eligible"] is False and summary["returned_rows"]==n
        and summary["completed_rows"]==len(rows) and summary["traded_rows"]==len(traded)
        and summary["no_trade_rows"]==len(rows)-len(traded) and summary["adjustments"]==a
        and summary["first_date"]==min(rows) and summary["last_date"]==max(rows)
        and summary["latest_traded_date"]==latest and summary["single_day_fields_match"] is True,"SUMMARY_REPLAY")
    events=sorted({w.t.day(x["dEven"]).isoformat() for x in obj["priceAdjust"] if min(rows)<=w.t.day(x["dEven"]).isoformat()<=max(rows)})
    return rows,traded,events
def market(db,i,symbol,first,last):
    u=db.execute("SELECT symbol,asset_group FROM market_universe WHERE isin=?",(i,)).fetchall()
    require(len(u)==1 and w.c.symbol(u[0][0])==w.c.symbol(symbol) and u[0][1]=="EQUITY","MOFID_IDENTITY")
    rows=db.execute("SELECT candle_time,open,high,low,close,volume FROM daily_candles WHERE isin=? AND adjusted=1 ORDER BY candle_time LIMIT ?",(i,MAX_ROWS+1)).fetchall()
    require(len(rows)<=MAX_ROWS,"MOFID_ROW_LIMIT")
    bars={}
    for ts,o,h,l,c,v in rows:
        day=legacy.parse_date(ts).isoformat()
        if not first<=day<=last:continue
        require(day not in bars and all(type(x) in (int,float) and math.isfinite(x) for x in (o,h,l,c,v)) and 0<l<=min(o,c)<=max(o,c)<=h and v>=0,"MOFID_PRICE_CONTRACT")
        bars[day]=(o,h,l,c,v)
    rows=db.execute("SELECT snapshot_time,last_trade_date,closing_price,last_price,trade_value FROM market_snapshots WHERE isin=? ORDER BY snapshot_time LIMIT ?",(i,MAX_ROWS+1)).fetchall()
    require(len(rows)<=MAX_ROWS,"MOFID_SNAPSHOT_LIMIT")
    snapshots={};conflicts=set();invalid=0
    for stamp,date,close,last_price,value in rows:
        try:
            require(isinstance(date,str) and dt.date.fromisoformat(date[:10]).isoformat()==date[:10],"SNAPSHOT_DATE")
            day=date[:10]
            if not first<=day<=last:continue
            t=w.ts(stamp)
            require(t<=w.now() and day<=t.astimezone(w.t.TEHRAN).date().isoformat()
                and all(type(x) in (int,float) and math.isfinite(x) and x>=0 for x in (close,last_price,value))
                and close>0 and last_price>0,"SNAPSHOT_VALUES")
        except (ValueError,TypeError,AttributeError,OverflowError):
            invalid+=1;continue
        item=(t,close,last_price,value)
        prev=snapshots.get(day)
        if prev is None or t>prev[0]:snapshots[day]=item;conflicts.discard(day)
        elif t==prev[0] and item!=prev:conflicts.add(day)
    return bars,{k:v for k,v in snapshots.items() if k not in conflicts},len(conflicts),invalid
def compare(traded,bars,snaps,events):
    counts=Counter();latest=None
    for day,raw in sorted(traded.items()):
        _,_,o,h,l,c,last,prev,v,trades,value=raw
        b=bars.get(day);s=snaps.get(day)
        counts["traded"]+=1
        if b is not None:
            counts["common_candles"]+=1
            counts["ohl_exact"]+=b[:3]==(o,h,l)
            counts["close_equals_last"]+=b[3]==last
            counts["close_equals_closing"]+=b[3]==c
            counts["volume_exact"]+=b[4]==v
            if events and day>events[-1]:
                counts["after_latest_event_common"]+=1
                counts["after_latest_event_ohl_last_exact"]+=b[:4]==(o,h,l,last)
        if s is not None:
            counts["common_snapshots"]+=1
            counts["snapshot_all_exact"]+=s[1:]==(c,last,value)
        latest={"date":day,"tsetmc_closing":c,"tsetmc_last":last,"mofid_candle_close":b[3] if b else None,
            "mofid_snapshot_closing":s[1] if s else None,"mofid_snapshot_last":s[2] if s else None}
    return dict(counts),latest
def run(root,dbpath):
    w.r.private_dir(root);w.r.private_dir(root/"evidence")
    captured=[]
    with closing(ro(root/"queue.db")) as db:
        q=list(db.execute("SELECT * FROM queue ORDER BY isin"))
        require(len(q)==609,"QUEUE_COUNT")
        counts=dict(Counter(x["status"] for x in q))
        req_count=db.execute("SELECT COUNT(*) FROM requests").fetchone()[0]
        for x in q:
            if x["status"]!="DAILY_CANDIDATES_ONLY":continue
            requests=list(db.execute("SELECT * FROM requests WHERE isin=? ORDER BY id",(x["isin"],)))
            rows=list(db.execute("SELECT * FROM daily_candidates WHERE isin=? ORDER BY trade_date LIMIT ?",(x["isin"],MAX_ROWS+1)))
            require(len(rows)<=MAX_ROWS,"CANDIDATE_ROW_LIMIT")
            captured.append((x,requests,rows))
        db.rollback()
    # Immutable captures for completed symbols can now be replayed without locking the collector.
    output=[];budget=[0];totals=Counter();errors=Counter()
    with closing(ro(dbpath)) as db:
        for x,requests,rows in captured:
            i=x["isin"]
            d={"isin":i,"symbol":x["symbol"],"raw_basis_verified":False,"ranking_eligible":False}
            try:
                raw,traded,events=replay(root,x,requests,rows,budget)
                d.update(archive_replay="PASS",traded_days=len(traded),adjustment_dates=events)
            except Exception as exc:
                why=w.reason(exc);errors["ARCHIVE_"+why]+=1;d.update(archive_replay="REVIEW",reason=why);output.append(d);continue
            try:
                bars,snaps,conflicts,invalid=market(db,i,x["symbol"],min(raw),max(raw))
                result,latest=compare(traded,bars,snaps,events)
                totals.update(result);d.update(comparison=result,latest=latest,snapshot_conflicts=conflicts,snapshot_invalid=invalid)
            except Exception as exc:
                why=w.reason(exc);errors["MOFID_"+why]+=1;d["comparison_review"]=why
            output.append(d)
        db.rollback()
    return {"schema_version":"capital.tsetmc-evidence-audit.1","generated_at":w.stamp(),"status":"OFFLINE_EVIDENCE_REVIEW_ONLY",
        "queue_snapshot_counts":counts,"queue_snapshot_requests":req_count,"symbols_checked":len(output),
        "archive_replay_pass":sum(d["archive_replay"]=="PASS" for d in output),"comparison_totals":dict(totals),"errors":dict(errors),
        "archive_bytes_replayed":budget[0],"symbols":output,"public_requests":0,"production_database_writes":0,
        "raw_basis_verified":False,"ranking_eligible":False,"decision":"NO_TRADE",
        "limitations":["Only symbols completed at the queue snapshot are audited; later captures are excluded.",
            "Exact equality is descriptive and does not prove corporate action completeness, session finality or raw price basis.",
            "Mofid snapshot timestamps can be intraday; no mismatch is automatically repaired."]}
def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output",type=Path,required=True);a=parser.parse_args()
    require(os.geteuid()==0 and a.output.name=="tsetmc-evidence-audit.json","OUTPUT_SCOPE")
    w.r.private_dir(a.output.parent)
    report=run(w.ROOT,w.c.DB)
    # This report may include hundreds of public-market symbols, but no account rows.
    w.save_new(a.output,w.encoded(report))
    print("TSETMC_EVIDENCE_AUDIT:",json.dumps({k:v for k,v in report.items() if k!="symbols"},ensure_ascii=False,indent=2),flush=True)
    for d in report["symbols"]:
        if d["archive_replay"]!="PASS" or "comparison_review" in d:
            print("EVIDENCE_REVIEW:",json.dumps(d,ensure_ascii=False),flush=True)
    print("OFFLINE_EVIDENCE_REPLAY:", "REVIEW" if report["errors"] else "PASS",flush=True)
    return 2 if report["errors"] or not report["symbols_checked"] else 0
if __name__=="__main__":raise SystemExit(main())
