#!/usr/bin/env python3
"""ATLAS Capital Protection & Monthly Profit — research-only, no execution.

Independent read-only market audit and historical proxy engine. No production
approval, calibrated forecast, or executable entry is inferred from adjusted
OHLC data. Existing ATLAS ranking, database and services are never modified.
"""
import argparse
import calendar
import datetime as dt
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import statistics as st
import sys
import tempfile
import time
from collections import Counter
from contextlib import closing
from zoneinfo import ZoneInfo

VERSION = "0.3.0-research"
SCHEMA_VERSION = "capital.1"
TEHRAN = ZoneInfo("Asia/Tehran")
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "portfolio-research"))
import importlib.util
_spec = importlib.util.spec_from_file_location("atlas_legacy_research", ROOT.parent / "portfolio-research" / "engine.py")
legacy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(legacy)  # existing date and indicator conventions; read-only

def local_module(name):
    spec=importlib.util.spec_from_file_location("atlas_capital_"+name,ROOT/(name+".py"))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

validation=local_module("validation")
policy=local_module("policy")
cross=local_module("cross_sectional")
opportunities=local_module("opportunities")

WINDOWS = (240, 90, 60, 30, 20, 10, 5)
HORIZONS = (5, 10, 15, 20, 22)
COSTS = {"BASE_COST": (0.005, 0.010, 0.002),
         "HIGH_COST": (0.008, 0.015, 0.005)}
# Exact conservative scenarios from existing market_backtest_v2.py.
# Not a verified current fee schedule. No asset-specific execution validation.
MIN_SAMPLE = 30  # research reporting floor, not a calibrated trade threshold
MIN_CALENDAR_RETURNS = 40  # explicit exploratory sample floor
MAX_ROWS = 1500000
MAX_REPORT_BYTES = 96 * 1024 * 1024
ISIN = re.compile(r"[A-Z0-9]{12}\Z")
FEATURES = ("rsi14", "macd_pct", "macd_histogram_pct", "atr_percent",
            "distance_sma20_pct", "distance_sma50_pct", "momentum20_percent",
            "volume_ratio", "distance_low20_pct", "distance_high20_pct")
EVENTS = {"positive_net": lambda x: x > 0, "no_net_loss": lambda x: x >= 0,
          **{"above_" + str(k): (lambda x, k=k: x > k) for k in (1, 3, 5, 10, 15, 20)},
          **{"loss_greater_" + str(k): (lambda x, k=k: x < -k) for k in (1, 3, 5)}}

def utc_now():
    return dt.datetime.now(dt.timezone.utc)

def finite(x):
    return type(x) in (float, int) and math.isfinite(x)

def rounded(x):
    return round(x, 6) if x is not None and math.isfinite(x) else None

def mean(xs):
    return st.fmean(xs) if xs else None

def months_before(day,months):
    y, m = divmod(day.year * 12 + day.month - 1 - months, 12)
    return dt.date(y, m + 1, min(day.day, calendar.monthrange(y, m + 1)[1]))

def three_months_before(day):
    return months_before(day,3)

def validated_rows(rows, today):
    result, seen = [], set()
    for stamp, o, h, l, c, v in rows:
        day = legacy.parse_date(stamp)
        if day > today or day in seen:
            raise ValueError("FUTURE_OR_DUPLICATE_DATE")
        seen.add(day)
        if not all(finite(x) for x in (o,h,l,c,v)) or not 0 < l <= min(o,c) <= max(o,c) <= h or v < 0:
            raise ValueError("INVALID_OHLCV")
        # Never treat today's potentially incomplete bar as completed.
        if day < today:
            result.append((day.isoformat(),o,h,l,c,v))
    result.sort(key=lambda r:r[0])
    return result

def streak(xs, sign):
    best = cur = 0
    for x in xs:
        cur = cur + 1 if x * sign > 0 else 0
        best = max(best, cur)
    return best

def drawdown_recovery(prices):
    peak, peak_i, worst = prices[0], 0, 0.0
    longest, unrecovered = 0, None
    for i, p in enumerate(prices):
        if p >= peak:
            if unrecovered is not None:
                longest = max(longest, i-unrecovered)
                unrecovered = None
            peak, peak_i = p, i
        else:
            if unrecovered is None:
                unrecovered = peak_i
            worst = min(worst, (p/peak-1)*100)
    return {"maximum_drawdown_percent":rounded(worst),
            "longest_completed_recovery_sessions":longest,
            "unrecovered_sessions":len(prices)-1-unrecovered if unrecovered is not None else 0,
            "underwater_at_end":unrecovered is not None}

