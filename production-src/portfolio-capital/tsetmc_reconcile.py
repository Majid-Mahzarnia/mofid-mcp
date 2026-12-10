#!/usr/bin/env python3
"""Offline reconciliation of captured TSETMC responses against existing Mofid data."""
import argparse
from collections import Counter
from contextlib import closing
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import stat
import statistics
import sys
import tsetmc_daily_pilot as t

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"portfolio-research"))
import engine as legacy

SOURCE=Path("/var/lib/portfolio-capital-audit/tsetmc-daily-pilot-Q6ulzg/results")
DB=Path("/home/mofid-agent/database/market.db")
PIN={
 "instrument":"fa372b3a5c57f797cb8da6e76630a6623350ea9d413741b80948227caabb06e1",
 "daily-list":"a4fcf3d88e9aeb6dbaaadb11796141d53ae8b558cf01af6aebad18a89798f218",
 "adjustments":"5689d318a023dcf02ad9ab381786895a4e54c9968c488470b51b0c6fb66b75db",
 "single-day":"6ee6fe55be750c475a7baeee3a67930d9dd50a19dff4b3ecea61b06b53155295"}
FIELDS=("priceFirst","priceMax","priceMin","pClosing","pDrCotVal","qTotTran5J")
def require(ok,reason):
    if not ok:raise ValueError(reason)
def private_dir(p):
    s=p.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o077 and p.resolve()==p,"PRIVATE_DIRECTORY")
def read(p):
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        require(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o077 and 0<s.st_size<=t.MAX_BODY,"PRIVATE_ARCHIVE")
        raw=f.read(t.MAX_BODY+1)
    require(len(raw)<=t.MAX_BODY,"ARCHIVE_LIMIT")
    return json.loads(raw),hashlib.sha256(raw).hexdigest(),len(raw)
def timestamp(v):
    try:
        x=dt.datetime.fromisoformat(v.replace("Z","+00:00"))
        return x if x.tzinfo is not None else None
    except (ValueError,TypeError,AttributeError):return None
def event_kind(value):
    # Descriptive metadata only: no corporate action semantics inferred.
    code=None
    if type(value) is int and abs(value)<=10**12:
        code=str(value)
    elif type(value) is float and math.isfinite(value) and abs(value)<=10**12 and value.is_integer():
        code=str(int(value))
    elif type(value) is str and re.fullmatch(r"[0-9A-Za-z_-]{1,24}",value):
        code=value
    return {"corporate_type_code":code,"corporate_type_source_type":type(value).__name__,
            "corporate_type_status":"UNINTERPRETED_CODE" if code is not None else "UNKNOWN_CODE_REVIEW"}
def replay(source,now):
    private_dir(source.parent);private_dir(source)
    m,mhash,_=read(source/"tsetmc-daily-pilot.json")
    require(m["schema_version"]=="capital.tsetmc-daily-pilot.1" and m["status"]=="INDEPENDENT_PROVIDER_DAILY_CANDIDATES_ONLY" and m["decision"]=="NO_TRADE" and m["raw_basis_verified"] is False and m["ranking_eligible"] is False and m["database_writes"]==0,"PILOT_CONTRACT")
    captured=timestamp(m["generated_at"]);require(captured is not None and captured<=now,"CAPTURE_TIMESTAMP")
    records=m["requests"];require(len(records)==4 and {r["name"] for r in records}==set(PIN),"CAPTURE_INVENTORY")
    data={}
    for r in records:
        name=r["name"];obj,h,n=read(source/(name+".json"))
        require(r["status"]=="CAPTURED" and r["http"]==200 and h==r["sha256"]==PIN[name] and n==r["bytes"],"CAPTURE_DIGEST")
        data[name]=obj
    today=captured.astimezone(t.TEHRAN).date()
    identity=t.identity(data["instrument"]);require(identity==m["identity"],"IDENTITY_REPLAY")
    all_rows=t.history(data["daily-list"],today)
    cut=(today-dt.timedelta(days=190)).isoformat()
    rows={k:v for k,v in all_rows.items() if cut<=k<today.isoformat()}
    traded={k:v for k,v in rows.items() if v["status"]!="NO_TRADES"}
    require(traded,"NO_TRADES")
    actual=t.record(data["single-day"]["closingPriceDaily"],today)
    require(actual==traded[max(traded)]==m["daily_history"]["latest_traded"],"SINGLE_DAY_REPLAY")
    require(m["daily_history"]["returned_rows"]==len(all_rows) and m["daily_history"]["completed_in_window"]==len(rows) and m["daily_history"]["traded_rows"]==len(traded),"COUNT_REPLAY")
    require(t.adjustment(data["adjustments"],today)==m["adjustments"],"ADJUSTMENT_REPLAY")
    events=[]
    for r in data["adjustments"]["priceAdjust"]:
        date=t.day(r["dEven"]).isoformat()
        if not cut<=date<today.isoformat():continue
        a=t.number(r["pClosing"]);b=t.number(r["pClosingNotAdjusted"])
        require(a>0 and b>0,"ADJUSTMENT_VALUE")
        events.append({"date":date,**event_kind(r.get("corporateTypeCode")),"pClosing":a,"pClosingNotAdjusted":b,"field_ratio":a/b})
    return captured,rows,events,{"manifest_sha256":mhash,"body_sha256":PIN,"identity":identity,"single_day_replay":True}
