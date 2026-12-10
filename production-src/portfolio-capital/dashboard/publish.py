#!/usr/bin/env python3
"""Publish a small allowlisted, public-market-only research dashboard summary."""
import argparse
import datetime as dt
import json
import math
import os
from pathlib import Path
import re
import stat
import tempfile
from collections import Counter

TARGET=Path("/var/lib/portfolio-capital-public")
LIMIT=96*1024*1024
PATHS=("ESTABLISHED_RESEARCH","EMERGING_RESEARCH","CURRENT_HISTORY_REVIEW","DATA_REVIEW")
IDENTITIES=("PRIMARY_EQUITY_CANDIDATE","FUND_RESEARCH","EQUITY_IDENTITY_REVIEW","OTHER_ASSET_IDENTITY_REVIEW")
ISIN=re.compile(r"[A-Z0-9]{12}\Z")
def number(x):
    return x if type(x) in (float,int) and math.isfinite(x) else None
def text(x,n=100):
    return x[:n] if isinstance(x,str) else None
def stamp(x):
    d=dt.datetime.fromisoformat(x)
    if d.tzinfo is None:raise ValueError("NAIVE_TIMESTAMP")
    return d

def summary(report,now):
    if (report.get("schema_version")!="capital.1" or report.get("model_version")!="0.3.0-research" or
        report.get("decision")!="NO_TRADE" or report.get("validation_status")!="RESEARCH_ONLY" or
        report.get("trade_actions_available") is not False or report.get("final_ranking")!=[]):
        raise ValueError("UNSUPPORTED_OR_FAILED_REPORT")
    age=(now-stamp(report["generated_at"])).total_seconds()
    if not 0<=age<=3600:raise ValueError("STALE_REPORT")
    source=dt.date.fromisoformat(report["source_timestamp"])
    if source>now.date():raise ValueError("FUTURE_SOURCE")
    data=report["symbols"]
    if not isinstance(data,dict) or not 1<=len(data)<=10000:raise ValueError("SYMBOL_COUNT")
    paths=Counter();identities=Counter();liqs=Counter();rows=[]
    for key,s in data.items():
        if not ISIN.fullmatch(key) or s.get("isin")!=key:raise ValueError("SYMBOL_IDENTITY")
        e=s["opportunity_intelligence"];path=e["path"];identity=e["identity"]
        if path not in PATHS or identity not in IDENTITIES or e.get("actionable") is not False:raise ValueError("PATH_INVALID")
        paths[path]+=1;identities[identity]+=1
        m=e["momentum"];liq=e["liquidity"];liqs[liq["status"]]+=1
        stats=s.get("historical_statistics",{})
        p=stats.get("calendar_3_months",{})
        rows.append({"isin":key,"symbol":text(s.get("symbol"),80),"asset_group":text(s.get("asset_group"),64),
            "path":path,"identity":identity,"current":e.get("current_completed_bar") is True,
            "return_5":number(m["returns_percent"].get("5")),"return_1":number(m["returns_percent"].get("1")),
            "return_20":number(m["returns_percent"].get("20")),"positive_3m":number(p.get("positive_percent")),
            "observations_3m":number(p.get("observations")),"observed_bars":number(m.get("observed_positive_volume_bars")),
            "volume_ratio_20":number(m.get("volume_ratio_20")),
            "drawdown_percent":number(stats.get("all",{}).get("maximum_drawdown_percent")),
            "liquidity_status":text(liq["status"],48),"trade_value_irr":number(liq.get("trade_value_irr")) if liq["status"]=="OBSERVED_SNAPSHOT_ONLY" else None,
            "missing_observed_market_dates":number(e.get("missing_observed_market_dates")),
            "warnings":[text(w,80) for w in e.get("warnings",[])[:12] if isinstance(w,str)],
            "forecast_status":"UNKNOWN","actionable":False})
    # Explicit, deterministic descriptive sorting, separate by path and type.
    # No composite score; no "best buy" claim; no false rank for one-bar assets.
    def top(path,identity):
        found=[r for r in rows if r["path"]==path and r["identity"]==identity and r["current"] and
               r["return_5"] is not None and r["return_5"]>0 and r["missing_observed_market_dates"]==0]
        return sorted(found,key=lambda r:(-r["return_5"],r["isin"]))[:5]
    top_groups={p:{i:top(p,i) for i in IDENTITIES[:2]} for p in PATHS[:2]}
    horizons=report.get("cross_sectional_research",{}).get("horizons",{})
    validation={}
    for h in ("5","10","15","20","22"):
        v=horizons.get(h,{})
        groups=v.get("groups",[])
        validation[h]={"time_blocks":number(v.get("market_time_blocks")),
                       "resolved_rows":sum(g["resolved_rows"] for g in groups),
                       "unresolved_rows":sum(g["unresolved_rows"] for g in groups),"forecast":"UNKNOWN"}
    return {"schema_version":"capital.dashboard.1","model_version":"0.3.0-research","status":"RESEARCH_ONLY",
        "generated_at":report["generated_at"],"source_date":source.isoformat(),"published_at":now.isoformat(),
        "decision":"NO_TRADE","forecast_status":"UNKNOWN","trade_actions_available":False,
        "universe":len(rows),"paths":dict(paths),"identities":dict(identities),"liquidity":dict(liqs),
        "top":top_groups,"top_method":"POSITIVE_OBSERVED_5_BAR_RETURN_DESC_CURRENT_NO_OBSERVED_GAPS",
        "rows":rows,"validation":validation,"market_regime":"UNKNOWN",
        "lifecycle":{"status":text(report.get("opportunity_lifecycle",{}).get("status"),48),"change_count":len(report.get("opportunity_lifecycle",{}).get("changes",[]))}}

