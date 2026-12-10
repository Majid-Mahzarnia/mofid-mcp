#!/usr/bin/env python3
"""Read-only cost-adjusted audit of existing trade-level research; no new entry prices or orders."""
import argparse
from collections import Counter
from contextlib import closing
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import engine as e
import market_context as m
import downside_research as d

HORIZONS=("short","swing","medium","long")
MAX_LEVEL_ROWS=100000
MAX_PAYLOAD=65536
MAX_BYTES=128*1024*1024
MAX_AGE=48*3600
STATUS_WITH_LEVELS={"RESEARCH_SETUP","WAIT_FOR_ENTRY_ZONE","RISK_TOO_HIGH","INSUFFICIENT_RISK_REWARD"}
def require(ok,reason):
    if not ok:raise ValueError(reason)
def positive(v):return e.finite(v) and v>0
def close_to(v,expected):
    return e.finite(v) and math.isclose(v,expected,rel_tol=0,abs_tol=0.000051)
def geometry(entry,stop,target,cost):
    require(all(positive(x) for x in (entry,stop,target)) and stop<entry<target,"LEVEL_GEOMETRY")
    loss=-e.net_return(entry,stop,cost)
    gain=e.net_return(entry,target,cost)
    floor=d.cost_geometry(cost)
    return {"hypothetical_stop_net_loss_percent":round(loss,6),
        "hypothetical_target_net_return_percent":round(gain,6),
        "net_reward_risk_ratio":round(gain/loss,6) if loss>0 else None,
        "price_change_for_break_even_percent":floor["price_change_for_break_even_percent"],
        "price_change_for_net_profit_10_percent":floor["price_change_for_net_profit_10_percent"],
        "stop_net_loss_at_most_1":loss<=1,"target_net_return_above_10":gain>10,
        "immediate_net_loss_limit_1_feasible":floor["immediate_net_loss_limit_1_feasible"],
        "execution_verified":False,"guaranteed_loss_cap":False}
def review(row,asof,bar,now):
    base={"status":"INSUFFICIENT_EVIDENCE","source_status":None,"ranking_eligible":False,
        "decision":"NO_TRADE","execution_verified":False,"cost_scenarios":None}
    if row is None:return {**base,"reason":"LEVEL_RECORD_MISSING"}
    isin,observed,horizon,status,raw=row
    base.update(source_status=status,source_observed_at=observed)
    t=m.stamp(observed)
    if t is None or t>now or (now-t).total_seconds()>MAX_AGE:
        return {**base,"reason":"STALE_OR_INVALID_OBSERVATION"}
    try:p=json.loads(raw)
    except (TypeError,ValueError,RecursionError):return {**base,"reason":"INVALID_PAYLOAD"}
    if not isinstance(p,dict) or p.get("status")!=status or p.get("research_only") is not True:
        return {**base,"reason":"STATUS_OR_PROVENANCE_MISMATCH"}
    if status not in STATUS_WITH_LEVELS:return {**base,"reason":"SOURCE_HAS_NO_COMPLETE_SETUP"}
    if p.get("candle_date")!=asof or t.astimezone(e.TEHRAN).date().isoformat()<asof or not bar or bar[5]<=0:
        return {**base,"reason":"CANDLE_DATE_OR_VOLUME_REVIEW"}
    if p.get("fees_included") is not False or p.get("slippage_included") is not False or p.get("execution_verified") is not False or p.get("backtested") is not False or p.get("included_in_scoring") is not False:
        return {**base,"reason":"SOURCE_FLAGS_REVIEW"}
    low,high,stop,target,quote=(p.get(k) for k in ("entry_low_irr","entry_high_irr","stop_loss_irr","target_1_irr","market_price_irr"))
    if not all(positive(x) for x in (low,high,stop,target,quote)) or not stop<low<=high<target:
        return {**base,"reason":"INVALID_LEVEL_GEOMETRY"}
    if abs(quote/bar[4]-1)>.03:
        return {**base,"reason":"ADJUSTED_PRICE_SCALE_REVIEW"}
    risk=high-stop;reward=target-high
    if not all(close_to(p.get(k),v) for k,v in (("risk_percent",100*risk/high),("reward_percent",100*reward/high),("risk_reward",reward/risk))):
        return {**base,"reason":"SOURCE_ARITHMETIC_MISMATCH"}
    costs={name:geometry(high,stop,target,cost) for name,cost in e.COSTS.items()}
    for name,g in costs.items():
        if not g["immediate_net_loss_limit_1_feasible"]:
            require(not g["stop_net_loss_at_most_1"],"COST_FLOOR_INVARIANT")
    return {**base,"status":"GEOMETRY_REPLAY_ONLY","reason":"NO_VERIFIED_RAW_PRICES_OR_FILL_CONSTRAINTS",
        "source_candle_date":asof,"source_payload_sha256":hashlib.sha256(raw.encode()).hexdigest(),
        "basis":"EXISTING_LEVELS_UPPER_ENTRY_BOUNDARY_ADJUSTED_PROXY",
        "raw_price_risk_percent":round(100*risk/high,6),"raw_price_reward_percent":round(100*reward/high,6),
        "raw_reward_risk_ratio":round(reward/risk,6),"cost_scenarios":costs,
        "actual_fee_schedule_verified":False,"entry_exit_recommendation":None}