def summarize_daily(prices, minimum=1):
    xs = [(b/a-1)*100 for a,b in zip(prices,prices[1:])]
    n=len(xs)
    if n<minimum:
        return {"status":"INSUFFICIENT_HISTORY","observations":n,"required_returns":minimum,
                "positive_days":sum(x>0 for x in xs),"negative_days":sum(x<0 for x in xs),
                "flat_days":sum(x==0 for x in xs),"positive_percent":rounded(100*sum(x>0 for x in xs)/n) if n else None}
    pos=[x for x in xs if x>0]; neg=[x for x in xs if x<0]
    return {"status":"VALID","observations":n,
            "positive_days":len(pos),"negative_days":len(neg),"flat_days":n-len(pos)-len(neg),
            "positive_percent":rounded(100*len(pos)/n),
            "cumulative_return_percent":rounded((prices[-1]/prices[0]-1)*100),
            "average_daily_return_percent":rounded(mean(xs)),
            "average_positive_return_percent":rounded(mean(pos)),
            "average_negative_return_percent":rounded(mean(neg)),
            "median_daily_return_percent":rounded(st.median(xs)),
            "daily_profit_factor":rounded(sum(pos)/-sum(neg)) if neg else None,
            "daily_volatility_percent":rounded(st.pstdev(xs)),
            "downside_deviation_zero_target_percent":rounded(math.sqrt(mean([min(0,x)**2 for x in xs]))),
            "longest_positive_streak":streak(xs,1),"longest_negative_streak":streak(xs,-1),
            **drawdown_recovery(prices)}

def daily_windows(rows, asof):
    active=[r for r in rows if r[5]>0]
    p=[r[4] for r in active]
    out={"all":summarize_daily(p)}
    for w in WINDOWS:
        out[str(w)]=summarize_daily(p[-w-1:],w)
    cutoff=three_months_before(asof).isoformat()
    # Include the last available prior close as the first return's denominator.
    # No substitute 90-session window for three Gregorian calendar months.
    indices=[i for i,r in enumerate(active) if cutoff<=r[0]<=asof.isoformat()]
    start=max(0,indices[0]-1) if indices else len(active)
    end=indices[-1]+1 if indices else len(active)
    out["calendar_3_months"]={**summarize_daily(p[start:end],MIN_CALENDAR_RETURNS),
          "calendar":"GREGORIAN_TEHRAN","from_date":cutoff,"through_date":asof.isoformat(),
          "history_covers_start":bool(active and active[0][0]<cutoff)}
    return out

def effective_entry(price,cost):
    buy,sell,slip=cost
    return price*(1+slip)*(1+buy)

def effective_exit(price,cost):
    buy,sell,slip=cost
    return price*(1-slip)*(1-sell)

def net_return(entry,exit_price,cost):
    return (effective_exit(exit_price,cost)/effective_entry(entry,cost)-1)*100

def target_math(entry,cost,percent):
    return effective_entry(entry,cost)*(1+percent/100)/effective_exit(1.0,cost)

def features(rows, end):
    # All features at the signal close, strictly before entry. Use only a
    # trailing 120-bar prefix; never current financial caches for past dates.
    prefix=rows[max(0,end-119):end+1]
    if len(prefix)<60 or prefix[-1][5]<=0:
        return None
    d=legacy.calculate(prefix)
    c=prefix[-1][4]
    lo=min(x[3] for x in prefix[-20:]); hi=max(x[2] for x in prefix[-20:])
    vals={"rsi14":d.get("rsi14"),"macd_pct":100*d["macd"]/c if d.get("macd") is not None else None,
          "macd_histogram_pct":100*d["macd_histogram"]/c if d.get("macd_histogram") is not None else None,
          "atr_percent":d.get("atr_percent"),"distance_sma20_pct":100*(c/d["sma20"]-1),
          "distance_sma50_pct":100*(c/d["sma50"]-1),"momentum20_percent":d.get("momentum20_percent"),
          "volume_ratio":d.get("volume_ratio"),"distance_low20_pct":100*(c/lo-1),
          "distance_high20_pct":100*(c/hi-1)}
    return vals if all(finite(vals[k]) for k in FEATURES) else None

