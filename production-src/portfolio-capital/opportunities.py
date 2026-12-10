"""Descriptive opportunity evidence, not a trading model or calibrated score."""
import datetime as dt
import math
import statistics as st
from collections import Counter

FUNDS={"COMMODITY_FUND","EQUITY_FUND","FIXED_INCOME_FUND","FUND_OF_FUNDS","MIXED_FUND","REAL_ESTATE_FUND","SECTOR_FUND"}
def num(x):
    return type(x) in (int,float) and math.isfinite(x)
def rnd(x):
    return round(x,6) if num(x) else None

def classification(isin,group):
    if group=="EQUITY":
        return "PRIMARY_EQUITY_CANDIDATE" if isin.endswith("1") else "EQUITY_IDENTITY_REVIEW"
    if group in FUNDS:return "FUND_RESEARCH"
    return "OTHER_ASSET_IDENTITY_REVIEW"

def momentum(rows):
    active=[r for r in rows if r[5]>0]
    closes=[r[4] for r in active]
    returns={}
    for n in (1,3,5,10,20,30):
        returns[str(n)]=rnd(100*(closes[-1]/closes[-n-1]-1)) if len(closes)>n else None
    prior=active[-21:-1]
    volume_ratio=rnd(active[-1][5]/st.fmean(r[5] for r in prior)) if len(prior)==20 else None
    range_={}
    for n in (5,10,20):
        if len(active)>n:
            # Exclude current bar: prior range is descriptive, not a validated support or resistance.
            p=active[-n-1:-1]
            lo=min(r[3] for r in p);hi=max(r[2] for r in p)
            range_[str(n)]={"prior_low_adjusted":lo,"prior_high_adjusted":hi,
                  "distance_from_prior_low_percent":rnd(100*(closes[-1]/lo-1)),
                  "distance_from_prior_high_percent":rnd(100*(closes[-1]/hi-1)),
                  "close_above_prior_high":closes[-1]>hi,"close_below_prior_low":closes[-1]<lo}
        else:range_[str(n)]=None
    return {"observed_positive_volume_bars":len(active),"last_adjusted_close":closes[-1] if closes else None,
            "returns_percent":returns,
            "five_session_momentum_change_pp":rnd(returns["5"]-100*(closes[-6]/closes[-11]-1)) if len(closes)>=11 else None,
            "volume_ratio_20":volume_ratio,"prior_ranges":range_,
            "last_bar_positive_volume":bool(rows and rows[-1][5]>0),
            "volume_price_divergence_warning":bool(volume_ratio is not None and volume_ratio>1 and returns["1"] is not None and returns["1"]<0),
            "basis":"ADJUSTED_CLOSE_OBSERVED_POSITIVE_VOLUME_BARS"}

def liquidity(record,asof,now,parse_date):
    base={"status":"UNKNOWN","executable_liquidity_verified":False,"bid_ask_spread":None,"order_book_depth":None,"trade_count":None}
    if not record:return base
    observed,close,last,value,trade_day,pct=record
    try:
        stamp=dt.datetime.fromisoformat(observed.replace("Z","+00:00"))
        age=(now-stamp).total_seconds()
        day=parse_date(trade_day).isoformat()
    except (TypeError,ValueError,AttributeError,OverflowError,OSError):return {**base,"reason":"INVALID_SOURCE_DATE"}
    # A same-day observation may refer to a completed prior session.
    # Require source trade date alignment and <=24h observation age.
    if not 0<=age<=86400 or day!=asof:
        return {**base,"reason":"STALE_OR_MISMATCHED_OBSERVATION","observed_at":observed,"trade_date":day}
    if not num(value) or value<0:return {**base,"reason":"INVALID_TRADE_VALUE"}
    return {**base,"status":"OBSERVED_SNAPSHOT_ONLY","observed_at":observed,"trade_date":day,
            "trade_value_irr":value,"liquidity_percentile_source_value":pct if num(pct) else None,
            "closing_price_source_irr":close if num(close) and close>0 else None,
            "last_price_source_irr":last if num(last) and last>0 else None,
            "source":"market_snapshots","live_quote_verified":False}

