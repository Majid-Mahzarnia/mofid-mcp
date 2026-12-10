#!/usr/bin/env python3
"""Independent common-calendar downside and target sensitivity research; never trades."""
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

VERSION="0.1.1-downside-research"
HORIZONS=(5,10,15,20,22)
MIN_SAMPLE=30
MIN_TAIL=10
MAX_UNIVERSE=10000
MAX_REPORT_BYTES=96*1024*1024
EVENTS=("terminal_positive","terminal_no_loss","terminal_above_10","terminal_loss_gt_1","path_loss_gt_1","intrabar_above_10","gap_loss_gt_1","target_without_observed_path_loss_gt_1")
def require(ok,reason):
    if not ok:raise ValueError(reason)
def rnd(x):return None if x is None else round(x,6)
def schedules(calendar,horizon,phase):
    return [(calendar[i],calendar[i+1:i+horizon+1]) for i in range(phase,len(calendar)-horizon,horizon+2)]
def phases(h):return (0,(h+2)//2,h+1)
def observe(lookup,signal,path,cost):
    prior=lookup.get(signal)
    if prior is None or prior[5]<=0:return None,"SIGNAL_MISSING_OR_ZERO_VOLUME"
    if any(day not in lookup or lookup[day][5]<=0 for day in path):
        return None,"PATH_MISSING_OR_ZERO_VOLUME"
    bars=[lookup[day] for day in path]
    entry=bars[0][1]
    terminal=e.net_return(entry,bars[-1][4],cost)
    mae=min(e.net_return(entry,x[3],cost) for x in bars)
    mfe=max(e.net_return(entry,x[2],cost) for x in bars)
    gaps=[100*(x[1]/p[4]-1) for p,x in zip([prior]+bars[:-1],bars)]
    gap=min(gaps)
    require(all(e.finite(x) for x in (terminal,mae,mfe,gap)),"NONFINITE_PROXY")
    return {"terminal":terminal,"mae":mae,"mfe":mfe,"gap":gap,
        "terminal_positive":terminal>0,"terminal_no_loss":terminal>=0,
        "terminal_above_10":terminal>10,"terminal_loss_gt_1":terminal<-1,
        "path_loss_gt_1":mae<-1,"intrabar_above_10":mfe>10,
        "gap_loss_gt_1":gap<-1,
        # Entire path, not assumed intrabar ordering or executable profit.
        "target_without_observed_path_loss_gt_1":mfe>10 and mae>=-1},None
def summary(lookup,blocks,cost):
    resolved=[];reasons=Counter()
    for signal,path in blocks:
        x,reason=observe(lookup,signal,path,cost)
        if x is None:reasons[reason]+=1
        else:resolved.append(x)
    n=len(blocks);m=n-len(resolved)
    events={}
    for k in EVENTS:
        count=sum(x[k] for x in resolved)
        events[k]={"count":count,"bounds_percent":[rnd(100*count/n),rnd(100*(count+m)/n)] if n else None,
            "frequency_percent":rnd(100*count/n) if n>=MIN_SAMPLE and not m else None}
    xs=sorted(x["terminal"] for x in resolved)
    tail=xs[:math.ceil(.05*len(xs))]
    # A 5% tail with fewer than ten observations is explicitly unavailable.
    tail_ready=len(tail)>=MIN_TAIL and not m
    return {"scheduled":n,"resolved":len(xs),"unresolved":m,"unresolved_reasons":dict(reasons),
        "status":"DESCRIPTIVE_ONLY" if n>=MIN_SAMPLE and not m else "INSUFFICIENT_EVIDENCE",
        "first_signal":blocks[0][0] if blocks else None,"last_exit":blocks[-1][1][-1] if blocks else None,
        "events":events,"mean_terminal_percent":rnd(st.fmean(xs)) if xs else None,
        "median_terminal_percent":rnd(st.median(xs)) if xs else None,"worst_terminal_percent":rnd(min(xs)) if xs else None,
        "worst_mae_percent":rnd(min(x["mae"] for x in resolved)) if xs else None,
        "best_mfe_percent":rnd(max(x["mfe"] for x in resolved)) if xs else None,
        "worst_adjusted_open_gap_percent":rnd(min(x["gap"] for x in resolved)) if xs else None,
        "tail_observations":len(tail),"var95_loss_percent":rnd(-tail[-1]) if tail_ready else None,
        "es95_loss_percent":rnd(-st.fmean(tail)) if tail_ready else None,"execution_verified":False}
def phase_envelope(grids,event):
    # The different grids overlap each other. Do not pool them or interpret
    # their range as a statistical confidence interval.
    bounds=[g["events"][event]["bounds_percent"] for g in grids]
    if not bounds or any(b is None for b in bounds):return None
    return [min(b[0] for b in bounds),max(b[1] for b in bounds)]
def analyze_symbol(isin,symbol,rows,calendar,blocks):
    lookup={r[0]:r for r in rows}
    research={}
    for h in HORIZONS:
        costs={}
        for name,cost in e.COSTS.items():
            grids=[summary(lookup,blocks[h][phase],cost)|{"phase":phase} for phase in phases(h)]
            costs[name]={"grids":grids,"phase_envelope_percent":{k:phase_envelope(grids,k) for k in EVENTS},
                "all_grids_meet_descriptive_floor":all(x["status"]=="DESCRIPTIVE_ONLY" for x in grids),
                "forecast_status":"UNKNOWN"}
        research[str(h)]=costs
    features=e.features(rows,len(rows)-1) if rows else None
    # Indicators are the existing implementation on completed observed bars.
    return {"isin":isin,"symbol":symbol,"status":"RESEARCH_ONLY","bars":len(rows),
        "first_bar":rows[0][0] if rows else None,"last_bar":rows[-1][0] if rows else None,
        "technical_features":features,"technical_calendar_verified":False,
        "horizons":research,"forecast_status":"UNKNOWN","decision":"NO_TRADE","ranking_eligible":False}
def load_market(path,today):
    cutoff=e.months_before(today,6)
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        universe=db.execute("SELECT isin,symbol FROM market_universe WHERE asset_group='EQUITY' AND substr(isin,-1)='1' ORDER BY isin LIMIT ?",(MAX_UNIVERSE+1,)).fetchall()
        require(0<len(universe)<=MAX_UNIVERSE and len({x[0] for x in universe})==len(universe),"UNIVERSE_BUDGET")
        require(all(e.ISIN.fullmatch(x[0]) for x in universe),"ISIN")
        records=db.execute("""SELECT c.isin,c.candle_time,c.open,c.high,c.low,c.close,c.volume
            FROM daily_candles c JOIN market_universe u ON u.isin=c.isin
            WHERE u.asset_group='EQUITY' AND substr(u.isin,-1)='1' AND c.adjusted=1
            ORDER BY c.isin,c.candle_time LIMIT ?""",(e.MAX_ROWS+1,)).fetchall()
        storage=dict(db.execute("""SELECT typeof(c.candle_time),COUNT(*) FROM daily_candles c
            JOIN market_universe u ON u.isin=c.isin
            WHERE u.asset_group='EQUITY' AND substr(u.isin,-1)='1' AND c.adjusted=1 GROUP BY typeof(c.candle_time)"""))
        require(sum(storage.values())==len(records),"SOURCE_ROW_COUNT_MISMATCH")
        require(len(records)<=e.MAX_ROWS,"ROW_BUDGET")
        db.rollback()
    return universe,records,cutoff,storage
def run(path,now):
    today=now.astimezone(e.TEHRAN).date()
    universe,records,cutoff,storage=load_market(path,today)
    print("SOURCE_ROWS:",len(records),"TIMESTAMP_STORAGE:",json.dumps(storage),flush=True)
    require(records,"NO_SOURCE_CANDLES")
    raw=defaultdict(list);date_counts=Counter()
    for isin,*row in records:
        try:
            day=e.legacy.parse_date(row[0])
        except (ValueError,TypeError,OverflowError,OSError,AttributeError):
            date_counts["UNPARSEABLE"]+=1
            raw[isin].append(row)
            continue
        if day<cutoff:date_counts["BEFORE_CUTOFF"]+=1;continue
        if day==today:date_counts["TODAY_EXCLUDED"]+=1;continue
        date_counts["FUTURE" if day>today else "IN_WINDOW"]+=1
        raw[isin].append(row)
    print("DATE_SCOPE:",json.dumps(dict(date_counts)),flush=True)
    require(sum(date_counts.values())==len(records),"DATE_SCOPE_COUNT")
    require(date_counts["IN_WINDOW"]>0,"NO_IN_WINDOW_CANDLES")
    valid={};invalid={}
    for isin,symbol in universe:
        try:
            valid[isin]=e.validated_rows(raw[isin],today)
        except (ValueError,TypeError,OverflowError,OSError,AttributeError) as ex:invalid[isin]=str(ex)[:100]
    calendar=sorted({r[0] for rows in valid.values() for r in rows if r[5]>0})
    require(0<len(calendar)<=190,"NO_COMPLETED_POSITIVE_VOLUME_DATA_OR_CALENDAR_SCOPE")
    require(any(schedules(calendar,h,0) for h in HORIZONS),"NO_ANALYZABLE_WINDOWS")
    blocks={h:{p:schedules(calendar,h,p) for p in phases(h)} for h in HORIZONS}
    result={};fingerprint=hashlib.sha256()
    for index,(isin,symbol) in enumerate(universe,1):
        if isin in invalid:
            row={"isin":isin,"symbol":symbol,"status":"INVALID_DATA","reason":invalid[isin],
                "decision":"NO_TRADE","ranking_eligible":False,"forecast_status":"UNKNOWN"}
        else:
            fingerprint.update(json.dumps([isin,symbol,valid[isin]],ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()+b"\n")
            row=analyze_symbol(isin,symbol,valid[isin],calendar,blocks)
        result[isin]=row
        if index%100==0:print("DOWNSIDE_PROGRESS:",index,len(universe),flush=True)
    evidence={}
    for h in HORIZONS:
        entries=[r["horizons"][str(h)]["HIGH_COST"] for r in result.values() if "horizons" in r]
        evidence[str(h)]={"time_blocks_by_phase":{str(p):len(blocks[h][p]) for p in phases(h)},
            "all_grids_meet_descriptive_floor":sum(x["all_grids_meet_descriptive_floor"] for x in entries),
            "symbols_with_any_resolved_grid":sum(any(g["resolved"] for g in x["grids"]) for x in entries),
            "forecast_status":"UNKNOWN"}
    require(evidence["5"]["symbols_with_any_resolved_grid"]>0,"NO_RESOLVED_FIVE_BAR_PATH")
    return {"schema_version":"capital.downside-research.1","model_version":VERSION,"generated_at":now.isoformat(),
        "status":"RESEARCH_ONLY","decision":"NO_TRADE","ranking_eligible":False,"trade_actions_available":False,
        "forecast_status":"UNKNOWN","forecast_calibrated":False,"calendar_verified":False,
        "calendar_basis":"UNION_COMPLETED_POSITIVE_VOLUME_PRIMARY_EQUITY_BARS",
        "current_universe_survivorship_unresolved":True,"execution_verified":False,
        "scope":{"from":cutoff.isoformat(),"through_exclusive":today.isoformat(),"asset_group":"PRIMARY_EQUITY_CANDIDATE",
            "calendar_dates":len(calendar),"first_calendar_date":calendar[0] if calendar else None,"last_calendar_date":calendar[-1] if calendar else None},
        "source_fingerprint":fingerprint.hexdigest(),"universe":len(universe),"invalid_symbols":len(invalid),
        "source_candles":len(records),"timestamp_storage_counts":storage,"date_scope_counts":dict(date_counts),
        "symbols_with_completed_bars":sum(bool(rows) for rows in valid.values()),
        "completed_valid_bars":sum(len(rows) for rows in valid.values()),
        "immediate_flat_price_round_trip_percent":{k:rnd(e.net_return(100,100,v)) for k,v in e.COSTS.items()},
        "path_loss_metric_note":"Entry-bar low cannot exceed its open; assumed immediate round-trip cost alone may breach 1%. This is hypothetical liquidation loss, not realized loss.",
        "technical_features_available":sum(r.get("technical_features") is not None for r in result.values()),
        "horizon_evidence":evidence,"cost_scenarios":e.COSTS,"symbols":result,
        "limitations":["Phase grids overlap and are never pooled; envelopes are sensitivity ranges, not confidence intervals.",
            "All paths use adjusted OHLC and hypothetical next observed open entry, not actual execution.",
            "Gap includes signal-to-entry and subsequent observed adjusted openings; not an actual stop-fill simulation.",
            "Path drawdown relative to entry includes costs; no trailing-stop or intrabar order inferred.",
            "Current-universe history, observed-date calendar, fees, corporate actions and liquidity are not independently validated.",
            "A six-month sample cannot establish monthly profit probability or guarantee preservation of capital."]}
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--db",type=Path,default=Path("/home/mofid-agent/database/market.db"))
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    require(not args.output.exists() and not args.output.is_symlink() and args.output.name=="downside-research.json","NEW_OUTPUT_REQUIRED")
    report=run(args.db,dt.datetime.now(dt.timezone.utc))
    raw=json.dumps(report,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    require(len(raw)<=MAX_REPORT_BYTES,"REPORT_BUDGET")
    fd=os.open(args.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    print("DOWNSIDE_RESEARCH:",json.dumps({k:v for k,v in report.items() if k not in ("symbols","limitations")},ensure_ascii=False),flush=True)
    print("DOWNSIDE_AUDIT: PASS; FORECAST UNKNOWN; NO_TRADE",flush=True)
if __name__=="__main__":main()
