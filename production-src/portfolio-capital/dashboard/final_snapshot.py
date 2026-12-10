#!/usr/bin/env python3
"""Build a sanitized candidate only; never publish to the live directory."""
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

def main():
    import argparse,datetime as dt,json,os,stat
    from pathlib import Path
    p=argparse.ArgumentParser()
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if os.geteuid()!=0 or a.source.name!="final-decision.json" or a.output.name!="final-decision.json" or a.output.resolve()==a.source.resolve() or a.output.parent.resolve().is_relative_to(Path("/var/lib/portfolio-capital-public")):
        p.error("Root and independent staging output required")
    fd=os.open(a.source,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o077 or not 0<s.st_size<=16*1024*1024:raise ValueError("PRIVATE_SOURCE")
        raw=f.read(16*1024*1024+1)
    if len(raw)>16*1024*1024:raise ValueError("SOURCE_BUDGET")
    d=final_decision_view(json.loads(raw),dt.datetime.now(dt.timezone.utc))
    if d["status"]!="RESEARCH_ONLY":raise ValueError("STALE_RESEARCH")
    out=json.dumps(d,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    if len(out)>65536:raise ValueError("OUTPUT_BUDGET")
    fd=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644)
    with os.fdopen(fd,"wb") as f:f.write(out);f.flush();os.fsync(f.fileno())
    print("FINAL_PUBLIC_CANDIDATE: PASS",d["universe"],len(d["blocking_reasons"]))
if __name__=="__main__":main()
