#!/usr/bin/env python3
"""Fixed-rule chronological portfolio replay, not an independent holdout or trading system."""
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
import market_context as m
import downside_research as d

HORIZONS=(5,10,15,20,22)
MAX_CALENDAR=3000
MIN_RETURNS=40
MIN_POSITIVE=.55
TOP_K=5
MIN_TRAIN_BLOCKS=30
MIN_TEST_BLOCKS=10
def require(ok,reason):
    if not ok:raise ValueError(reason)
def rounded(x):return None if x is None else round(x,6)
def load(path,today):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        u=m.bounded(db,"SELECT isin,symbol FROM market_universe WHERE asset_group='EQUITY' AND substr(isin,-1)='1' ORDER BY isin",10000)
        require(u and len({x[0] for x in u})==len(u) and all(e.ISIN.fullmatch(x[0]) for x in u),"UNIVERSE")
        records=m.bounded(db,"""SELECT c.isin,c.candle_time,c.open,c.high,c.low,c.close,c.volume
            FROM daily_candles c JOIN market_universe u ON c.isin=u.isin
            WHERE u.asset_group='EQUITY' AND substr(u.isin,-1)='1' AND c.adjusted=1
            ORDER BY c.isin,c.candle_time""",e.MAX_ROWS)
        db.rollback()
    require(records,"NO_SOURCE_CANDLES")
    raw=defaultdict(list)
    for isin,*row in records:raw[isin].append(row)
    maps={};bad={};digest=hashlib.sha256()
    for isin,symbol in u:
        try:
            rows=e.validated_rows(raw[isin],today)
            maps[isin]={r[0]:r for r in rows}
            digest.update(json.dumps([isin,symbol,rows],ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()+b"\n")
        except (ValueError,TypeError,OverflowError,OSError,AttributeError):bad[isin]="INVALID_SERIES";maps[isin]={}
    calendar=sorted({day for bars in maps.values() for day,b in bars.items() if b[5]>0})
    require(61<=len(calendar)<=MAX_CALENDAR,"INSUFFICIENT_OR_OVERSIZED_CALENDAR")
    return u,maps,calendar,bad,len(records),digest.hexdigest()
def signal_candidates(maps,calendar,i):
    # Strictly historical, shared-date three-calendar-month window. No future
    # path availability, current liquidity, current financials or rankings.
    signal=calendar[i]
    cutoff=e.three_months_before(dt.date.fromisoformat(signal)).isoformat()
    start=next((j for j in range(i+1) if calendar[j]>=cutoff),i+1)
    if start==0 or i-start+1<MIN_RETURNS:
        return [],{"INSUFFICIENT_COMMON_LOOKBACK":len(maps)},False
    path=calendar[start-1:i+1]
    result=[];reasons=Counter()
    for isin,bars in maps.items():
        if any(day not in bars or bars[day][5]<=0 for day in path):
            reasons["MISSING_LOOKBACK_OR_ZERO_VOLUME"]+=1;continue
        closes=[bars[day][4] for day in path]
        n=len(closes)-1
        positives=sum(b>a for a,b in zip(closes,closes[1:]))
        if positives*100<55*n:reasons["BELOW_55_PERCENT"]+=1;continue
        result.append((isin,positives/n))
    result.sort(key=lambda x:(-x[1],x[0]))
    require(len(result)+sum(reasons.values())==len(maps),"SIGNAL_COVERAGE")
    return result,dict(reasons),True
def basket(members,maps,signal,path,cost):
    if not members:
        return {"status":"NO_SELECTION_CASH_PROXY","selected":0,"resolved":0,"unresolved":0,
            "terminal_return_percent":0.0,"observed_member_mean_percent":None,"worst_path_return_percent":0.0}
    values=[];reasons=Counter();daily=[]
    for isin in members:
        bars=maps[isin]
        observed,reason=d.observe(bars,signal,path,cost)
        if observed is None:reasons[reason]+=1;continue
        values.append(observed["terminal"])
        entry=bars[path[0]][1]
        # Synchronous daily close portfolio marks with hypothetical liquidation
        # costs; no assumption that individual intraday lows occur together.
        daily.append([e.net_return(entry,bars[day][4],cost) for day in path])
    full=len(values)==len(members)
    terminal=st.fmean(values) if full else None
    marks=[st.fmean(v) for v in zip(*daily)] if full else []
    return {"status":"COMPLETE_ADJUSTED_PROXY" if full else "UNRESOLVED_OUTCOME",
        "selected":len(members),"resolved":len(values),"unresolved":len(members)-len(values),
        "reasons":dict(reasons),"terminal_return_percent":terminal,
        "observed_member_mean_percent":rounded(st.fmean(values)) if values else None,
        "worst_path_return_percent":min(marks) if marks else None}
def summarize(rows,field):
    v=[x[field]["terminal_return_percent"] for x in rows]
    valid=[x for x in v if x is not None]
    full=bool(v) and len(valid)==len(v)
    wealth=1.;peak=1.;dd=0.
    if full:
        for x in valid:
            wealth*=1+x/100;peak=max(peak,wealth);dd=max(dd,1-wealth/peak)
    return {"blocks":len(v),"resolved_blocks":len(valid),"unresolved_blocks":len(v)-len(valid),
        "cash_proxy_blocks":sum(x[field]["status"]=="NO_SELECTION_CASH_PROXY" for x in rows),
        "mean_resolved_block_percent":rounded(st.fmean(valid)) if valid else None,
        "compound_return_percent":rounded(100*(wealth-1)) if full else None,
        "max_block_end_drawdown_percent":rounded(100*dd) if full else None,
        "loss_gt_1_count":sum(x<-1 for x in valid),"above_10_count":sum(x>10 for x in valid),
        "loss_gt_1_fraction_bounds":[rounded(sum(x<-1 for x in valid)/len(v)),rounded((sum(x<-1 for x in valid)+len(v)-len(valid))/len(v))] if v else None}
def evaluate(maps,calendar,h):
    blocks=[]
    # One unused common session between blocks. No random split, no pooling.
    for i in range(60,len(calendar)-h,h+2):
        signal=calendar[i];path=calendar[i+1:i+h+1]
        candidates,reasons,ready=signal_candidates(maps,calendar,i)
        if not ready:continue
        all_ids=[x[0] for x in candidates];top=all_ids[:TOP_K]
        scenarios={}
        for name,cost in e.COSTS.items():
            scenarios[name]={"fixed_rule":basket(top,maps,signal,path,cost),
                "eligible_equal_weight":basket(all_ids,maps,signal,path,cost)}
        blocks.append({"signal_date":signal,"entry_date":path[0],"exit_date":path[-1],
            "eligible_count":len(all_ids),"selection":[{"isin":isin,"positive_fraction":rounded(score)} for isin,score in candidates[:TOP_K]],
            "exclusion_counts":reasons,"scenarios":scenarios})
    require(all(x["exit_date"]<y["signal_date"] for x,y in zip(blocks,blocks[1:])),"OVERLAPPING_BLOCKS")
    n=len(blocks);a=int(n*.6);b=int(n*.8)
    splits={}
    for label,subset in (("initial_history",blocks[:a]),("walk_forward_development",blocks[a:b]),("frozen_final_segment",blocks[b:])):
        costs={}
        for name in e.COSTS:
            rows=[x["scenarios"][name] for x in subset]
            fixed=summarize(rows,"fixed_rule");bench=summarize(rows,"eligible_equal_weight")
            paired=[(r["fixed_rule"]["terminal_return_percent"],r["eligible_equal_weight"]["terminal_return_percent"]) for r in rows]
            full=bool(paired) and all(x is not None and y is not None for x,y in paired)
            costs[name]={"fixed_rule":fixed,"eligible_equal_weight":bench,
                "cash_compound_return_percent":0.0 if rows else None,
                "mean_paired_excess_return_percent":rounded(st.fmean(x-y for x,y in paired)) if full else None,
                "all_paired_outcomes_resolved":full}
        splits[label]={"blocks":len(subset),"costs":costs}
    return {"blocks":n,"initial_history_blocks":a,"development_blocks":b-a,"final_blocks":n-b,
        "sample_floor_met":a>=MIN_TRAIN_BLOCKS and b-a>=MIN_TEST_BLOCKS and n-b>=MIN_TEST_BLOCKS,
        "independent_holdout_verified":False,"forecast_calibrated":False,"splits":splits,"observations":blocks}
def run(path,now):
    u,maps,calendar,bad,rows,digest=load(path,now.astimezone(e.TEHRAN).date())
    results={str(h):evaluate(maps,calendar,h) for h in HORIZONS}
    require(any(x["blocks"] for x in results.values()),"NO_EVALUABLE_BLOCKS")
    return {"schema_version":"capital.portfolio-replay.1","generated_at":now.isoformat(),
        "status":"RESEARCH_ONLY","decision":"NO_TRADE","ranking_eligible":False,"trade_actions_available":False,
        "model_fitted":False,"method":"FIXED_RULE_CHRONOLOGICAL_REPLAY_NOT_PROSPECTIVE_WALK_FORWARD_FIT",
        "rule":{"calendar_months":3,"minimum_daily_returns":MIN_RETURNS,"positive_fraction_minimum":MIN_POSITIVE,
            "max_positions":TOP_K,"weighting":"EQUAL","tie_break":"ISIN_ASC","cash_when_no_selection":True},
        "scope":{"universe":len(u),"source_rows":rows,"calendar_dates":len(calendar),"first_date":calendar[0],"last_date":calendar[-1],
            "invalid_series":len(bad),"source_fingerprint":digest},
        "independent_holdout_verified":False,"official_calendar_verified":False,"point_in_time_universe_verified":False,
        "execution_verified":False,"actual_fee_schedule_verified":False,"forecast_status":"UNKNOWN",
        "cost_scenarios":e.COSTS,"horizons":results,"public_requests":0,
        "limitations":["Fixed rule is not fitted; final segment is previously observable, not independent holdout.",
            "Current surviving universe and adjusted-price history may contain survivorship and revision bias.",
            "Equal-weight baskets assume fractional allocations, fills at next open and last close, no cash interest.",
            "Missing selected outcomes block compound results; partial means are explicitly descriptive.",
            "Drawdown is measured at block ends, not continuous portfolio maximum drawdown. No stop execution modeled.",
            "The 55% filter and five positions are exploratory design choices, not validated trade rules."]}
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--db",type=Path,default=Path("/home/mofid-agent/database/market.db"))
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    require(a.output.name=="portfolio-replay.json" and not a.output.exists() and not a.output.is_symlink(),"NEW_OUTPUT")
    report=run(a.db,dt.datetime.now(dt.timezone.utc))
    raw=json.dumps(report,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    require(len(raw)<=32*1024*1024,"OUTPUT_BUDGET")
    fd=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    print("PORTFOLIO_REPLAY:",json.dumps({k:v for k,v in report.items() if k not in ("horizons","limitations")},ensure_ascii=False),flush=True)
    for h,v in report["horizons"].items():
        print("REPLAY_HORIZON:",h,json.dumps({k:x for k,x in v.items() if k!="observations"},ensure_ascii=False),flush=True)
    print("PORTFOLIO_REPLAY_AUDIT: PASS; INDEPENDENT_VALIDATION: NOT_ESTABLISHED; NO_TRADE",flush=True)
if __name__=="__main__":main()
