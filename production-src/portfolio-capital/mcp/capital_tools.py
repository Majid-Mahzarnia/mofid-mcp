"""ATLAS Capital read-only MCP extension, independent of legacy tools.

Only the root-owned allowlisted dashboard snapshot is read. The two portfolio
tools use the already authorized cached broker report, never a refresh, login,
private research file, trading operation, or caller-selected filesystem path.
"""
import datetime as dt
import json
import math
import os
from pathlib import Path
import re
import stat
import unicodedata
from collections import Counter

VERSION="0.1.0"
SUMMARY=Path("/var/lib/portfolio-capital-public/latest.json")
MAX_BYTES=8*1024*1024
MAX_AGE=3600
ISIN=re.compile(r"[A-Z0-9]{12}\Z")
PATHS=("ESTABLISHED_RESEARCH","EMERGING_RESEARCH","CURRENT_HISTORY_REVIEW","DATA_REVIEW")
IDENTITIES=("PRIMARY_EQUITY_CANDIDATE","FUND_RESEARCH","EQUITY_IDENTITY_REVIEW","OTHER_ASSET_IDENTITY_REVIEW")
HORIZONS=(5,10,15,20,22)
ROW_FIELDS=("isin","symbol","asset_group","path","identity","current","return_1","return_5","return_20","positive_3m","observations_3m","observed_bars","volume_ratio_20","drawdown_percent","liquidity_status","trade_value_irr","missing_observed_market_dates","warnings")
TOOLS=("get_capital_status","get_capital_opportunities","get_capital_symbol_research",
       "get_capital_return_statistics","get_capital_monthly_probability","get_capital_risk",
       "get_capital_entry_exit","get_capital_market_regime","get_capital_validation",
       "get_capital_portfolio_protection","get_capital_replacement")

def num(x):
    return type(x) in (int,float) and math.isfinite(x)

def normalize(x):
    return unicodedata.normalize("NFKC",x).replace("ي","ی").replace("ك","ک").replace("\u200c","").replace(" ","").strip().upper()

def base(status="RESEARCH_ONLY"):
    return {"status":status,"extension_version":VERSION,"validation_status":"RESEARCH_ONLY",
            "decision":"NO_TRADE","forecast_status":"UNKNOWN","strategy_approved":False,
            "trade_actions_available":False,"live_quote_verified":False}

def read_summary(path=SUMMARY,now=None,required_uid=0):
    """Fixed path in production; alternate arguments only for local tests."""
    now=now or dt.datetime.now(dt.timezone.utc)
    try:
        # Directory is part of the trust boundary, not the private engine state.
        parent=path.parent.lstat()
        if not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=required_uid or parent.st_mode&0o022:
            return None,"UNSAFE_SOURCE_DIRECTORY"
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as f:
            s=os.fstat(f.fileno())
            if not stat.S_ISREG(s.st_mode) or s.st_uid!=required_uid or s.st_mode&0o022 or not 0<s.st_size<=MAX_BYTES:
                return None,"UNSAFE_SOURCE_FILE"
            raw=f.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:return None,"SOURCE_TOO_LARGE"
        d=json.loads(raw)
        if not isinstance(d,dict) or d.get("schema_version")!="capital.dashboard.1":
            return None,"UNSUPPORTED_SCHEMA"
        if d.get("status")!="RESEARCH_ONLY":return None,"RESEARCH_UNAVAILABLE"
        if (d.get("model_version")!="0.3.0-research" or d.get("decision")!="NO_TRADE"
            or d.get("forecast_status")!="UNKNOWN" or d.get("trade_actions_available") is not False):
            return None,"UNSUPPORTED_RESEARCH_STATE"
        generated=dt.datetime.fromisoformat(d["generated_at"])
        published=dt.datetime.fromisoformat(d["published_at"])
        age=(now-generated).total_seconds()
        if not 0<=age<=MAX_AGE:return None,"STALE_RESEARCH"
        if not generated<=published<=now:return None,"INVALID_PUBLICATION_TIME"
        source=dt.date.fromisoformat(d["source_date"])
        # Snapshot computation freshness is separate from completed price date.
        if source>now.astimezone(dt.timezone(dt.timedelta(hours=3,minutes=30))).date():
            return None,"INVALID_SOURCE_DATE"
        rows=d.get("rows")
        if not isinstance(rows,list) or not 1<=len(rows)<=10000 or len(rows)!=d.get("universe"):
            return None,"INVALID_UNIVERSE"
        seen=set()
        for r in rows:
            if (not isinstance(r,dict) or not isinstance(r.get("isin"),str) or not ISIN.fullmatch(r["isin"])
                or r["isin"] in seen or r.get("path") not in PATHS or r.get("identity") not in IDENTITIES
                or r.get("actionable") is not False or r.get("forecast_status")!="UNKNOWN"):
                return None,"INVALID_SYMBOL_RECORD"
            if r.get("symbol") is not None and not isinstance(r["symbol"],str):return None,"INVALID_SYMBOL_RECORD"
            if r.get("liquidity_status") not in ("UNKNOWN","OBSERVED_SNAPSHOT_ONLY") or type(r.get("current")) is not bool:return None,"INVALID_SYMBOL_RECORD"
            if not isinstance(r.get("warnings"),list) or any(not isinstance(w,str) for w in r["warnings"]):return None,"INVALID_SYMBOL_RECORD"
            for k in ("return_1","return_5","return_20","positive_3m","observations_3m","observed_bars","volume_ratio_20","drawdown_percent","trade_value_irr","missing_observed_market_dates"):
                if r.get(k) is not None and not num(r[k]):return None,"INVALID_NUMERIC_FIELD"
            seen.add(r["isin"])
        return d,"RESEARCH_ONLY"
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return None,"RESEARCH_UNAVAILABLE"

