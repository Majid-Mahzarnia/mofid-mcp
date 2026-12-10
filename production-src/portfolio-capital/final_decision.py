#!/usr/bin/env python3
"""Offline integration of accepted research artifacts. No trading or public publication."""
import argparse
from collections import Counter
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import stat

BASE=Path("/var/lib/portfolio-capital-audit")
MAX_AGE=48*3600
MAX_BYTES=96*1024*1024
HORIZONS=("5","10","15","20","22")
SOURCES={
 "downside":("downside-research","downside-research.json","capital.downside-research.1","mofid-agent"),
 "context":("market-context","market-context.json","capital.market-context.1","mofid-agent"),
 "readiness":("source-readiness","source-readiness.json","capital.source-readiness.1","mofid-agent"),
 "entry":("entry-geometry","entry-geometry.json","capital.entry-geometry.1","mofid-agent"),
 "replay":("portfolio-replay","portfolio-replay.json","capital.portfolio-replay.1","mofid-agent"),
 "fundamental":("codal-fundamental-quality","fundamental-quality.json","capital.fundamental.quality-ledger.1","root"),
 "portfolio":("profit-protection","profit-protection.json","capital.profit-protection.1","mofid-agent")}
ISIN=re.compile(r"IR[A-Z0-9]{10}\Z")
def require(ok,reason):
    if not ok:raise ValueError(reason)
def count(v):
    require(type(v) is int and 0<=v<=100000000,"INVALID_COUNT")
    return v
def stamp(v):
    x=dt.datetime.fromisoformat(v)
    require(x.tzinfo is not None,"NAIVE_TIMESTAMP")
    return x
def read_source(key,path):
    prefix,name,_,owner=SOURCES[key]
    require(path.is_absolute() and path.parent.parent.parent==BASE and path.parent.name=="results"
        and path.name==name and re.fullmatch(prefix+r"-[A-Za-z0-9]+",path.parent.parent.name)
        and path.resolve()==path,"SOURCE_PATH")
    uid=pwd.getpwnam(owner).pw_uid
    for folder,expected in ((BASE,0),(path.parent.parent,0),(path.parent,uid)):
        s=folder.lstat()
        require(stat.S_ISDIR(s.st_mode) and s.st_uid==expected and not s.st_mode&0o022,"SOURCE_DIRECTORY")
    require(not path.parent.stat().st_mode&0o077,"PRIVATE_RESULT_DIRECTORY")
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        require(stat.S_ISREG(s.st_mode) and s.st_uid==uid and not s.st_mode&0o077 and 0<s.st_size<=MAX_BYTES,"PRIVATE_SOURCE_FILE")
        raw=f.read(MAX_BYTES+1)
        require(len(raw)<=MAX_BYTES,"SOURCE_BUDGET")
    return json.loads(raw),hashlib.sha256(raw).hexdigest()
def contract(key,r,now):
    require(isinstance(r,dict) and r.get("schema_version")==SOURCES[key][2]
        and r.get("status")=="RESEARCH_ONLY" and r.get("decision")=="NO_TRADE"
        and r.get("ranking_eligible") is False and r.get("trade_actions_available") is False,"SOURCE_CONTRACT_"+key)
    age=(now-stamp(r["generated_at"])).total_seconds()
    require(age>=0,"FUTURE_SOURCE")
    return {"generated_at":r["generated_at"],"fresh_for_audit":age<=MAX_AGE}
def symbol_map(r,n):
    x=r["symbols"]
    require(isinstance(x,dict) and len(x)==n,"SYMBOL_COUNT")
    for isin,item in x.items():
        require(ISIN.fullmatch(isin) and isinstance(item,dict) and isinstance(item.get("symbol"),str)
            and item.get("ranking_eligible") is False and item.get("decision")=="NO_TRADE","SYMBOL_CONTRACT")
    return x