def historical_proxy(rows,horizon,cost,feature_cache=None):
    # Deterministic disjoint outcome blocks, an unused session between blocks.
    # Signal close i, next observed bar open i+1, exit close i+horizon.
    # Observed bars are not a verified exchange-session calendar. Missing
    # sessions, halts, queues and executable prices remain unverified.
    samples=[]
    if feature_cache is None:feature_cache={}
    for i in range(59,len(rows)-horizon,horizon+2):
        if i not in feature_cache:feature_cache[i]=features(rows,i)
        entry=rows[i+1]; path=rows[i+1:i+horizon+1]; exit=path[-1]
        item={"signal_date":rows[i][0],"entry_date":entry[0],"exit_date":exit[0],
              "features":feature_cache[i],"status":"UNRESOLVED"}
        if any(r[5]<=0 for r in path):
            item["reason"]="ZERO_VOLUME_IN_HOLDING_WINDOW"
        else:
            v=net_return(entry[1],exit[4],cost)
            target=target_math(entry[1],cost,10)
            hits=[j+1 for j,r in enumerate(path) if r[2]>target]
            item.update(status="ADJUSTED_PRICE_PROXY",net_return_percent=v,
                        mae_percent=min(net_return(entry[1],r[3],cost) for r in path),
                        mfe_percent=max(net_return(entry[1],r[2],cost) for r in path),
                        target10_touch=bool(hits),first_touch_session=hits[0] if hits else None)
        samples.append(item)
    return samples

def wilson(k,n):
    if not n:return None
    z=1.959963984540054; p=k/n; den=1+z*z/n
    mid=(p+z*z/(2*n))/den
    rad=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return [rounded(max(0,mid-rad)*100),rounded(min(1,mid+rad)*100)]

def summarize_proxy(samples,loss_limit_percent=1.0):
    n=len(samples); resolved=[s for s in samples if s["status"]=="ADJUSTED_PRICE_PROXY"]
    xs=[s["net_return_percent"] for s in resolved]; missing=n-len(xs)
    # No model probability is promoted from these frequencies. Unknown
    # outcomes stay in the denominator of partial-identification bounds.
    event_counts={}
    events={**EVENTS,"loss_above_policy_limit":lambda x:x < -loss_limit_percent}
    for key,fn in events.items():
        k=sum(fn(x) for x in xs)
        event_counts[key]={"observed_count":k,
            "observed_frequency_percent":rounded(100*k/n) if n>=MIN_SAMPLE and not missing else None,
            "missing_outcome_bounds_percent":[rounded(100*k/n),rounded(100*(k+missing)/n)] if n else None,
            "nominal_wilson_95_percent":wilson(k,n) if n>=MIN_SAMPLE and not missing else None}
    target_hits=[s["first_touch_session"] for s in resolved if s["target10_touch"]]
    tail=sorted(xs)[:max(1,math.ceil(.05*len(xs)))] if xs else []
    pos=[x for x in xs if x>0];neg=[x for x in xs if x<0]
    return {"status":"EXPLORATORY_PROXY" if n>=MIN_SAMPLE and not missing else "INSUFFICIENT_EVIDENCE",
            "policy_loss_limit_percent":loss_limit_percent,
            "profitable_proxy_count":len(pos),"losing_proxy_count":len(neg),
            "break_even_proxy_count":len(xs)-len(pos)-len(neg),
            "average_win_proxy_percent":rounded(mean(pos)),"average_loss_proxy_percent":rounded(mean(neg)),
            "proxy_profit_factor":rounded(sum(pos)/-sum(neg)) if neg else None,
            "maximum_consecutive_proxy_losses":streak(xs,-1) if not missing else None,
            "sample_size":n,"resolved":len(xs),"unresolved":missing,"events":event_counts,
            "target10_intrabar_touch_count":len(target_hits),
            "target10_exit_above_count":sum(x>10 for x in xs),
            "mean_first_touch_sessions_conditional":rounded(mean(target_hits)),
            "mean_observed_net_proxy_percent":rounded(mean(xs)),
            "median_observed_net_proxy_percent":rounded(st.median(xs)) if xs else None,
            "worst_observed_net_proxy_percent":rounded(min(xs)) if xs else None,
            "worst_mae_percent":rounded(min(s["mae_percent"] for s in resolved)) if resolved else None,
            "best_mfe_percent":rounded(max(s["mfe_percent"] for s in resolved)) if resolved else None,
            "empirical_var95_loss_percent":rounded(-tail[-1]) if len(xs)>=MIN_SAMPLE and not missing else None,
            "empirical_es95_loss_percent":rounded(-mean(tail)) if len(xs)>=MIN_SAMPLE and not missing else None,
            "interval_note":"Nominal iid Wilson only; serial dependence and selection bias not corrected; not a calibrated forecast.",
            "execution_verified":False}