def meta(d):
    return {**base(),"model_version":d["model_version"],"generated_at":d["generated_at"],
            "published_at":d["published_at"],"source_date":d["source_date"],
            "market_data_age_calendar_days":(dt.datetime.now(dt.timezone(dt.timedelta(hours=3,minutes=30))).date()-dt.date.fromisoformat(d["source_date"])).days,
            "source_mode":"ROOT_OWNED_SANITIZED_MARKET_SNAPSHOT",
            "history_cap_calendar_months":6}

def row_view(r):
    # No arbitrary fields are passed through to MCP.
    return {**{k:r.get(k) for k in ROW_FIELDS},"forecast_status":"UNKNOWN","actionable":False}

def resolve(d,symbol):
    if not isinstance(symbol,str) or not 1<=len(symbol.strip())<=64 or not normalize(symbol):
        return None,{"status":"INVALID_SYMBOL"}
    q=normalize(symbol)
    exact=[r for r in d["rows"] if r["isin"]==q]
    matches=exact or [r for r in d["rows"] if normalize(r.get("symbol") or "")==q]
    if not matches:return None,{"status":"NOT_FOUND"}
    if len(matches)!=1:
        return None,{"status":"AMBIGUOUS_SYMBOL","match_count":len(matches),
                     "matches":[{k:r.get(k) for k in ("isin","symbol","asset_group")} for r in matches[:10]]}
    return matches[0],None

def selected(d,symbol):
    r,error=resolve(d,symbol)
    return r,{**meta(d),**(error or {})}

def observed_returns(r):
    return {"basis":"ADJUSTED_CLOSE_OBSERVED_POSITIVE_VOLUME_BARS",
            "returns_percent":{"1":r.get("return_1"),"5":r.get("return_5"),"20":r.get("return_20")},
            "positive_3m_observed_percent":r.get("positive_3m"),
            "positive_3m_observations":r.get("observations_3m"),
            "three_month_filter_confirmed":True if r.get("path")=="ESTABLISHED_RESEARCH" else None,
            "observed_bars":r.get("observed_bars"),"observed_missing_dates":r.get("missing_observed_market_dates"),
            "full_window_statistics_status":"NOT_EXPORTED_IN_DASHBOARD_SNAPSHOT",
            "is_forecast":False}

def historical_risk(r):
    return {"historical_drawdown_percent":r.get("drawdown_percent"),
            "drawdown_scope":"AVAILABLE_HISTORY_WITHIN_SIX_MONTHS",
            "future_loss_probability_percent":None,"future_loss_above_1_percent_probability":None,
            "future_var95_percent":None,"future_expected_shortfall95_percent":None,
            "loss_limit_percent":1.0,"loss_limit_guaranteed":False,
            "executable_liquidity_verified":False,"risk_of_capital_impairment":"UNKNOWN"}

def monthly(r,horizon):
    return {"isin":r["isin"],"symbol":r.get("symbol"),"horizon_observations":horizon,
            "probability_positive_net_percent":None,"probability_profit_above_10_percent":None,
            "probability_any_loss_percent":None,"probability_loss_above_1_percent":None,
            "expected_net_return_percent":None,"independent_holdout_verified":False,
            "calibration_verified":False,"execution_verified":False,"forecast_status":"UNKNOWN",
            "reason":"NO_VALIDATED_EXECUTABLE_FORECAST"}

def validation_view(d):
    out={}
    for h in HORIZONS:
        v=d.get("validation",{}).get(str(h),{})
        out[str(h)]={k:v.get(k) if num(v.get(k)) else None for k in ("time_blocks","resolved_rows","unresolved_rows")}
        out[str(h)]["forecast"]="UNKNOWN"
    return out

def dashboard_top(d):
    result={}
    for path in PATHS[:2]:
        result[path]={}
        for identity in IDENTITIES[:2]:
            rows=[r for r in d["rows"] if r["path"]==path and r["identity"]==identity and r["current"]
                  and num(r.get("return_5")) and r["return_5"]>0 and r.get("missing_observed_market_dates")==0]
            result[path][identity]=[row_view(r) for r in sorted(rows,key=lambda x:(-x["return_5"],x["isin"]))[:5]]
    return result