def summarize_replay(r):
    require(r.get("independent_holdout_verified") is False and r.get("execution_verified") is False,"REPLAY_FLAGS")
    out={}
    for h in HORIZONS:
        v=r["horizons"][h]
        total=count(v["blocks"]);parts=[count(v[k]) for k in ("initial_history_blocks","development_blocks","final_blocks")]
        require(total==sum(parts),"REPLAY_SPLIT_COUNT")
        f=v["splits"]["frozen_final_segment"]
        require(count(f["blocks"])==parts[2],"REPLAY_FINAL_COUNT")
        costs={}
        for name in ("BASE_COST","HIGH_COST"):
            s=f["costs"][name]["fixed_rule"];n=count(s["blocks"]);ok=count(s["resolved_blocks"]);missing=count(s["unresolved_blocks"])
            loss=count(s["loss_gt_1_count"]);gain=count(s["above_10_count"])
            require(n==parts[2] and ok+missing==n and loss+gain<=ok,"REPLAY_OUTCOME_COUNT")
            require(not missing or s["compound_return_percent"] is None,"UNRESOLVED_COMPOUND_RETURN")
            costs[name]={"resolved":ok,"unresolved":missing,"loss_gt_1":loss,"above_10":gain}
        require(type(v["sample_floor_met"]) is bool,"SAMPLE_FLOOR")
        out[h]={"blocks":total,"split":parts,"sample_floor_met":v["sample_floor_met"],"final":costs}
    return out
