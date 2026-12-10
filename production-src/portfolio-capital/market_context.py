#!/usr/bin/env python3
"""Read-only public market execution, money-flow and breadth evidence. No orders."""
import argparse
from collections import Counter,defaultdict
from contextlib import closing
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import statistics as st
import engine as e
import opportunities as o

VERSION="0.1.0-market-context"
WINDOWS=(1,5,10,20,30)
MAX_ROWS=1500000
MAX_FLOW=300000
MAX_SNAPSHOT=300000
MAX_OUTPUT=32*1024*1024
FIELDS=("retail_buy_per_capita_irr","retail_sell_per_capita_irr","buyer_power","net_retail_money_irr")
def require(ok,reason):
    if not ok:raise ValueError(reason)
def stamp(x):
    try:
        v=dt.datetime.fromisoformat(x.replace("Z","+00:00"))
        return v if v.tzinfo is not None else None
    except (ValueError,TypeError,AttributeError):return None
def iso_day(x):
    try:
        d=dt.date.fromisoformat(x)
        return d.isoformat() if d.isoformat()==x else None
    except (ValueError,TypeError):return None
def bounded(db,sql,cap):
    rows=db.execute(sql+" LIMIT ?",(cap+1,)).fetchall()
    require(len(rows)<=cap,"ROW_BUDGET")
    return rows