def opportunity_page(d,path,identity,limit,offset,sort_by):
    if (path not in ("ALL",*PATHS) or identity not in ("ALL",*IDENTITIES) or
        type(limit) is not int or not 1<=limit<=50 or type(offset) is not int or not 0<=offset<=10000
        or sort_by not in ("ISIN","RETURN_5","TRADE_VALUE","OBSERVED_BARS")):
        return {**meta(d),"status":"INVALID_FILTER"}
    rows=[r for r in d["rows"] if (path=="ALL" or r["path"]==path) and (identity=="ALL" or r["identity"]==identity)]
    k={"RETURN_5":"return_5","TRADE_VALUE":"trade_value_irr","OBSERVED_BARS":"observed_bars"}.get(sort_by)
    rows.sort(key=lambda r:(0,-r[k],r["isin"]) if k and num(r.get(k)) else (1,0,r["isin"]))
    return {**meta(d),"total":len(rows),"offset":offset,"limit":limit,
            "next_offset":offset+limit if offset+limit<len(rows) else None,"sort_by":sort_by,
            "ranking_is_historical_only":True,"items":[row_view(r) for r in rows[offset:offset+limit]]}

def portfolio_view(d,browser_request,analyze_portfolio):
    # Same existing MCP account authorization and cached read command.
    try:
        report=browser_request("mofid_report")
        a=analyze_portfolio(report)
        if a.get("status")!="OK":return {**meta(d),"status":a.get("status","PORTFOLIO_UNAVAILABLE"),"holding_count":None,"action":"WAIT_FOR_CONFIRMATION","holdings":[]}
        holdings=a["holdings"]
        if len(holdings)>200:return {**meta(d),"status":"PORTFOLIO_LIMIT","action":"WAIT_FOR_CONFIRMATION","holdings":[]}
        result=[]
        for h in holdings:
            r,error=resolve(d,h.get("symbol"))
            result.append({"symbol":h.get("symbol"),"quantity":h.get("quantity"),
                 "cached_price_irr":h.get("price_irr"),"market_value_irr":h.get("market_value_irr"),
                 "weight_percent":h.get("weight_percent"),"reported_unrealized_profit_irr":h.get("unrealized_profit_irr"),
                 "concentration_warning":h.get("concentration_warning"),
                 "match_status":error["status"] if error else "EXACT_NORMALIZED_SYMBOL",
                 "research":row_view(r) if r else None,"risk":historical_risk(r) if r else None,
                 "probability_of_losing_current_profit":None,"exit_price_irr":None,"action":"WAIT_FOR_CONFIRMATION"})
        return {**meta(d),"portfolio_generated_at":a["generated_at"],"portfolio_age_seconds":a["age_seconds"],
                "currency":"IRR","holding_count":len(result),"holdings":result,
                "cash_verified":False,"portfolio_loss_probability_percent":None,
                "portfolio_expected_shortfall_percent":None,"action":"WAIT_FOR_CONFIRMATION","orders":[]}
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,OSError):
        return {**meta(d),"status":"PORTFOLIO_UNAVAILABLE","action":"WAIT_FOR_CONFIRMATION","holdings":[]}