def load(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        u=m.bounded(db,"SELECT isin,symbol FROM market_universe WHERE asset_group='EQUITY' AND substr(isin,-1)='1' ORDER BY isin",10000)
        require(u and len({x[0] for x in u})==len(u) and all(e.ISIN.fullmatch(x[0]) for x in u),"UNIVERSE")
        c=m.bounded(db,"""SELECT c.isin,c.adjusted,c.candle_time,c.open,c.high,c.low,c.close,c.volume
            FROM daily_candles c JOIN market_universe u ON u.isin=c.isin
            WHERE u.asset_group='EQUITY' AND substr(u.isin,-1)='1' AND c.adjusted=1
            ORDER BY c.isin,c.candle_time""",m.MAX_ROWS)
        size=db.execute("""SELECT COALESCE(SUM(CASE WHEN length(CAST(t.payload_json AS BLOB))<=65536
            THEN length(CAST(t.payload_json AS BLOB)) ELSE 0 END),0)
            FROM trade_level_history t JOIN market_universe u ON u.isin=t.isin
            WHERE u.asset_group='EQUITY' AND substr(u.isin,-1)='1'""").fetchone()[0]
        require(size<=MAX_BYTES,"LEVEL_PAYLOAD_BUDGET")
        levels=m.bounded(db,"""SELECT t.isin,t.observed_at,t.horizon,t.status,
            CASE WHEN length(CAST(t.payload_json AS BLOB))<=65536 THEN t.payload_json ELSE NULL END
            FROM trade_level_history t JOIN market_universe u ON u.isin=t.isin
            WHERE u.asset_group='EQUITY' AND substr(u.isin,-1)='1'
            ORDER BY t.isin,t.observed_at,t.horizon""",MAX_LEVEL_ROWS)
        db.rollback()
    return u,c,levels
def run(path,now):
    universe,candles,levels=load(path)
    maps,errors,cutoff=m.bar_maps(universe,candles,now.astimezone(e.TEHRAN).date())
    calendar=sorted({day for (isin,adj),bars in maps.items() if adj==1 for day,b in bars.items() if b[5]>0})
    require(1<len(calendar)<=190,"NO_COMPLETED_MARKET_CALENDAR")
    asof=calendar[-1]
    require(levels,"NO_LEVEL_SOURCE_ROWS")
    latest,conflicts,bad=m.newest([r for r in levels if r[2] in HORIZONS],now,lambda r:r[2])
    symbols={};counts=Counter();reasons=Counter();source_status=Counter()
    summary={h:{name:Counter() for name in e.COSTS} for h in HORIZONS}
    for isin,symbol in universe:
        horizons={}
        for h in HORIZONS:
            key=(isin,h)
            if key in conflicts:
                result={"status":"INSUFFICIENT_EVIDENCE","reason":"LATEST_TIMESTAMP_CONFLICT","source_status":None,
                    "ranking_eligible":False,"decision":"NO_TRADE","execution_verified":False,"cost_scenarios":None}
            else:result=review(latest.get(key),asof,maps[isin,1].get(asof),now)
            counts[result["status"]]+=1;reasons[result["reason"]]+=1
            source_status[result["source_status"] or "UNAVAILABLE"]+=1
            if result["cost_scenarios"]:
                for name,g in result["cost_scenarios"].items():
                    s=summary[h][name];s["geometry_replayed"]+=1
                    s["net_target_above_10"]+=g["target_net_return_above_10"]
                    s["net_stop_loss_at_most_1"]+=g["stop_net_loss_at_most_1"]
                    s["both_criteria"]+=g["target_net_return_above_10"] and g["stop_net_loss_at_most_1"]
            horizons[h]=result
        symbols[isin]={"symbol":symbol,"horizons":horizons,"decision":"NO_TRADE","ranking_eligible":False}
    require(sum(counts.values())==len(universe)*len(HORIZONS),"COVERAGE_COUNT")
    return {"schema_version":"capital.entry-geometry.1","generated_at":now.isoformat(),
        "status":"RESEARCH_ONLY","decision":"NO_TRADE","ranking_eligible":False,"trade_actions_available":False,
        "scope":{"universe":len(universe),"asof":asof,"observed_calendar_dates":len(calendar),"from":cutoff.isoformat()},
        "source_level_rows":len(levels),"source_horizon_counts":dict(Counter(r[2] for r in levels)),
        "latest_conflicts":len(conflicts),"timestamp_rejections":bad,"invalid_candle_series":len(errors),
        "source_status_counts":dict(source_status),"audit_status_counts":dict(counts),"reason_counts":dict(reasons),
        "geometry_summary":summary,"cost_scenarios":e.COSTS,"actual_fee_schedule_verified":False,
        "raw_execution_basis_verified":False,"execution_verified":False,"forecast_status":"UNKNOWN",
        "public_requests":0,"symbols":symbols,
        "limitations":["Existing levels are retrospective adjusted-price research, not executable quotes.",
            "48-hour freshness is an exploratory evidence limit, not a validated trading threshold.",
            "Stop loss and target returns assume fills at the level; gaps, queues, and price limits are not resolved.",
            "No new prices, trade recommendations, risk-limit relaxation or change to statistical ranking."]}
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--db",type=Path,default=Path("/home/mofid-agent/database/market.db"))
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    require(args.output.name=="entry-geometry.json" and not args.output.exists() and not args.output.is_symlink(),"NEW_OUTPUT")
    report=run(args.db,dt.datetime.now(dt.timezone.utc))
    raw=json.dumps(report,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    require(len(raw)<=32*1024*1024,"OUTPUT_BUDGET")
    fd=os.open(args.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    print("ENTRY_GEOMETRY:",json.dumps({k:v for k,v in report.items() if k not in ("symbols","limitations")},ensure_ascii=False),flush=True)
    print("ENTRY_GEOMETRY_AUDIT: PASS" if report["audit_status_counts"].get("GEOMETRY_REPLAY_ONLY",0)>0 else "ENTRY_GEOMETRY_AUDIT: NO_USABLE_LEVELS",flush=True)
    print("FORECAST: UNKNOWN; DECISION: NO_TRADE",flush=True)
if __name__=="__main__":main()