def similar_scenarios(samples,current):
    candidates=[s for s in samples if s.get("features") is not None]
    if current is None or len(candidates)<MIN_SAMPLE:
        return {"status":"INSUFFICIENT_EVIDENCE","available_feature_samples":len(candidates),
                "summary":None,"future_probabilities":"UNKNOWN"}
    scales={}
    for k in FEATURES:
        v=[s["features"][k] for s in candidates]
        m=st.median(v); mad=st.median(abs(x-m) for x in v)
        if mad>0:scales[k]=1.4826*mad
    if len(scales)<5:
        return {"status":"INSUFFICIENT_EVIDENCE","reason":"INSUFFICIENT_FEATURE_VARIATION","future_probabilities":"UNKNOWN"}
    def distance(s):
        return math.sqrt(mean([((s["features"][k]-current[k])/v)**2 for k,v in scales.items()]))
    chosen=sorted(candidates,key=lambda s:(distance(s),s["signal_date"]))[:MIN_SAMPLE]
    return {"status":"EXPLORATORY_NEAREST_NEIGHBORS","available_feature_samples":len(candidates),
            "distance_median":rounded(st.median([distance(s) for s in chosen])),
            "features_used":list(scales),"summary":summarize_proxy(chosen),
            "match_quality_validated":False,"future_probabilities":"UNKNOWN"}

def snapshot_info(path,now):
    try:
        if path.stat().st_size>12000000:raise ValueError("SIZE")
        d=json.loads(path.read_text())
        age=now.timestamp()-d["generated_epoch"]
        if d["version"]!="1.31.0" or not 0<=age<=360 or d["status"]!="OK":
            return {},{"status":"UNAVAILABLE_OR_STALE"}
        sec=d.get("sections",{}); q=sec.get("quality",{}); h=sec.get("health",{})
        return d,{"status":"OK","generated_at":d.get("generated_at"),"age_seconds":rounded(age),
            "money_flow":{k:q.get("money_flow",{}).get(k) for k in ("status","observation_records","eligible_for_scoring")},
            "funds":{k:q.get("funds",{}).get(k) for k in ("validated_nav","historically_valid_nav")},
            "full_fundamental_analysis":sec.get("market",{}).get("fundamental_research",{}).get("full_fundamental_analysis"),
            "independent_holdout_verified":q.get("temporal_validation",{}).get("independent_holdout_verified"),
            "system_health":h.get("status"),"session_verified_live":h.get("session_verified_live")}
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return {},{"status":"UNAVAILABLE_OR_INVALID"}