def load(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        u=bounded(db,"SELECT isin,symbol FROM market_universe WHERE asset_group='EQUITY' AND substr(isin,-1)='1' ORDER BY isin",10000)
        require(u and len({x[0] for x in u})==len(u) and all(e.ISIN.fullmatch(x[0]) for x in u),"UNIVERSE")
        c=bounded(db,"""SELECT c.isin,c.adjusted,c.candle_time,c.open,c.high,c.low,c.close,c.volume
            FROM daily_candles c JOIN market_universe u ON u.isin=c.isin
            WHERE u.asset_group='EQUITY' AND substr(u.isin,-1)='1' AND c.adjusted IN (0,1)
            ORDER BY c.isin,c.adjusted,c.candle_time""",MAX_ROWS)
        tables={x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        snapshots=bounded(db,"""SELECT m.isin,m.snapshot_time,m.closing_price,m.last_price,m.trade_value,m.last_trade_date,m.liquidity_percentile
            FROM market_snapshots m JOIN market_universe u ON u.isin=m.isin
            WHERE u.asset_group='EQUITY' AND substr(u.isin,-1)='1' ORDER BY m.isin,m.snapshot_time""",MAX_SNAPSHOT) if "market_snapshots" in tables else []
        if "money_flow_observations" in tables:
            size=db.execute("""SELECT COALESCE(SUM(CASE WHEN length(CAST(m.payload_json AS BLOB))<=65536
                THEN length(CAST(m.payload_json AS BLOB)) ELSE 0 END),0)
                FROM money_flow_observations m JOIN market_universe u ON u.isin=m.isin
                WHERE u.asset_group='EQUITY' AND substr(u.isin,-1)='1'""").fetchone()[0]
            require(size<=128*1024*1024,"FLOW_PAYLOAD_BUDGET")
        # Do not load discovery samples as verified observations.
        flow=bounded(db,"""SELECT m.isin,m.observed_at,m.trade_date,m.source,m.status,
            m.retail_buy_per_capita_irr,m.retail_sell_per_capita_irr,m.buyer_power,m.net_retail_money_irr,
            CASE WHEN length(CAST(m.payload_json AS BLOB))<=65536 THEN m.payload_json ELSE NULL END
            FROM money_flow_observations m JOIN market_universe u ON u.isin=m.isin
            WHERE u.asset_group='EQUITY' AND substr(u.isin,-1)='1' ORDER BY m.isin,m.observed_at,m.id""",MAX_FLOW) if "money_flow_observations" in tables else []
        counts={t:db.execute("SELECT COUNT(*) FROM "+t).fetchone()[0] if t in tables else None for t in
            ("money_flow_observations","money_flow_symbol_samples","money_flow_discovery_samples","market_snapshots","trade_level_history")}
        db.rollback()
    return u,c,snapshots,flow,counts

def bar_maps(universe,records,today):
    cutoff=e.months_before(today,6);raw=defaultdict(list);errors={}
    for isin,adjusted,*row in records:
        try:day=e.legacy.parse_date(row[0])
        except (ValueError,TypeError,OverflowError,OSError,AttributeError):
            errors[(isin,adjusted)]="INVALID_TIMESTAMP";continue
        if day<cutoff or day==today:continue
        raw[(isin,adjusted)].append(row)
    result={}
    for isin,_ in universe:
        for adj in (0,1):
            key=(isin,adj)
            if key in errors:result[key]={};continue
            try:result[key]={r[0]:r for r in e.validated_rows(raw[key],today)}
            except (ValueError,TypeError,OverflowError,OSError,AttributeError):
                errors[key]="INVALID_OR_DUPLICATE_BAR";result[key]={}
    return result,errors,cutoff

def newest(rows,now,day_key=None):
    """Newest timestamp, no fallback after a conflicting newest observation."""
    chosen={};conflicts=set();bad=Counter()
    for row in rows:
        t=stamp(row[1])
        if t is None or t>now:
            bad["INVALID_OR_FUTURE_TIMESTAMP"]+=1;continue
        key=(row[0],day_key(row)) if day_key else row[0]
        if day_key and key[1] is None:bad["INVALID_TRADE_DATE"]+=1;continue
        prev=chosen.get(key)
        if prev is None or t>prev[0]:chosen[key]=(t,row);conflicts.discard(key)
        elif t==prev[0] and row!=prev[1]:conflicts.add(key)
    return {k:v[1] for k,v in chosen.items() if k not in conflicts},conflicts,dict(bad)

def flow_value(row,now):
    isin,observed,day,source,status,buy,sell,power,net,payload=row
    t=stamp(observed);day=iso_day(day)
    if t is None or day is None or t>now or t.astimezone(e.TEHRAN).date().isoformat()<day:return None,"TIME_ALIGNMENT_REVIEW"
    if source!="MOFID" or status!="VALID":return None,"SOURCE_STATUS_REVIEW"
    if not all(type(v) is int for v in (buy,sell,net)) or buy<0 or sell<=0 or not e.finite(power) or power<0:return None,"INVALID_METRICS"
    calculated=buy/sell
    if abs(calculated-power)>max(.02,abs(calculated)*.01):return None,"BUYER_POWER_MISMATCH"
    try:
        p=json.loads(payload)
        if not isinstance(p,dict) or p.get("source_precision")!="DISPLAY_ROUNDED" or any(p.get(k)!=v for k,v in zip(FIELDS,(buy,sell,power,net))):return None,"PAYLOAD_MISMATCH"
    except (ValueError,TypeError,RecursionError):return None,"PAYLOAD_UNAVAILABLE"
    return {"observed_at":observed,"trade_date":day,"retail_buy_per_capita_irr":buy,
        "retail_sell_per_capita_irr":sell,"buyer_power":power,"net_retail_money_irr":net,
        "precision":"DISPLAY_ROUNDED","session_final_verified":False},None

def flow_windows(isin,calendar,index,conflicts,now):
    result={}
    for n in WINDOWS:
        days=calendar[-n:];values=[];reasons=Counter()
        for day in days:
            key=(isin,day)
            if key in conflicts:reasons["LATEST_TIMESTAMP_CONFLICT"]+=1;continue
            row=index.get(key)
            if row is None:reasons["OBSERVATION_MISSING"]+=1;continue
            value,reason=flow_value(row,now)
            if value is None:reasons[reason]+=1
            else:values.append(value)
        full=len(days)==n and len(values)==n
        result[str(n)]={"expected_dates":n,"observed_calendar_dates":len(days),"valid_observations":len(values),
            "missing_or_invalid":n-len(values),"reasons":dict(reasons),
            "status":"COMPLETE_OBSERVED_WINDOW_ONLY" if full else "INSUFFICIENT_EVIDENCE",
            "net_retail_money_irr_observed_sum":sum(x["net_retail_money_irr"] for x in values) if full else None,
            "positive_flow_dates":sum(x["net_retail_money_irr"]>0 for x in values) if full else None,
            "median_buyer_power":round(st.median(x["buyer_power"] for x in values),6) if full else None,
            "latest_observation":values[-1] if n==1 and full else None,
            "session_final_verified":False,"point_in_time_history_verified":False}
    return result

def execution(adj,raw,snapshot,asof,now):
    a=adj.get(asof);r=raw.get(asof)
    liq=o.liquidity(snapshot[1:] if snapshot else None,asof,now,e.legacy.parse_date)
    out={"status":"INSUFFICIENT_EVIDENCE","liquidity":liq,"raw_adjusted_same_date":bool(a and r),
        "raw_close":r[4] if r else None,"adjusted_close":a[4] if a else None,
        "raw_adjusted_close_ratio":r[4]/a[4] if r and a else None,
        "raw_snapshot_close_matches":None,"raw_positive_volume":bool(r and r[5]>0),
        "bid_ask_verified":False,"order_book_depth_verified":False,"queue_verified":False,
        "halt_status_verified":False,"price_limits_verified":False,"actual_fee_schedule_verified":False,
        "execution_verified":False,"entry_price":None,"exit_price":None,"decision":"NO_TRADE"}
    quote=liq.get("closing_price_source_irr")
    if liq["status"]=="OBSERVED_SNAPSHOT_ONLY" and r and quote is not None:
        out["raw_snapshot_close_matches"]=math.isclose(r[4],quote,rel_tol=0,abs_tol=0)
        out["status"]="MATCHED_PRICE_EVIDENCE_ONLY" if out["raw_snapshot_close_matches"] and r[5]>0 else "PRICE_OR_VOLUME_REVIEW"
    return out

def breadth_window(universe,maps,calendar,h):
    n=len(universe);counts=Counter();returns=[]
    if len(calendar)<=h:
        return {"status":"INSUFFICIENT_EVIDENCE","universe":n,"positive":0,"negative":0,"flat":0,"unavailable":n,
            "positive_fraction_bounds_percent":[0,100],"median_return_percent":None}
    path=calendar[-h-1:]
    for isin,_ in universe:
        bars=maps[isin,1]
        if any(day not in bars or bars[day][5]<=0 for day in path):
            counts["unavailable"]+=1;continue
        v=100*(bars[path[-1]][4]/bars[path[0]][4]-1)
        require(e.finite(v),"NONFINITE_BREADTH")
        returns.append(v);counts["positive" if v>0 else "negative" if v<0 else "flat"]+=1
    return {"status":"OBSERVED_SURVIVING_UNIVERSE_ONLY","universe":n,"from":path[0],"through":path[-1],
        **{k:counts[k] for k in ("positive","negative","flat","unavailable")},
        "positive_fraction_bounds_percent":[round(100*counts["positive"]/n,6),round(100*(counts["positive"]+counts["unavailable"])/n,6)],
        "median_return_percent":round(st.median(returns),6) if returns else None}

def run(path,now):
    u,c,sn,flow,counts=load(path)
    maps,errors,cutoff=bar_maps(u,c,now.astimezone(e.TEHRAN).date())
    calendar=sorted({day for (isin,adj),bars in maps.items() if adj==1 for day,b in bars.items() if b[5]>0})
    require(1<len(calendar)<=190,"NO_COMPLETED_MARKET_CALENDAR")
    asof=calendar[-1]
    snaps,snap_conf,snap_bad=newest(sn,now)
    obs,flow_conf,flow_bad=newest(flow,now,lambda r:iso_day(r[2]))
    items={};fingerprint=hashlib.sha256()
    for isin,symbol in u:
        ex=execution(maps[isin,1],maps[isin,0],snaps.get(isin),asof,now)
        fw=flow_windows(isin,calendar,obs,flow_conf,now)
        items[isin]={"symbol":symbol,"execution":ex,"money_flow":fw,"decision":"NO_TRADE","ranking_eligible":False}
        fingerprint.update(json.dumps([isin,symbol,ex,fw],sort_keys=True,ensure_ascii=False,allow_nan=False).encode()+b"\n")
    breadth={str(h):breadth_window(u,maps,calendar,h) for h in WINDOWS}
    return {"schema_version":"capital.market-context.1","model_version":VERSION,"generated_at":now.isoformat(),
        "status":"RESEARCH_ONLY","decision":"NO_TRADE","ranking_eligible":False,"trade_actions_available":False,
        "market_regime":"UNKNOWN","official_calendar_verified":False,"execution_verified":False,
        "money_flow_final_session_verified":False,"forecast_status":"UNKNOWN",
        "scope":{"from":cutoff.isoformat(),"asof":asof,"observed_calendar_dates":len(calendar),"universe":len(u)},
        "source_table_counts":counts,"loaded_candles_by_adjusted":dict(Counter(str(x[1]) for x in c)),
        "invalid_symbol_series":len(errors),"loaded_snapshot_rows":len(sn),"loaded_flow_rows":len(flow),
        "snapshot_timestamp_conflicts":len(snap_conf),"flow_timestamp_conflicts":len(flow_conf),
        "snapshot_timestamp_rejections":snap_bad,"flow_timestamp_rejections":flow_bad,
        "execution_status_counts":dict(Counter(x["execution"]["status"] for x in items.values())),
        "liquidity_status_counts":dict(Counter(x["execution"]["liquidity"]["status"] for x in items.values())),
        "raw_adjusted_same_date_count":sum(x["execution"]["raw_adjusted_same_date"] for x in items.values()),
        "flow_complete_observed_windows":{str(n):sum(x["money_flow"][str(n)]["status"]=="COMPLETE_OBSERVED_WINDOW_ONLY" for x in items.values()) for n in WINDOWS},
        "breadth":breadth,"source_fingerprint":fingerprint.hexdigest(),"symbols":items,
        "limitations":["Latest observed flow values may be intraday or rounded; daily finality is not verified.",
            "Missing flow is not zero; repeated snapshots are not summed as different sessions.",
            "Price matches do not establish bid/ask, queue, market impact, or executable fills.",
            "Breadth uses current surviving primary-equity candidates and inferred common calendar, not an official index or validated regime."]}
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--db",type=Path,default=Path("/home/mofid-agent/database/market.db"))
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    require(args.output.name=="market-context.json" and not args.output.exists() and not args.output.is_symlink(),"NEW_OUTPUT_REQUIRED")
    report=run(args.db,dt.datetime.now(dt.timezone.utc))
    raw=json.dumps(report,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    require(len(raw)<=MAX_OUTPUT,"REPORT_BUDGET")
    fd=os.open(args.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    print("MARKET_CONTEXT:",json.dumps({k:v for k,v in report.items() if k not in ("symbols","limitations")},ensure_ascii=False),flush=True)
    print("MARKET_CONTEXT_AUDIT: PASS; RESEARCH_ONLY; NO_TRADE",flush=True)
if __name__=="__main__":main()