def secure_read(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        info=os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size>LIMIT:raise ValueError("INVALID_SOURCE_FILE")
        data=f.read(LIMIT+1)
        if len(data)>LIMIT:raise ValueError("SOURCE_TOO_LARGE")
        return json.loads(data)
def publish(d,target=TARGET):
    # Fixed root-owned directory, not writable by the compute or web identity.
    if target.is_symlink():raise ValueError("UNSAFE_TARGET")
    target.mkdir(mode=0o755,exist_ok=True)
    s=target.stat()
    if s.st_uid!=os.geteuid() or s.st_mode&0o022:raise ValueError("UNSAFE_DIRECTORY")
    fd,tmp=tempfile.mkstemp(prefix=".capital-summary-",dir=target)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            os.fchmod(f.fileno(),0o644)
            json.dump(d,f,ensure_ascii=False,allow_nan=False,separators=(",",":"))
            f.flush();os.fsync(f.fileno())
            if f.tell()>8*1024*1024:raise ValueError("SUMMARY_SIZE")
        os.replace(tmp,target/"latest.json")
        dfd=os.open(target,os.O_DIRECTORY)
        try:os.fsync(dfd)
        finally:os.close(dfd)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def main():
    p=argparse.ArgumentParser()
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--report",type=Path)
    mode.add_argument("--invalidate",action="store_true")
    a=p.parse_args()
    if os.geteuid()!=0 or (a.report and a.report.name!="capital-latest.json"):p.error("Root and independent market report required")
    if a.invalidate:
        publish({"schema_version":"capital.dashboard.1","status":"UNAVAILABLE","decision":"NO_TRADE","forecast_status":"UNKNOWN","trade_actions_available":False})
        print("CAPITAL_DASHBOARD_INVALIDATED")
        return 0
    try:
        d=summary(secure_read(a.report),dt.datetime.now(dt.timezone.utc))
        publish(d)
        print("CAPITAL_DASHBOARD_PUBLIC_SUMMARY: PASS",d["universe"])
    except Exception as e:
        print("CAPITAL_DASHBOARD_PUBLIC_SUMMARY: FAIL",type(e).__name__)
        # No stale positive signal survives publication failure.
        try:publish({"schema_version":"capital.dashboard.1","status":"UNAVAILABLE","decision":"NO_TRADE","forecast_status":"UNKNOWN","trade_actions_available":False})
        except Exception:pass
        return 1
    return 0
if __name__=="__main__":raise SystemExit(main())