def load_market(path):
    # Read a single consistent SQLite transaction, only public-market fields.
    # Release the read transaction before heavy analysis; no prolonged WAL lock.
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        universe=db.execute("SELECT isin,symbol,asset_group FROM market_universe ORDER BY isin").fetchall()
        counts=dict(db.execute("SELECT adjusted,COUNT(*) FROM daily_candles GROUP BY adjusted"))
        # Aggregate only; never query private account or portfolio tables.
        available={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        sectors=dict(db.execute("SELECT isin,sector FROM instruments")) if "instruments" in available else {}
        liquidity={}
        if "market_snapshots" in available:
            liquidity={row[0]:row[1:] for row in db.execute("""
                SELECT m.isin,m.snapshot_time,m.closing_price,m.last_price,m.trade_value,m.last_trade_date,m.liquidity_percentile
                FROM market_snapshots m
                JOIN (SELECT isin,MAX(snapshot_time) AS stamp FROM market_snapshots GROUP BY isin) latest
                ON m.isin=latest.isin AND m.snapshot_time=latest.stamp
                JOIN market_universe u ON u.isin=m.isin
            """)}
        inventory={}
        for table in ("financial_history","financial_cache","money_flow_observations","money_flow_symbol_samples","fund_nav_observations","market_snapshots","technical_indicators","trade_level_history"):
            inventory[table]=db.execute("SELECT COUNT(*) FROM "+table).fetchone()[0] if table in available else None
        if counts.get(1,0)>MAX_ROWS:raise ValueError("ROW_BUDGET_EXCEEDED")
        rows=db.execute("""SELECT c.isin,c.candle_time,c.open,c.high,c.low,c.close,c.volume
          FROM daily_candles c JOIN market_universe u ON u.isin=c.isin
          WHERE c.adjusted=1 ORDER BY c.isin,c.candle_time""").fetchall()
        if len(rows)>MAX_ROWS:raise ValueError("ROW_BUDGET_EXCEEDED")
        db.rollback()
    return universe,rows,counts,inventory,sectors,liquidity

def analyze_symbol(isin,symbol,group,rows,asof,today,snapshot,policy_config,quality,coverage_before_cutoff=False):
    result={"isin":isin,"symbol":symbol,"asset_group":group,"stored_candles":len(rows),
            "decision":"INSUFFICIENT_DATA","validation_status":"RESEARCH_ONLY",
            "forecast_status":"UNKNOWN","future_probabilities":{str(h):{k:None for k in EVENTS} for h in HORIZONS},
            "entry":{"status":"UNKNOWN","executable_price_verified":False},
            "profit_protection":{"status":"UNVALIDATED","action":"WAIT_FOR_CONFIRMATION"},
            "replacement":{"status":"INSUFFICIENT_EVIDENCE"}}
    try:
        valid=validated_rows(rows,today)
    except (ValueError,OverflowError,TypeError,OSError) as exc:
        result["reasons"]=["INVALID_HISTORY:"+type(exc).__name__]
        return result
    if not valid:
        result["reasons"]=["NO_VALID_COMPLETED_HISTORY"];return result
    # Use common latest stored date, not each symbol's last date, for the calendar filter.
    active=[r for r in valid if r[5]>0]
    stats=daily_windows(valid,asof)
    stats["all"]["scope"]="AVAILABLE_HISTORY_WITHIN_SIX_MONTHS"
    for w in (1,3):stats[str(w)]=summarize_daily([r[4] for r in active][-w-1:],w)
    stats["calendar_6_months"]={**stats["all"],"from_date":months_before(asof,6).isoformat(),"through_date":asof.isoformat()}
    result["observed_history_start"]=valid[0][0]
    result["observed_history_span_calendar_days"]=(dt.date.fromisoformat(valid[-1][0])-dt.date.fromisoformat(valid[0][0])).days+1
    result.update(last_completed_date=valid[-1][0],valid_completed_bars=len(valid),
                  zero_volume_bars=len(valid)-len(active),historical_statistics=stats)
    cal=stats["calendar_3_months"]
    passed=cal["status"]=="VALID" and cal["history_covers_start"] and cal["positive_percent"]>=55
    result["capital_protection"]=policy.gate(policy_config,quality,passed)
    result["calendar_filter"]={"passed":passed,"threshold_percent":55,
          "status":"PASS" if passed else "FAIL_OR_INSUFFICIENT",
          "not_future_profit_probability":True}
    reasons=["NO_INDEPENDENT_EXECUTION_VALIDATION","FORECAST_NOT_CALIBRATED",
             "MARKET_REGIME_UNKNOWN","POINT_IN_TIME_FUNDAMENTALS_UNVERIFIED",
             "ORDER_BOOK_HALTS_PRICE_LIMITS_UNVERIFIED"]
    # A short observed series is not proof of recent listing. Surface it
    # without pretending that incomplete history satisfies the 55% filter.
    partial=stats["all"]
    if not cal["history_covers_start"] and not coverage_before_cutoff and valid[-1][0]==asof.isoformat() and active and active[-1][0]==asof.isoformat():
        result["opportunity_watch"]={"status":"NEW_OPPORTUNITY_WATCHLIST","listing_date_verified":False,
            "reason":"SHORT_OBSERVED_HISTORY_NOT_CONFIRMED_NEW_LISTING","observed_positive_percent":partial.get("positive_percent"),
            "observed_returns":partial.get("observations",0),"observed_span_calendar_days":result["observed_history_span_calendar_days"],
            "return_1":stats["1"],"return_3":stats["3"],"return_5":stats["5"],"calendar_55_filter_verified":False,
            "forecast_status":"UNKNOWN","actionable":False}
    else:
        result["opportunity_watch"]={"status":"NOT_SHORT_CURRENT_HISTORY","actionable":False}
    if not passed:reasons.append("CALENDAR_3M_POSITIVE_FILTER_NOT_MET")
    if valid[-1][0]!=asof.isoformat():reasons.append("LAGS_LATEST_STORED_DATE")
    if len(active)<121:reasons.append("LIMITED_HISTORY")
    current=features(valid,len(valid)-1) if len(valid)>=60 else None
    result["technical_features"]=current
    item=snapshot.get("symbols",{}).get(isin,{})
    result["fundamental_intelligence"]={"status":"PRELIMINARY_ONLY" if item.get("financial_available") else "UNKNOWN",
         "cache_fresh":item.get("financial_cache_fresh"),"point_in_time_verified":False}
    result["money_flow_intelligence"]={"status":"UNVERIFIED","used_for_decision":False}
    result["execution_feasibility"]={"status":"UNKNOWN","adjusted_price_proxy_only":True}
    if len(valid)>=60:
        # Calculate features once per distinct signal index across horizons/costs.
        result["historical_proxy"]={}
        result["scenario_matching"]={}
        result["temporal_proxy_validation"]={}
        feature_cache={}
        for h in HORIZONS:
            result["historical_proxy"][str(h)]={}
            for name,cost in COSTS.items():
                samples=historical_proxy(valid,h,cost,feature_cache)
                result["historical_proxy"][str(h)][name]=summarize_proxy(samples,policy_config["loss_limit_percent"])
                if h in (20,22) and name=="HIGH_COST":
                    result["scenario_matching"][str(h)]=similar_scenarios(samples,current)
                    result["temporal_proxy_validation"][str(h)]=validation.evaluate(samples)
        result["mathematical_targets"]={"basis":"LAST_ADJUSTED_CLOSE_NOT_EXECUTABLE",
          "assumed_entry":valid[-1][4],"cost_scenario":"HIGH_COST",
          "break_even":rounded(target_math(valid[-1][4],COSTS["HIGH_COST"],0)),
          "targets":{str(k):rounded(target_math(valid[-1][4],COSTS["HIGH_COST"],k)) for k in (1,3,5,10,15,20)},
          "technical_targets_verified":False}
        result["decision"]="NO_TRADE"
    result["reasons"]=reasons
    return result

def analyze(db_path,snapshot_path,now,policy_config=None,progress=None,previous=None):
    if policy_config is None:policy_config=policy.load_policy()
    today=now.astimezone(TEHRAN).date()
    snap,quality=snapshot_info(snapshot_path,now)
    universe,rows,counts,inventory,sectors,liquidity=load_market(db_path)
    if not universe:raise ValueError("EMPTY_UNIVERSE")
    digest=hashlib.sha256()
    groups={}
    # Hash source content, not output timestamp. Keep all universe members.
    for u in universe:digest.update(json.dumps([*u,sectors.get(u[0])],ensure_ascii=False,allow_nan=False).encode()+b"\n")
    for isin,group in itertools.groupby(rows,key=lambda x:x[0]):
        g=[x[1:] for x in group];groups[isin]=g
        for row in g:
            digest.update(json.dumps([isin,*[x if finite(x) or isinstance(x,str) or x is None else repr(x) for x in row]],allow_nan=False).encode()+b"\n")
    dates=[]
    for g in groups.values():
        for row in reversed(g):
            try:
                day=legacy.parse_date(row[0])
                if day<today and all(finite(x) for x in row[1:]) and 0<row[3]<=min(row[1],row[4])<=max(row[1],row[4])<=row[2] and row[5]>0:
                    dates.append(day);break
            except (ValueError,TypeError,OverflowError,OSError):continue
    if not dates:raise ValueError("NO_COMPLETED_MARKET_DATA")
    asof=max(dates)
    cutoff=months_before(asof,6)
    # Strict six-month cap for ALL new model features and outcomes.
    # Older data are counted only as provenance (not used as prices).
    scoped={};prior=set();calendar_set=set()
    for isin,g in groups.items():
        keep=[]
        for row in g:
            try:day=legacy.parse_date(row[0])
            except (ValueError,TypeError,OverflowError,OSError):keep.append(row);continue
            if day<cutoff:prior.add(isin);continue
            if asof<day<=today:continue
            keep.append(row)
        scoped[isin]=keep
        try:
            checked=validated_rows(keep,today)
            calendar_set.update(r[0] for r in checked if r[5]>0)
        except (ValueError,TypeError,OverflowError,OSError):pass
    common_calendar=sorted(calendar_set)
    results={}
    cohorts={h:{} for h in HORIZONS}
    for number,(isin,symbol,group) in enumerate(universe,1):
        if not isinstance(isin,str) or not ISIN.fullmatch(isin):
            raise ValueError("INVALID_UNIVERSE_IDENTITY")
        result=analyze_symbol(isin,symbol,group,scoped.get(isin,[]),asof,today,snap,policy_config,quality,isin in prior)
        result["stored_candles_total"]=len(groups.get(isin,[]))
        results[isin]=result
        try:valid=validated_rows(scoped.get(isin,[]),today)
        except (ValueError,TypeError,OverflowError,OSError):valid=[]
        result["opportunity_intelligence"]=opportunities.inspect(result,valid,asof.isoformat(),common_calendar,liquidity.get(isin),now,legacy.parse_date)
        key=cross.group_key(group,sectors.get(isin),isin)
        if key is not None:
            feature_cache={}
            def cached_features(rows,i):
                if i not in feature_cache:feature_cache[i]=features(rows,i)
                return feature_cache[i]
            for h in HORIZONS:
                cohorts[h].setdefault(key,{})[isin]=cross.collect(valid,common_calendar,h,COSTS["HIGH_COST"],cached_features,net_return)
        if progress:progress(number,len(universe),isin,symbol,result)
    cohort_report=cross.evaluate(cohorts,common_calendar)
    opportunity_report=opportunities.summarize(results,asof.isoformat())
    watch=[{"isin":x["isin"],"symbol":x["symbol"],**x["opportunity_watch"]} for x in results.values()
           if x.get("opportunity_watch",{}).get("status")=="NEW_OPPORTUNITY_WATCHLIST"]
    fingerprint=digest.hexdigest()
    decisions=Counter(x["decision"] for x in results.values())
    filter_pass=sum(x.get("calendar_filter",{}).get("passed") is True for x in results.values())
    validation_counts={}
    for h in ("20","22"):
        folds=[x.get("temporal_proxy_validation",{}).get(h,{}).get("frozen_final_segment") for x in results.values()]
        folds=[x for x in folds if x is not None]
        validation_counts[h]={"symbols_with_temporal_split":len(folds),
          "symbols_with_sufficient_retrospective_proxy_evidence":sum(x["status"]=="RETROSPECTIVE_PROXY_ONLY" for x in folds),
          "scheduled_final_samples":sum(x["scheduled_tests"] for x in folds),
          "evaluated_final_samples":sum(x["evaluated"] for x in folds),
          "unresolved_final_samples":sum(x["unresolved"] for x in folds),
          "unknown_training_final_samples":sum(x["unknown_training"] for x in folds)}
    liquidity_hash=hashlib.sha256(json.dumps(liquidity,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()
    config_hash=hashlib.sha256(json.dumps({"policy":policy_config,"costs":COSTS,"max_history_months":6},sort_keys=True,allow_nan=False).encode()).hexdigest()
    code_hash=hashlib.sha256(b"".join((ROOT/n).read_bytes() for n in ("engine.py","policy.py","validation.py","cross_sectional.py","opportunities.py"))).hexdigest()
    return {"schema_version":SCHEMA_VERSION,"model_version":VERSION,"generated_at":now.isoformat(),
       "configuration_fingerprint":config_hash,"model_source_sha256":code_hash,
       "history_scope":{"maximum_calendar_months":6,"from_date":cutoff.isoformat(),"through_date":asof.isoformat(),"calendar":"GREGORIAN_TEHRAN","legacy_history_unchanged":True},
       "cross_sectional_research":cohort_report,
       "opportunity_research":opportunity_report,
       "opportunity_lifecycle":opportunities.transitions(results,previous),
       "liquidity_source_fingerprint":liquidity_hash,
       "new_opportunity_watchlist":{"status":"RESEARCH_ONLY","count":len(watch),"items":watch,"ranking_method":"NONE_NOT_BUY_SIGNALS"},
       "capital_protection":policy.gate(policy_config,quality,filter_pass>0),
       "temporal_proxy_validation_summary":validation_counts,
       "rankings":{name:{"status":"UNAVAILABLE_NO_VALIDATED_FORECAST","items":[]} for name in
          ("capital_safety","monthly_profit_probability","net_return","risk_adjusted_return","profit_above_10",
           "entry_quality","portfolio_replacement","final_decision")},
       "source_timestamp":asof.isoformat(),"market_data_age_calendar_days":(today-asof).days,
       "source_fingerprint":fingerprint,"snapshot_quality":quality,
       "data_quality":{"universe":len(universe),"adjusted_rows_in_universe":len(rows),"adjusted_rows_in_scope":sum(len(x) for x in scoped.values()),"rows_by_adjustment":counts,"source_table_record_counts":inventory,
          "symbols_with_completed_history":sum(x.get("valid_completed_bars",0)>1 for x in results.values()),
          "calendar_55_filter_passed":filter_pass},
       "cost_assumptions":{k:dict(zip(("buy_rate","sell_rate","slippage_per_side"),v)) for k,v in COSTS.items()},
       "cost_source":"EXISTING_BACKTEST_SCENARIOS_NOT_VERIFIED_ACTUAL_FEES",
       "validation_status":"RESEARCH_ONLY","confidence":"UNKNOWN","market_regime":"UNKNOWN",
       "decision":"NO_TRADE","reason":"NO_VALIDATED_EXECUTABLE_FORECAST",
       "decision_counts":dict(decisions),"final_ranking":[],"trade_actions_available":False,
       "independent_holdout_verified":False,"calibration_verified":False,
       "limitations":["Adjusted OHLC proxy not executable raw prices","No verified historical trading calendar/order book/halts/limits",
         "Current surviving universe only; survivorship bias not removed","No point-in-time advanced fundamentals or verified flow history",
         "Non-overlapping within each horizon does not establish independence across symbols or regimes",
         "No calibrated probability or operational strategy approval","No portfolio replacement or live exit authorization"],
       "symbols":results}

def atomic_write(path,report):
    if path.exists() and path.is_symlink():raise ValueError("SYMLINK_OUTPUT")
    fd,tmp=tempfile.mkstemp(prefix=".capital-",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            os.fchmod(f.fileno(),0o600)
            json.dump(report,f,ensure_ascii=False,allow_nan=False,separators=(",",":"))
            f.flush();os.fsync(f.fileno())
            if f.tell()>MAX_REPORT_BYTES:raise ValueError("REPORT_SIZE_LIMIT")
        os.replace(tmp,path)
        dirfd=os.open(path.parent,os.O_DIRECTORY)
        try:os.fsync(dirfd)
        finally:os.close(dirfd)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--db",type=Path,default=Path("/home/mofid-agent/database/market.db"))
    parser.add_argument("--snapshot",type=Path,default=Path("/var/lib/portfolio-status/latest.json"))
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--policy",type=Path,default=None)
    parser.add_argument("--previous",type=Path,default=None)
    parser.add_argument("--compare-existing",action="store_true")
    args=parser.parse_args()
    # Only permit a new independent output name. Explicitly forbid replacement
    # of either input or the existing ATLAS report/database.
    target=args.output.resolve()
    if args.output.is_symlink() or target.name!="capital-latest.json" or target in (args.db.resolve(),args.snapshot.resolve()):
        parser.error("Use an independent capital-latest.json output")
    start=time.monotonic();now=utc_now()
    try:
        counts=Counter()
        progress_path=target.parent/"capital-progress.json"
        if progress_path.is_symlink() or progress_path.resolve() in (args.db.resolve(),args.snapshot.resolve(),target):
            raise ValueError("UNSAFE_PROGRESS_PATH")
        def publish_progress(payload):
            atomic_write(progress_path,{"schema_version":"capital.progress.1","model_version":VERSION,
                "generated_at":utc_now().isoformat(),**payload})
        publish_progress({"stage":"LOADING_DATA","status":"RUNNING","percent":None})
        def progress(n,total,isin,symbol,result):
            counts[result["decision"]]+=1
            if result.get("opportunity_watch",{}).get("status")=="NEW_OPPORTUNITY_WATCHLIST":counts["NEW_WATCH"]+=1
            if n==1 or n%50==0 or n==total:
                elapsed=time.monotonic()-start
                payload={"stage":"SYMBOL_SCREENING","processed":n,"total":total,"percent":round(n/total*100,2),"current_isin":isin,"current_symbol":symbol,"elapsed_seconds":round(elapsed,2),"symbols_per_second":round(n/max(elapsed,.001),2),"eta_screening_seconds":round(elapsed/n*(total-n),1),"counts":dict(counts)}
                publish_progress({"status":"RUNNING",**payload})
                print("CAPITAL_PROGRESS: "+json.dumps(payload,ensure_ascii=False),flush=True)
        previous=None
        if args.previous and args.compare_existing:raise ValueError("PREVIOUS_MODE_CONFLICT")
        if args.compare_existing and target.exists():
            try:
                if target.is_symlink() or target.stat().st_size>MAX_REPORT_BYTES:raise ValueError("INVALID_EXISTING_REPORT")
                candidate=json.loads(target.read_text())
                stamp=dt.datetime.fromisoformat(candidate["generated_at"])
                if stamp.tzinfo and stamp<now:previous=candidate
            except (OSError,ValueError,TypeError,KeyError,AttributeError):
                previous=None
        if args.previous:
            if args.previous.resolve()==target or args.previous.name!="capital-latest.json" or args.previous.stat().st_size>MAX_REPORT_BYTES:
                raise ValueError("INVALID_PREVIOUS_REPORT")
            previous=json.loads(args.previous.read_text())
            stamp=dt.datetime.fromisoformat(previous["generated_at"])
            if not stamp.tzinfo or stamp>=now:raise ValueError("INVALID_PREVIOUS_TIME")
        report=analyze(args.db,args.snapshot,now,policy.load_policy(args.policy),progress,previous)
        report["duration_seconds"]=rounded(time.monotonic()-start)
        atomic_write(target,report)
        publish_progress({"stage":"REPORT_PUBLISHED","status":"COMPLETED","percent":100,"decision":report["decision"],"watchlist_count":report["new_opportunity_watchlist"]["count"]})
        print(json.dumps({k:v for k,v in report.items() if k not in ("symbols","cross_sectional_research","new_opportunity_watchlist","opportunity_research","opportunity_lifecycle")},ensure_ascii=False,allow_nan=False))
    except Exception as e:
        # Fail closed; do not retain a misleading success as current. No secret
        # exception details in output. The original source databases are untouched.
        failed={"schema_version":SCHEMA_VERSION,"model_version":VERSION,"generated_at":utc_now().isoformat(),
                "decision":"NO_TRADE","validation_status":"INSUFFICIENT_EVIDENCE",
                "confidence":"UNKNOWN","error_type":type(e).__name__,
                "failure_code":str(e) if re.fullmatch(r"[A-Z0-9_:]{1,80}",str(e)) else "RESEARCH_RUN_FAILED",
                "final_ranking":[]}
        try:atomic_write(target,failed)
        except Exception:pass
        try:publish_progress({"stage":"FAILED","status":"FAILED","percent":None,"decision":"NO_TRADE"})
        except Exception:pass
        print(json.dumps(failed),file=sys.stderr)
        return 1
    return 0
if __name__=="__main__":
    raise SystemExit(main())