def integrate(reports,now):
    require(set(reports)==set(SOURCES),"MISSING_SOURCE")
    meta={k:contract(k,v,now) for k,v in reports.items()}
    d,c,s,e,r,f,p=(reports[k] for k in ("downside","context","readiness","entry","replay","fundamental","portfolio"))
    n=count(d["universe"]);require(0<n<=10000,"UNIVERSE")
    require(all(count(x)==n for x in (c["scope"]["universe"],s["universe"],e["scope"]["universe"],r["scope"]["universe"])),"UNIVERSE_MISMATCH")
    dm,cm,em=(symbol_map(x,n) for x in (d,c,e))
    require(set(dm)==set(cm)==set(em),"UNIVERSE_IDENTITY_MISMATCH")
    require(all(dm[k]["symbol"]==cm[k]["symbol"]==em[k]["symbol"] for k in dm),"SYMBOL_NAME_MISMATCH")
    dates=[d["scope"]["last_calendar_date"],c["scope"]["asof"],e["scope"]["asof"],r["scope"]["last_date"]]
    require(all(dt.date.fromisoformat(x)<=now.date() for x in dates),"MARKET_DATE")
    aligned=len(set(dates))==1
    market_fresh=all(v["fresh_for_audit"] for k,v in meta.items() if k!="portfolio")
    replay=summarize_replay(r)
    floor=count(f["scoring_eligible_reports"]);reports_count=count(f["reports"])
    require(floor==0 and reports_count<=count(f["expected_reports"]) and f.get("score_model_validated") is False
        and f.get("financial_values_verified") is False,"FUNDAMENTAL_GATE")
    require(d.get("forecast_calibrated") is False and c.get("execution_verified") is False
        and c.get("money_flow_final_session_verified") is False and c.get("market_regime")=="UNKNOWN"
        and e.get("execution_verified") is False and e.get("actual_fee_schedule_verified") is False
        and s.get("verified_flow_promotions")==0 and s.get("raw_candle_imports")==0,"EVIDENCE_FLAGS")
    reasons=["ACTUAL_FEES_UNVERIFIED","EXECUTION_UNVERIFIED","MONEY_FLOW_FINALITY_UNVERIFIED",
        "FUNDAMENTAL_SCORING_UNVALIDATED","OFFICIAL_MARKET_REGIME_UNVERIFIED",
        "FORECAST_UNCALIBRATED","INDEPENDENT_HOLDOUT_UNVERIFIED","POINT_IN_TIME_UNIVERSE_UNVERIFIED",
        "CAPITAL_LOSS_LIMIT_NOT_ESTABLISHED"]
    if not aligned:reasons.append("MARKET_ASOF_MISMATCH")
    if not market_fresh:reasons.append("STALE_RESEARCH_INPUT")
    if not replay["22"]["sample_floor_met"]:reasons.append("MONTHLY_SAMPLE_FLOOR_NOT_MET")
    if replay["22"]["final"]["HIGH_COST"]["unresolved"]:reasons.append("MONTHLY_FINAL_OUTCOMES_UNRESOLVED")
    geom=d["cost_geometry"]
    require(all(type(geom[k]["immediate_net_loss_limit_1_feasible"]) is bool for k in ("BASE_COST","HIGH_COST")),"COST_GEOMETRY")
    if any(not geom[k]["immediate_net_loss_limit_1_feasible"] for k in ("BASE_COST","HIGH_COST")):
        reasons.append("ASSUMED_ROUND_TRIP_COST_EXCEEDS_LOSS_LIMIT")
    raw=count(s["candles_by_adjusted"].get("0",0))
    if raw==0:reasons.append("NO_VERIFIED_RAW_CANDLE_SERIES")
    observed_flow=count(c["source_table_counts"]["money_flow_observations"])
    if observed_flow==0:reasons.append("NO_VALID_MONEY_FLOW_OBSERVATIONS")
    rows={}
    for isin in sorted(dm):
        dd,cc,ee=dm[isin],cm[isin],em[isin]
        local=[]
        if dd.get("technical_features") is None:local.append("TECHNICAL_FEATURES_UNAVAILABLE")
        if cc["execution"]["status"]!="MATCHED_PRICE_EVIDENCE_ONLY":local.append("EXECUTION_PRICE_EVIDENCE_INCOMPLETE")
        if cc["money_flow"]["5"]["status"]!="COMPLETE_OBSERVED_WINDOW_ONLY":local.append("FIVE_SESSION_FLOW_INCOMPLETE")
        if not any(x["status"]=="GEOMETRY_REPLAY_ONLY" for x in ee["horizons"].values()):local.append("ENTRY_GEOMETRY_UNAVAILABLE")
        rows[isin]={"symbol":dd["symbol"],"decision":"NO_TRADE","forecast_status":"UNKNOWN",
            "ranking_eligible":False,"fundamental_score":None,"monthly_profit_probability_percent":None,
            "loss_probability_percent":None,"entry_price":None,"exit_price":None,"local_blockers":local}
    public={"schema_version":"capital.final-decision.1","generated_at":now.isoformat(),
        "status":"RESEARCH_ONLY","decision":"NO_TRADE","forecast_status":"UNKNOWN","ranking_eligible":False,
        "trade_actions_available":False,"strategy_approved":False,"independent_holdout_verified":False,
        "universe":n,"market_asof":dates[0] if aligned else None,"market_asof_aligned":aligned,
        "research_inputs_fresh_for_audit":market_fresh,"source_meta":{k:v for k,v in meta.items() if k!="portfolio"},
        "blocking_reasons":sorted(reasons),"validated_candidates":0,"final_ranking":[],
        "fundamental_reports":reports_count,"fundamental_scoring_eligible":floor,"raw_candle_rows":raw,
        "valid_money_flow_observations":observed_flow,"replay":replay,
        "local_blocker_counts":dict(Counter(z for v in rows.values() for z in v["local_blockers"])),"symbols":rows}
    # Private report is deliberately never copied to market-facing data.
    age=(now-stamp(p["generated_at"])).total_seconds()+p["portfolio_source_age_seconds"]
    require(type(p["portfolio_source_age_seconds"]) in (int,float) and age>=0,"PORTFOLIO_AGE")
    fresh=age<=3600 and p.get("portfolio_source_fresh") is True
    private={"schema_version":"capital.final-decision-private.1","generated_at":now.isoformat(),
        "private_report":True,"decision":"NO_TRADE","portfolio_fresh":fresh,
        "holding_count":count(p["holding_count"]) if fresh and p["holding_count"] is not None else None,
        "replacement_candidates":[],"orders":[],"replacement_eligible_count":0}
    return public,private
def write(path,data):
    raw=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    require(len(raw)<=16*1024*1024,"OUTPUT_BUDGET")
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
def main():
    parser=argparse.ArgumentParser()
    for k in SOURCES:parser.add_argument("--"+k,type=Path,required=True)
    parser.add_argument("--output-dir",type=Path,required=True)
    args=parser.parse_args();out=args.output_dir
    st=out.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o077 and not any(out.iterdir()),"NEW_PRIVATE_OUTPUT")
    data={};hashes={}
    for k in SOURCES:data[k],hashes[k]=read_source(k,getattr(args,k))
    public,private=integrate(data,dt.datetime.now(dt.timezone.utc))
    public["source_sha256"]={k:v for k,v in hashes.items() if k!="portfolio"}
    private["portfolio_source_sha256"]=hashes["portfolio"]
    write(out/"final-decision-private.json",private)
    write(out/"final-decision.json",public)
    print("FINAL_DECISION:",json.dumps({k:v for k,v in public.items() if k not in ("symbols","source_sha256","source_meta","replay")},ensure_ascii=False),flush=True)
    print("FINAL_DECISION_AUDIT: PASS; PUBLICATION_DISABLED; NO_TRADE",flush=True)
if __name__=="__main__":main()