def inspect(result,rows,asof,calendar,record,now,parse_date):
    identity=classification(result["isin"],result["asset_group"])
    m=momentum(rows)
    active=[r for r in rows if r[5]>0]
    observed={r[0] for r in active}
    expected=[d for d in calendar if active and active[0][0]<=d<=asof]
    missing=sum(d not in observed for d in expected)
    current=bool(active and active[-1][0]==asof and rows[-1][0]==asof and rows[-1][5]>0)
    liq=liquidity(record,asof,now,parse_date)
    path="DATA_REVIEW"
    if current and result.get("calendar_filter",{}).get("passed"):
        path="ESTABLISHED_RESEARCH"
    elif current and result.get("opportunity_watch",{}).get("status")=="NEW_OPPORTUNITY_WATCHLIST":
        path="EMERGING_RESEARCH"
    elif current and len(active)>1:
        path="CURRENT_HISTORY_REVIEW"
    warnings=[]
    if not current:warnings.append("CURRENT_POSITIVE_VOLUME_BAR_UNAVAILABLE")
    if missing:warnings.append("MISSING_OBSERVED_MARKET_DATES")
    if liq["status"]!="OBSERVED_SNAPSHOT_ONLY":warnings.append("LIQUIDITY_SNAPSHOT_UNVERIFIED")
    if m["volume_price_divergence_warning"]:warnings.append("VOLUME_EXPANSION_WITH_PRICE_DECLINE")
    if identity in ("OTHER_ASSET_IDENTITY_REVIEW","EQUITY_IDENTITY_REVIEW"):warnings.append("ASSET_IDENTITY_REVIEW_REQUIRED")
    if not result.get("calendar_filter",{}).get("passed"):warnings.append("THREE_MONTH_FILTER_NOT_CONFIRMED")
    warnings.extend(["EXECUTION_UNKNOWN","FORECAST_UNKNOWN"])
    return {"path":path,"identity":identity,"identity_inferred":True,"current_completed_bar":current,
            "missing_observed_market_dates":missing,"observed_calendar_verified":False,
            "momentum":m,"liquidity":liq,"warnings":warnings,
            "entry_quality":{"status":"UNKNOWN","ideal_entry_irr":None,"max_entry_irr":None,
                "prior_range_only":m["prior_ranges"],"reason":"RAW_EXECUTION_PRICES_AND_FILL_CONSTRAINTS_UNVERIFIED"},
            "forecast_status":"UNKNOWN","actionable":False,"decision":"NO_TRADE",
            "explanation_fa":("سابقه مشاهده‌شده کوتاه است؛ بررسی فرصت بدون تأیید خرید." if path=="EMERGING_RESEARCH" else
                              "فیلتر سه‌ماهه عبور کرده؛ شواهد اجرای معامله و احتمال سود هنوز تأیید نشده‌اند." if path=="ESTABLISHED_RESEARCH" else
                              "داده یا فیلتر اولیه نیازمند بررسی است.")}

def summarize(results,asof):
    paths=Counter();identities=Counter();items={};by_identity={};liquidity_counts=Counter()
    breadth=Counter()
    for isin,item in results.items():
        e=item["opportunity_intelligence"]
        path=e["path"];identity=e["identity"]
        paths[path]+=1;identities[identity]+=1
        by_identity.setdefault(path,Counter())[identity]+=1
        liquidity_counts[e['liquidity']['status']]+=1
        items.setdefault(path,[]).append({"isin":isin,"symbol":item["symbol"],"asset_group":item["asset_group"],
             "identity":identity,"positive_percent":item.get("historical_statistics",{}).get("all",{}).get("positive_percent"),
             "returns_percent":e["momentum"]["returns_percent"],"liquidity_status":e["liquidity"]["status"],
             "warnings":e["warnings"],"actionable":False})
        if identity=="PRIMARY_EQUITY_CANDIDATE":
            breadth["universe"]+=1
            r=e["momentum"]["returns_percent"]["1"]
            if e["current_completed_bar"] and r is not None and e["missing_observed_market_dates"]==0:
                breadth["positive" if r>0 else "negative" if r<0 else "flat"]+=1
            else:breadth["unavailable"]+=1
    # Inferred surviving universe breadth, not official market-wide breadth or regime.
    return {"status":"RESEARCH_ONLY","source_date":asof,"path_counts":dict(paths),"identity_counts":dict(identities),
            "paths":items,"path_identity_counts":{k:dict(v) for k,v in by_identity.items()},"liquidity_counts":dict(liquidity_counts),"ranking_method":"NONE_DESCRIPTIVE_SCREENING","official_market_regime":"UNKNOWN",
            "observed_primary_equity_breadth_proxy":dict(breadth),"trade_actions_available":False}

def transitions(current,previous):
    if not isinstance(previous,dict) or previous.get("model_version")!="0.3.0-research" or previous.get("decision")!="NO_TRADE" or previous.get("schema_version")!="capital.1":
        return {"status":"BASELINE_ONLY","changes":[],"previous_comparable":False}
    old=previous.get("symbols",{})
    if not isinstance(old,dict) or not old or any(not isinstance(x,dict) or not isinstance(x.get("opportunity_intelligence"),dict) for x in old.values()):return {"status":"BASELINE_ONLY","changes":[],"previous_comparable":False}
    changes=[]
    for isin,item in current.items():
        before=old.get(isin,{}).get("opportunity_intelligence",{}).get("path")
        after=item["opportunity_intelligence"]["path"]
        if before!=after:changes.append({"isin":isin,"before":before,"after":after})
    for isin in sorted(set(old)-set(current)):changes.append({"isin":isin,"before":old[isin].get("opportunity_intelligence",{}).get("path"),"after":"NOT_IN_CURRENT_UNIVERSE"})
    return {"status":"OBSERVED_PATH_CHANGES","previous_comparable":True,"changes":changes,
            "not_listing_or_trade_events":True}