def final_decision_view(d,now):
    import datetime as dt
    reasons=set("ACTUAL_FEES_UNVERIFIED ASSUMED_ROUND_TRIP_COST_EXCEEDS_LOSS_LIMIT CAPITAL_LOSS_LIMIT_NOT_ESTABLISHED EXECUTION_UNVERIFIED FORECAST_UNCALIBRATED FUNDAMENTAL_SCORING_UNVALIDATED INDEPENDENT_HOLDOUT_UNVERIFIED MONEY_FLOW_FINALITY_UNVERIFIED MONTHLY_FINAL_OUTCOMES_UNRESOLVED MONTHLY_SAMPLE_FLOOR_NOT_MET NO_VALID_MONEY_FLOW_OBSERVATIONS NO_VERIFIED_RAW_CANDLE_SERIES OFFICIAL_MARKET_REGIME_UNVERIFIED POINT_IN_TIME_UNIVERSE_UNVERIFIED MARKET_ASOF_MISMATCH STALE_RESEARCH_INPUT".split())
    locals_allowed=set("EXECUTION_PRICE_EVIDENCE_INCOMPLETE FIVE_SESSION_FLOW_INCOMPLETE ENTRY_GEOMETRY_UNAVAILABLE TECHNICAL_FEATURES_UNAVAILABLE".split())
    def check(v):
        if not v:raise ValueError("INVALID_FINAL_EVIDENCE")
    def count(v,limit=100000000):
        check(type(v) is int and 0<=v<=limit);return v
    def timestamp(v):
        x=dt.datetime.fromisoformat(v);check(x.tzinfo is not None);return x
    check(d["schema_version"] in ("capital.final-decision.1","capital.final-decision-public.1"))
    check(d["status"]=="RESEARCH_ONLY" and d["decision"]=="NO_TRADE" and d["forecast_status"]=="UNKNOWN" and d["trade_actions_available"] is False and d["ranking_eligible"] is False and d["strategy_approved"] is False and d["independent_holdout_verified"] is False)
    check(count(d["validated_candidates"])==0 and d["final_ranking"]==[])
    generated=timestamp(d["generated_at"])
    check(generated<=now)
    if d["schema_version"]=="capital.final-decision.1":
        sources=d["source_meta"]
        check(set(sources)=={"downside","context","readiness","entry","replay","fundamental"})
        times=[timestamp(x["generated_at"]) for x in sources.values()]
        check(all(x<=generated for x in times))
        oldest=min(times)
    else:oldest=timestamp(d["oldest_source_at"])
    check(oldest<=generated)
    if (now-oldest).total_seconds()>48*3600:
        return {"schema_version":"capital.final-decision-public.1","status":"STALE","decision":"NO_TRADE","forecast_status":"UNKNOWN","trade_actions_available":False}
    n=count(d["universe"],10000);check(n>0)
    check(d["market_asof_aligned"] is True)
    day=dt.date.fromisoformat(d["market_asof"])
    check(day<=now.astimezone(dt.timezone(dt.timedelta(hours=3,minutes=30))).date())
    b=d["blocking_reasons"];check(isinstance(b,list) and 0<len(b)<=len(reasons) and len(set(b))==len(b) and set(b)<=reasons)
    lc=d["local_blocker_counts"];check(isinstance(lc,dict) and set(lc)<=locals_allowed)
    lc={k:count(v,n) for k,v in lc.items()}
    rep={}
    check(set(d["replay"])=={"5","10","15","20","22"})
    for h,v in d["replay"].items():
        total=count(v["blocks"],3000);parts=v["split"]
        check(isinstance(parts,list) and len(parts)==3 and sum(count(x,3000) for x in parts)==total and type(v["sample_floor_met"]) is bool)
        final={}
        for name in ("BASE_COST","HIGH_COST"):
            s=v["final"][name];z={k:count(s[k],3000) for k in ("resolved","unresolved","loss_gt_1","above_10")}
            check(z["resolved"]+z["unresolved"]==parts[2] and z["loss_gt_1"]+z["above_10"]<=z["resolved"])
            final[name]=z
        rep[h]={"blocks":total,"split":parts,"sample_floor_met":v["sample_floor_met"],"final":final}
    check(count(d["fundamental_scoring_eligible"])==0)
    return {"schema_version":"capital.final-decision-public.1","status":"RESEARCH_ONLY","decision":"NO_TRADE","forecast_status":"UNKNOWN",
        "trade_actions_available":False,"ranking_eligible":False,"strategy_approved":False,"independent_holdout_verified":False,
        "generated_at":generated.isoformat(),"oldest_source_at":oldest.isoformat(),"market_asof":day.isoformat(),"market_asof_aligned":True,
        "universe":n,"validated_candidates":0,"final_ranking":[],"blocking_reasons":sorted(b),"local_blocker_counts":lc,
        "fundamental_reports":count(d["fundamental_reports"]),"fundamental_scoring_eligible":0,
        "raw_candle_rows":count(d["raw_candle_rows"]),"valid_money_flow_observations":count(d["valid_money_flow_observations"]),"replay":rep}

def read_final_decision(path=None,now=None,required_uid=0):
    import datetime as dt,json,os,stat
    from pathlib import Path
    path=Path(path) if path is not None else Path("/var/lib/portfolio-capital-public/final-decision.json")
    unavailable={"schema_version":"capital.final-decision-public.1","status":"UNAVAILABLE","decision":"NO_TRADE","forecast_status":"UNKNOWN","trade_actions_available":False}
    try:
        s=path.parent.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid!=required_uid or s.st_mode&0o022:return unavailable
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as f:
            s=os.fstat(f.fileno())
            if not stat.S_ISREG(s.st_mode) or s.st_uid!=required_uid or s.st_mode&0o022 or not 0<s.st_size<=65536:return unavailable
            raw=f.read(65537)
        if len(raw)>65536:return unavailable
        d=json.loads(raw)
        if d["schema_version"]!="capital.final-decision-public.1":return unavailable
        return final_decision_view(d,now or dt.datetime.now(dt.timezone.utc))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):return unavailable