def safe_number(x):
    return type(x) in (int,float) and math.isfinite(x) and 0<=x<=10**20
def load_mofid(path,start,end,now):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        u=db.execute("SELECT symbol,asset_group FROM market_universe WHERE isin=?",(t.ISIN,)).fetchall()
        require(len(u)==1 and t.symbol(u[0][0])==t.SYMBOL and u[0][1]=="EQUITY","MOFID_IDENTITY")
        rows=db.execute("SELECT candle_time,open,high,low,close,volume FROM daily_candles WHERE isin=? AND adjusted=1 ORDER BY candle_time LIMIT 10001",(t.ISIN,)).fetchall()
        require(0<len(rows)<=10000,"CANDLE_LIMIT")
        snapshots=db.execute("SELECT snapshot_time,last_trade_date,closing_price,last_price,trade_value FROM market_snapshots WHERE isin=? ORDER BY snapshot_time LIMIT 10001",(t.ISIN,)).fetchall()
        require(len(snapshots)<=10000,"SNAPSHOT_LIMIT")
        db.rollback()
    bars={}
    for stamp,o,h,l,c,v in rows:
        day=legacy.parse_date(stamp).isoformat()
        if not start<=day<=end:continue
        require(day not in bars and all(safe_number(x) for x in (o,h,l,c,v)) and 0<l<=min(o,c)<=max(o,c)<=h,"MOFID_DAILY_CONTRACT")
        bars[day]=(o,h,l,c,v)
    selected={};conflicts=set();invalid=Counter()
    for stamp,trade_date,close,last,value in snapshots:
        observed=timestamp(stamp)
        if observed is None or observed>now:
            invalid["OBSERVED_TIME_REVIEW"]+=1;continue
        try:
            require(isinstance(trade_date,str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[T ].*)?",trade_date),"TRADE_DATE_FORMAT")
            day=dt.date.fromisoformat(trade_date[:10]).isoformat()
        except (ValueError,TypeError):invalid["TRADE_DATE_REVIEW"]+=1;continue
        if not start<=day<=end:continue
        if day>observed.astimezone(t.TEHRAN).date().isoformat() or not all(safe_number(x) for x in (close,last,value)) or close<=0 or last<=0:
            invalid["SNAPSHOT_VALUE_REVIEW"]+=1;continue
        entry=(observed,close,last,value)
        prev=selected.get(day)
        if prev is None or observed>prev[0]:selected[day]=entry;conflicts.discard(day)
        elif observed==prev[0] and entry!=prev:conflicts.add(day)
    return bars,{k:v for k,v in selected.items() if k not in conflicts},sorted(conflicts),dict(invalid)
def compare(rows,bars,snapshots):
    output=[]
    traded=sorted(k for k,r in rows.items() if r["status"]!="NO_TRADES")
    for day in traded:
        r=rows[day];b=bars.get(day);s=snapshots.get(day)
        item={"date":day,"tsetmc":{k:r[k] for k in FIELDS},"tsetmc_price_yesterday":r["priceYesterday"],
              "tsetmc_trade_value":r["qTotCap"],"mofid_adjusted":None,"mofid_snapshot":None}
        if b:
            o,h,l,c,v=b
            item["mofid_adjusted"]={"open":o,"high":h,"low":l,"close":c,"volume":v,
               "close_to_tsetmc_closing":c/r["pClosing"],"close_to_tsetmc_last":c/r["pDrCotVal"],
               "close_equals_tsetmc_closing":c==r["pClosing"],"close_equals_tsetmc_last":c==r["pDrCotVal"],
               "ohl_equal":(o,h,l)==(r["priceFirst"],r["priceMax"],r["priceMin"]),
               "volume_equal":v==r["qTotTran5J"]}
        if s:
            item["mofid_snapshot"]={"observed_at":s[0].isoformat(),"closing_price":s[1],"last_price":s[2],"trade_value":s[3],
               "closing_equal":s[1]==r["pClosing"],"last_equal":s[2]==r["pDrCotVal"],"trade_value_equal":s[3]==r["qTotCap"]}
        output.append(item)
    return output
def distribution(v):
    return {"minimum":min(v),"median":statistics.median(v),"maximum":max(v)} if v else None
def summarize(items):
    b=[r["mofid_adjusted"] for r in items if r["mofid_adjusted"] is not None]
    s=[r["mofid_snapshot"] for r in items if r["mofid_snapshot"] is not None]
    return {"tsetmc_traded_days":len(items),"common_adjusted_days":len(b),"common_snapshot_days":len(s),
      "ohl_exact_matches":sum(x["ohl_equal"] for x in b),"close_exact_matches_closing":sum(x["close_equals_tsetmc_closing"] for x in b),
      "close_exact_matches_last":sum(x["close_equals_tsetmc_last"] for x in b),"volume_exact_matches":sum(x["volume_equal"] for x in b),
      "adjusted_close_to_tsetmc_closing_ratio":distribution([x["close_to_tsetmc_closing"] for x in b]),
      "adjusted_close_to_tsetmc_last_ratio":distribution([x["close_to_tsetmc_last"] for x in b]),
      "snapshot_closing_exact_matches":sum(x["closing_equal"] for x in s),"snapshot_last_exact_matches":sum(x["last_equal"] for x in s),
      "snapshot_trade_value_exact_matches":sum(x["trade_value_equal"] for x in s)}
def event_review(event,items,rows):
    date=event["date"];ordered=sorted(rows)
    before=[x for x in items if x["date"]<date];on=[x for x in items if x["date"]==date];after=[x for x in items if x["date"]>date]
    window=before[-3:]+on+after[:3]
    checks=[]
    for x in window:
        k=x["date"];r=rows[k];prior=[z for z in ordered if z<k and rows[z]["status"]!="NO_TRADES"]
        previous=rows[prior[-1]]["pClosing"] if prior else None
        checks.append({"date":k,"tsetmc_closing":r["pClosing"],"tsetmc_last":r["pDrCotVal"],"tsetmc_price_yesterday":r["priceYesterday"],
            "previous_traded_close":previous,"price_yesterday_equals_previous_traded_close":r["priceYesterday"]==previous if previous is not None else None,
            "closing_matches_event_pClosing":r["pClosing"]==event["pClosing"],"closing_matches_event_pClosingNotAdjusted":r["pClosing"]==event["pClosingNotAdjusted"],
            "price_yesterday_matches_event_pClosing":r["priceYesterday"]==event["pClosing"],"price_yesterday_matches_event_pClosingNotAdjusted":r["priceYesterday"]==event["pClosingNotAdjusted"],
            "mofid_adjusted_close":x["mofid_adjusted"]["close"] if x["mofid_adjusted"] else None})
    return {"event":event,"before":summarize(before),"event_day":summarize(on),"after":summarize(after),"near_event":checks,
            "event_semantics_verified":False}
def run(source,db,now):
    captured,rows,events,proof=replay(source,now)
    start=min(rows);end=max(rows)
    bars,snapshots,conflicts,invalid=load_mofid(db,start,end,now)
    items=compare(rows,bars,snapshots)
    return {"schema_version":"capital.tsetmc-reconciliation.1","generated_at":now.isoformat(),"captured_at":captured.isoformat(),
       "status":"OFFLINE_RECONCILIATION_ONLY","decision":"NO_TRADE","ranking_eligible":False,"raw_basis_verified":False,
       "daily_raw_imports":0,"database_writes":0,"public_requests":0,"source":proof,
       "window":{"first":start,"last":end,"no_trade_dates":sorted(k for k,r in rows.items() if r["status"]=="NO_TRADES"),
           "mofid_only_dates":sorted(set(bars)-set(rows)),"tsetmc_traded_missing_mofid":sorted(x["date"] for x in items if x["mofid_adjusted"] is None)},
       "summary":summarize(items),"latest":items[-1],"snapshot_conflict_dates":conflicts,"snapshot_review_counts":invalid,
       "event_review":[event_review(e,items,rows) for e in events],"daily_comparisons":items,
       "limitations":["Exact source values and ratios are descriptive, not an approval threshold.",
           "Broker snapshots may be intraday and may reflect different capture times; matching does not prove session finality.",
           "The meaning and completeness of adjustment fields, volume/value units and independent price basis remain unverified.",
           "Unknown corporate type codes are retained as review states, never interpreted or used to validate raw prices.",
           "Zero-trade dates are retained separately; no synthetic candles or zero filling."]}
def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output",type=Path,required=True);a=parser.parse_args()
    require(os.geteuid()==0 and a.output.name=="tsetmc-reconciliation.json","ROOT_OUTPUT")
    private_dir(a.output.parent)
    d=run(SOURCE,DB,dt.datetime.now(dt.timezone.utc))
    t.save(a.output,d)
    print("TSETMC_RECONCILIATION:",json.dumps({k:v for k,v in d.items() if k!="daily_comparisons"},ensure_ascii=False,indent=2),flush=True)
    print("OFFLINE_RECONCILIATION: PASS; NO_PROMOTION; NO_TRADE",flush=True)
if __name__=="__main__":main()