def tsetmc_progress_view(d,now):
    import datetime as dt,math
    schema="capital.tsetmc.progress.1"
    def check(ok):
        if not ok:raise ValueError("INVALID_TSETMC_PROGRESS")
    def count(v,limit):
        check(type(v) is int and 0<=v<=limit);return v
    def ts(v):
        x=dt.datetime.fromisoformat(v);check(x.tzinfo is not None);return x
    safe={"schema_version":schema,"status":"UNAVAILABLE","decision":"NO_TRADE","ranking_eligible":False,
        "raw_basis_verified":False,"flow_finality_verified":False,"trade_actions_available":False}
    check(d["schema_version"]==schema and d["decision"]=="NO_TRADE" and all(d[k] is False for k in ("ranking_eligible","raw_basis_verified","flow_finality_verified","trade_actions_available")))
    generated=ts(d["generated_at"]);expires=ts(d["expires_at"])
    check(generated<=now and expires-generated==dt.timedelta(seconds=180))
    if now>expires:return {**safe,"status":"STALE"}
    status=d["status"]
    check(status in ("UNAVAILABLE","SNAPSHOT_TRANSITION","BLOCKED_REVIEW","CATALOG_STALE","RUNNING_OR_INTERRUPTED","HOLD_REVIEW_REQUIRED","TRANSITION_REVIEW","FLOW_LEDGER_REVIEW","INITIAL_QUEUE_EXHAUSTED","STATE_REVIEW","PENDING","CATALOG_PROOF_REVIEW","PENDING_WITH_ISOLATED_ERRORS","INCREMENTAL_ACTIVE"))
    out={**safe,"status":status,"generated_at":generated.isoformat(),"expires_at":expires.isoformat()}
    if status in ("UNAVAILABLE","SNAPSHOT_TRANSITION"):return out
    check(count(d["universe"],609)==609 and count(d["mapped"],600)==600 and count(d["missing_mapping"],9)==9)
    p=d["price"]
    price={k:count(p[k],600) for k in ("completed","quarantined","pending","running","blocked")}
    price["deferred"]=count(p.get("deferred",0),600)
    check(sum(price.values())==600 and price["running"]<=1)
    price["isolated"]=count(p.get("isolated",0),price["blocked"])
    price["unresolved_blocked"]=price["blocked"]-price["isolated"]
    check(p.get("unresolved_blocked",price["unresolved_blocked"])==price["unresolved_blocked"])
    price["candidate_coverage_percent"]=round(100*price["completed"]/609,4)
    price["candidate_days"]=count(p["candidate_days"],600*190)
    check(price["candidate_days"]<=price["completed"]*190)
    for k in ("requests_total","requests_captured","requests_in_flight"):price[k]=count(p[k],3000)
    check(price["requests_captured"]+price["requests_in_flight"]<=price["requests_total"] and price["requests_in_flight"]<=1)
    pct=round(100*(price["completed"]+price["quarantined"])/600,4)
    check(type(p["processed_percent"]) in (int,float) and math.isfinite(p["processed_percent"]) and abs(p["processed_percent"]-pct)<=0.00005)
    price["processed_percent"]=pct
    flow=None
    if d["flow"] is not None:
        f=d["flow"];flow={k:count(f[k],600) for k in ("completed","review","pending")}
        flow["deferred"]=count(f.get("deferred",0),600)
        flow["isolated"]=count(f.get("isolated",0),600)
        check(sum(flow.values())==price["completed"] and flow["completed"]>=3)
        flow["reserved_failed_requests"]=count(f.get("reserved_failed_requests",0),1200)
        flow["failed_attempts"]=count(f.get("failed_attempts",flow["reserved_failed_requests"]//2),600)
        check(flow["reserved_failed_requests"]==2*flow["failed_attempts"])
        check(flow["isolated"]<=flow["failed_attempts"])
        flow["matched_days"]=count(f["matched_days"],600*190)
        check(flow["matched_days"]<=(flow["completed"]+flow["review"])*190)
        flow["network_requests"]=count(f["network_requests"],1200)
        check(flow["network_requests"]==2*(flow["completed"]+flow["review"]-3))
        check(flow["network_requests"]+flow["reserved_failed_requests"]<=1200)
        flow["archive_bytes"]=count(f["archive_bytes"],6*1024**3)
    c=d["catalog"];captured=ts(c["captured_at"]);age=(generated-captured).total_seconds()
    check(age>=0 and count(c["age_seconds"],10**10)==int(age) and type(c["fresh"]) is bool and c["fresh"]==(age<=172800))
    seq=c["refresh_sequence_verified"]
    if seq is not None:count(seq,3650)
    hold=d["hold"];check(hold in ("NONE","RUN_OR_INTERRUPTION","EXHAUSTED","REVIEW"))
    incremental=None
    if d.get("incremental") is not None:
        z=d["incremental"]
        check(z["enabled"] is True and z["status"]=="RESEARCH_ONLY" and z["decision"]=="NO_TRADE" and z["ranking_eligible"] is False and z["interval_days"]==7)
        incremental={k:count(z[k],609) for k in ("eligible","due","captured","flow_review","source_review","network_deferred","running","recovered_initial_http","recovered_missing_mapping")}
        check(incremental["due"]<=incremental["eligible"] and incremental["flow_review"]<=incremental["captured"] and incremental["running"]<=1 and incremental["recovered_initial_http"]+incremental["recovered_missing_mapping"]<=incremental["captured"])
        incremental.update({"enabled":True,"status":"RESEARCH_ONLY","interval_days":7,"decision":"NO_TRADE","ranking_eligible":False,"attempts":count(z["attempts"],100000),"requests":count(z["requests"],600000),"candidate_days":count(z["candidate_days"],10000000),"archive_bytes":count(z["archive_bytes"],4*1024**3)})
        check(incremental["requests"]<=6*incremental["attempts"])
    return {**out,"universe":609,"mapped":600,"missing_mapping":9,"price":price,"flow":flow,"incremental":incremental,
        "catalog":{"captured_at":captured.isoformat(),"age_seconds":int(age),"refresh_sequence_verified":seq,"fresh":c["fresh"]},"hold":hold}

def read_tsetmc_progress(path=None,now=None,required_uid=0):
    import datetime as dt,json,os,stat
    from pathlib import Path
    path=Path(path) if path is not None else Path("/var/lib/portfolio-tsetmc-public/latest.json")
    unavailable={"schema_version":"capital.tsetmc.progress.1","status":"UNAVAILABLE","decision":"NO_TRADE",
        "ranking_eligible":False,"raw_basis_verified":False,"flow_finality_verified":False,"trade_actions_available":False}
    try:
        s=path.parent.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid!=required_uid or s.st_mode&0o022:return unavailable
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as f:
            s=os.fstat(f.fileno())
            if not stat.S_ISREG(s.st_mode) or s.st_uid!=required_uid or s.st_mode&0o022 or not 0<s.st_size<=16384:return unavailable
            raw=f.read(16385)
        if len(raw)>16384:return unavailable
        return tsetmc_progress_view(json.loads(raw),now or dt.datetime.now(dt.timezone.utc))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):return unavailable


def read_codal_progress():
    import pwd

    path=Path("/var/lib/portfolio-codal-public/latest.json")

    safe={
        "schema_version":"capital.codal.progress.1",
        "status":"UNAVAILABLE",
        "decision":"NO_TRADE",
        "ranking_eligible":False,
        "complete_six_month_coverage":False,
        "financial_values_verified":False,
        "trade_actions_available":False,
    }

    def check(ok):
        if not ok:
            raise ValueError("INVALID_CODAL_PROGRESS")

    def count(x,limit=10000000):
        check(type(x) is int and 0<=x<=limit)
        return x

    def timestamp(x):
        v=dt.datetime.fromisoformat(x)
        check(v.tzinfo is not None)
        return v

    try:
        uid=pwd.getpwnam("portfolio-codal").pw_uid

        st=path.parent.lstat()

        check(stat.S_ISDIR(st.st_mode))
        check(st.st_uid==uid and not st.st_mode&0o022)

        fd=os.open(
            path,
            os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK
        )

        with os.fdopen(fd,"rb") as f:
            st=os.fstat(f.fileno())
            check(stat.S_ISREG(st.st_mode))
            check(st.st_uid==uid and not st.st_mode&0o022)
            check(0<st.st_size<=16384)
            raw=f.read(16385)

        check(len(raw)<=16384)

        d=json.loads(raw)

        for k in (
            "schema_version",
            "decision",
            "ranking_eligible",
            "complete_six_month_coverage",
            "financial_values_verified",
            "trade_actions_available"
        ):
            if type(safe[k]) is bool:
                check(d[k] is safe[k])
            else:
                check(d[k]==safe[k])

        generated=timestamp(d["generated_at"])
        now=dt.datetime.now(dt.timezone.utc)
        age=(now-generated).total_seconds()

        check(age>=0)

        if age>180:
            return {**safe,"status":"STALE"}

        status=d["status"]

        check(status in (
            "UNAVAILABLE",
            "BLOCKED_REVIEW",
            "MAP_STALE",
            "RUNNING",
            "PENDING",
            "BUDGET_REVIEW",
            "FIRST_PASS_IDLE",
            "PENDING_WITH_ISOLATED_ERRORS"
        ))

        out={
            **safe,
            "status":status,
            "generated_at":generated.isoformat(),
            "age_seconds":int(age)
        }

        if status=="UNAVAILABLE":
            return out

        if "expires_at" in d:
            expires=timestamp(d["expires_at"])
            check(expires-generated==dt.timedelta(seconds=180))
            check(now<=expires)

        total=count(d["queue_total"],10000)
        check(total>0)

        keys=(
            "boundary_checked",
            "pending",
            "running",
            "blocked",
            "budget_review"
        )

        for k in keys:
            out[k]=count(d[k],total)

        check(sum(out[k] for k in keys)==total)
        check(out["running"]<=1)

        out["queue_total"]=total

        out["isolated"]=count(
            d.get("isolated",0),out["blocked"]
        )

        out["unresolved_blocked"]=(
            out["blocked"]-out["isolated"]
        )

        check(d.get(
            "unresolved_blocked",
            out["unresolved_blocked"]
        )==out["unresolved_blocked"])

        if status=="PENDING_WITH_ISOLATED_ERRORS":
            check(out["isolated"]>0)
            check(out["unresolved_blocked"]==0)
            check(out["pending"]>0)

        out["progress_percent"]=round(
            100*out["boundary_checked"]/total,4
        )

        for k in (
            "runs",
            "requests_total",
            "requests_committed",
            "requests_stopped",
            "requests_in_flight",
            "versions",
            "active_versions_at_stored_cutoff",
            "sightings"
        ):
            out[k]=count(d[k])

        check(
            out["requests_committed"]
            +out["requests_stopped"]
            +out["requests_in_flight"]
            ==out["requests_total"]
        )

        check(out["requests_in_flight"]<=1)

        check(
            out["active_versions_at_stored_cutoff"]
            <=out["versions"]
        )

        check(d["identity_map_status"] in ("FRESH","STALE"))

        out["identity_map_status"]=d["identity_map_status"]

        last=d.get("last_run")

        if last:
            started=timestamp(last["started_at"])

            ended=(
                timestamp(last["ended_at"])
                if last["ended_at"] else None
            )

            check(started<=generated)
            check(ended is None or started<=ended<=generated)

            check(last["status"] in (
                "PENDING",
                "RUNNING",
                "BOUNDARY_RECHECK_PASS",
                "EMPTY_HEAD_RECHECK_PASS",
                "BUDGET_REVIEW_REQUIRED",
                "BUDGET_CHECKPOINT",
                "BLOCKED_SOURCE_REVIEW",
                "BLOCKED_INTERRUPTED"
            ))

            out["last_run"]={
                "id":count(last["id"]),
                "status":last["status"],
                "started_at":started.isoformat(),
                "ended_at":ended.isoformat() if ended else None
            }

        return out

    except (
        OSError,ValueError,TypeError,KeyError,
        AttributeError,OverflowError,RecursionError
    ):
        return safe

def register_capital_tools(mcp,browser_request,audited,analyze_portfolio):
    # Use the same registration and audit mechanism as the existing service.
    # The functions never mutate source files, initiate a scan, or execute orders.
    from mcp.types import ToolAnnotations
    annotations=ToolAnnotations(readOnlyHint=True,destructiveHint=False,idempotentHint=True,openWorldHint=False)
    def load():
        d,status=read_summary(SUMMARY)
        return d,base(status)

    @mcp.tool(annotations=annotations)
    @audited
    def get_capital_status() -> dict:
        """Return capital research publication, coverage, lifecycle, and NO_TRADE status. Not live market quotes or process telemetry."""
        d,b=load()
        progress=read_tsetmc_progress()
        codal=read_codal_progress()
        if d is None:return {**b,"tsetmc_progress":progress,"codal_progress":codal}
        return {**meta(d),"universe":d["universe"],"paths":dict(Counter(r["path"] for r in d["rows"])),
                "identities":dict(Counter(r["identity"] for r in d["rows"])),
                "liquidity":dict(Counter(r.get("liquidity_status") for r in d["rows"])),
                "lifecycle":{k:d.get("lifecycle",{}).get(k) for k in ("status","change_count")},
                "top":dashboard_top(d),"top_method":"POSITIVE_OBSERVED_5_BAR_RETURN_DESC_CURRENT_NO_OBSERVED_GAPS",
                "scheduler_live_progress":"COLLECTION_SNAPSHOTS_EXPORTED","official_market_regime":"UNKNOWN","final_decision":read_final_decision(),"tsetmc_progress":progress,"codal_progress":codal}

    @mcp.tool(annotations=annotations)
    @audited
    def get_capital_opportunities(path: str="ALL",identity: str="ALL",limit: int=20,offset: int=0,sort_by: str="RETURN_5") -> dict:
        """Browse all screened public symbols, including one-bar and emerging symbols. Paths: ALL, ESTABLISHED_RESEARCH, EMERGING_RESEARCH, CURRENT_HISTORY_REVIEW, DATA_REVIEW. Identities: ALL, PRIMARY_EQUITY_CANDIDATE, FUND_RESEARCH, EQUITY_IDENTITY_REVIEW, OTHER_ASSET_IDENTITY_REVIEW. Sort: ISIN, RETURN_5, TRADE_VALUE, OBSERVED_BARS. Up to 50 rows; descriptive only."""
        d,b=load()
        return opportunity_page(d,path,identity,limit,offset,sort_by) if d is not None else b

    @mcp.tool(annotations=annotations)
    @audited
    def get_capital_symbol_research(symbol: str) -> dict:
        """Find exact Persian symbol or ISIN; return published opportunity and historical evidence, with limitations."""
        d,b=load()
        if d is None:return b
        r,m=selected(d,symbol)
        return {**m,"research":row_view(r),"risk":historical_risk(r)} if r else m

    @mcp.tool(annotations=annotations)
    @audited
    def get_capital_return_statistics(symbol: str) -> dict:
        """Read published 1/5/20 observed-bar adjusted returns and observed three-month positive-day fraction; full statistics are not exported yet."""
        d,b=load()
        if d is None:return b
        r,m=selected(d,symbol)
        return {**m,"isin":r["isin"],"symbol":r.get("symbol"),"statistics":observed_returns(r)} if r else m

    @mcp.tool(annotations=annotations)
    @audited
    def get_capital_monthly_probability(symbol: str,horizon: int=22) -> dict:
        """Read forecast approval and evidence status for 5/10/15/20/22 observations. Returns null probabilities until calibrated execution validation exists."""
        if type(horizon) is not int or horizon not in HORIZONS:return base("INVALID_HORIZON")
        d,b=load()
        if d is None:return b
        r,m=selected(d,symbol)
        return {**m,**monthly(r,horizon),"validation_aggregate":validation_view(d)[str(horizon)]} if r else m

    @mcp.tool(annotations=annotations)
    @audited
    def get_capital_risk(symbol: str) -> dict:
        """Return observed historical drawdown and risk limitations. No future VaR, ES, or guaranteed stop."""
        d,b=load()
        if d is None:return b
        r,m=selected(d,symbol)
        return {**m,"isin":r["isin"],"symbol":r.get("symbol"),"risk":historical_risk(r),"warnings":r.get("warnings",[])} if r else m

    @mcp.tool(annotations=annotations)
    @audited
    def get_capital_entry_exit(symbol: str) -> dict:
        """Return published liquidity observations and entry/exit validation status; no executable order levels or quantities."""
        d,b=load()
        if d is None:return b
        r,m=selected(d,symbol)
        if not r:return m
        return {**m,"isin":r["isin"],"symbol":r.get("symbol"),"liquidity_status":r.get("liquidity_status"),
                "trade_value_irr":r.get("trade_value_irr"),"volume_ratio_20":r.get("volume_ratio_20"),
                "ideal_entry_irr":None,"maximum_entry_irr":None,"stop_loss_irr":None,"target_irr":None,
                "execution_status":"UNKNOWN","orders":[],"warnings":r.get("warnings",[])}

    @mcp.tool(annotations=annotations)
    @audited
    def get_capital_market_regime() -> dict:
        """Return official regime availability and coverage of the published research universe. Counts are not an official index or market breadth."""
        d,b=load()
        if d is None:return b
        return {**meta(d),"market_regime":"UNKNOWN","official_benchmark_verified":False,
                "research_path_counts":dict(Counter(r["path"] for r in d["rows"])),
                "reason":"OFFICIAL_MARKET_REGIME_NOT_VALIDATED"}

    @mcp.tool(annotations=annotations)
    @audited
    def get_capital_validation() -> dict:
        """Return descriptive common time-block counts, resolved/unresolved historical rows, and validation status; no independent holdout or approved strategy."""
        d,b=load()
        progress=read_tsetmc_progress()
        codal=read_codal_progress()
        if d is None:return {**b,"tsetmc_progress":progress,"codal_progress":codal}
        return {**meta(d),"horizons":validation_view(d),"independent_holdout_verified":False,
                "calibration_verified":False,"execution_verified":False,"fitted_forecast_available":False,
                "cross_symbol_dependence":"SHARED_MARKET_TIME_BLOCKS_NOT_INDEPENDENT","final_decision":read_final_decision(),"tsetmc_progress":progress,"codal_progress":codal}

    @mcp.tool(annotations=annotations)
    @audited
    def get_capital_portfolio_protection() -> dict:
        """Read existing authorized cached portfolio, match exact symbols to public capital research, disclose concentration and unknown exit/loss risk. Never refresh or trade."""
        d,b=load()
        return portfolio_view(d,browser_request,analyze_portfolio) if d is not None else b

    @mcp.tool(annotations=annotations)
    @audited
    def get_capital_replacement(holding_symbol: str,candidate_symbol: str) -> dict:
        """Compare two exact public research symbols descriptively; no holding ownership, executable cost, correlation-adjusted benefit, or replacement approval inferred."""
        d,b=load()
        if d is None:return b
        a,m=selected(d,holding_symbol)
        if not a:return m
        c,n=selected(d,candidate_symbol)
        if not c:return n
        if a["isin"]==c["isin"]:return {**meta(d),"status":"SAME_SYMBOL"}
        return {**meta(d),"holding_symbol_research":row_view(a),"candidate_symbol_research":row_view(c),
                "holding_ownership_verified":False,"net_replacement_benefit_irr":None,
                "correlation_verified":False,"replacement_status":"INSUFFICIENT_EVIDENCE",
                "action":"WAIT_FOR_CONFIRMATION","replacement_candidates":[],"orders":[]}
