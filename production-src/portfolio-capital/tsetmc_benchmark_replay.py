#!/usr/bin/env python3
"""Offline benchmark comparisons on unchanged, archived fixed-rule blocks."""
import argparse
from collections import Counter
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import pwd
import stat
import statistics as st
import tsetmc_index_pilot as i
import tsetmc_daily_pilot as t

BASE=Path("/var/lib/portfolio-capital-audit")
INDEX=BASE/"tsetmc-index-pilot-zx5vd9/results"
REPLAY=BASE/"portfolio-replay-MROfGL/results/portfolio-replay.json"
PINS={"index-catalog":"e708e446ef5a22d80bd0b505ae833ff4599536fa8018898d9b5fc55bdbfdc72e",
 "TEDPIX":"9b03d77cea021afed1d3c51bd3dfb53a69a81f7dabc7b501ec9e4584b1ba0263",
 "EQUAL_WEIGHT":"432e026c7884151421f36269c8e4972a7d8a885a481cb5ff4fdac89e83456343"}
HORIZONS={"5":(28,9,10),"10":(15,5,6),"15":(11,4,4),"20":(8,3,3),"22":(7,3,3)}
COSTS=("BASE_COST","HIGH_COST")
SPLITS=("initial_history","walk_forward_development","frozen_final_segment")
def require(ok,why):
    if not ok:raise ValueError(why)
def finite(v):return type(v) in (int,float) and math.isfinite(v)
def read(path,uid,limit):
    parent=path.parent.lstat()
    require(stat.S_ISDIR(parent.st_mode) and parent.st_uid==uid and not parent.st_mode&0o077 and path.parent.resolve()==path.parent,"PRIVATE_SOURCE_DIRECTORY")
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        require(stat.S_ISREG(s.st_mode) and s.st_uid==uid and not s.st_mode&0o077 and 0<s.st_size<=limit,"PRIVATE_SOURCE_FILE")
        raw=f.read(limit+1)
    require(len(raw)==s.st_size and len(raw)<=limit,"SOURCE_SIZE")
    return json.loads(raw),hashlib.sha256(raw).hexdigest(),len(raw)
def load_indices():
    report,sha,_=read(INDEX/"index-pilot.json",0,8*1024**2)
    require(report["schema_version"]=="capital.tsetmc-index-pilot.1" and report["status"]=="BENCHMARK_CANDIDATES_ONLY" and report["decision"]=="NO_TRADE" and report["ranking_eligible"] is False,"INDEX_REPORT")
    capture=dt.datetime.fromisoformat(report["generated_at"])
    require(capture.tzinfo is not None and capture<=dt.datetime.now(dt.timezone.utc),"INDEX_CAPTURE_TIME")
    today=capture.astimezone(t.TEHRAN).date()
    require(today==dt.date(2026,12,11),"INDEX_CAPTURE_DATE")
    requests=report["requests"];require(len(requests)==3,"INDEX_REQUESTS")
    objects={}
    for name,q in zip(PINS,requests):
        obj,h,n=read(INDEX/(name+".json"),0,8*1024**2)
        require(q["name"]==name and q["http"]==200 and q["status"]=="CAPTURED" and h==PINS[name]==q["sha256"] and n==q["bytes"],"INDEX_HASH")
        objects[name]=obj
    mapping=i.catalog(objects["index-catalog"])
    require(mapping["TEDPIX"]["ins_code"]=="32097828799138957" and mapping["EQUAL_WEIGHT"]["ins_code"]=="67130298613737946","INDEX_IDENTITY")
    series={}
    for name,m in mapping.items():
        values,n=i.history(objects[name],m["ins_code"],today)
        require(values==report["levels"][name] and {**m,"source_rows":n,**i.describe(values)}==report["indices"][name],"INDEX_REPLAY")
        series[name]=values
    require(len(series["TEDPIX"])==481 and set(series["TEDPIX"])==set(series["EQUAL_WEIGHT"]) and min(series["TEDPIX"])=="2024-12-11" and max(series["TEDPIX"])=="2026-12-09","INDEX_DATES")
    return series,sha
def proxy(series,signal,entry,exit,h):
    if any(k not in series for k in (signal,entry,exit)):
        return {"status":"MISSING_BENCHMARK_DATE","signal_close":None,"entry_close":None}
    cal=sorted(series);a,b,c=(cal.index(k) for k in (signal,entry,exit))
    require(a<b<=c and h>=1,"BLOCK_DATE_ORDER")
    if b!=a+1 or c-a!=h:
        return {"status":"SESSION_SCOPE_MISMATCH","signal_close":None,"entry_close":None}
    return {"status":"DATE_SCOPE_MATCHED","signal_close":100*(series[exit]/series[signal]-1),"entry_close":100*(series[exit]/series[entry]-1)}
def compound(values):
    if not values or any(x is None for x in values):return None
    require(all(finite(x) and x>=-100 for x in values),"RETURN_RANGE")
    return round(100*(math.prod(1+x/100 for x in values)-1),6)
def avg(values):return round(st.fmean(values),6) if values else None
def summarize(rows,name,cost,field):
    v=[(x["strategy"][cost],x["benchmarks"][name][field]) for x in rows]
    valid=[(a,b) for a,b in v if a is not None and b is not None]
    a=compound([a for a,b in v]);b=compound([b for a,b in v])
    return {"blocks":len(v),"matched_resolved_blocks":len(valid),"unresolved_blocks":len(v)-len(valid),
        "strategy_mean_on_matched_percent":avg([a for a,b in valid]),"benchmark_mean_on_matched_percent":avg([b for a,b in valid]),
        "mean_excess_on_matched_percentage_points":avg([a-b for a,b in valid]),"outperformed_blocks":sum(a>b for a,b in valid),
        "strategy_compound_percent":a,"benchmark_compound_percent":b,
        "paired_compound_excess_percentage_points":round(a-b,6) if a is not None and b is not None else None}
def evaluate(d,series):
    require(d["schema_version"]=="capital.portfolio-replay.1" and d["status"]=="RESEARCH_ONLY" and d["decision"]=="NO_TRADE" and d["ranking_eligible"] is False and d["independent_holdout_verified"] is False and d["execution_verified"] is False,"REPLAY_CONTRACT")
    scope=d["scope"]
    require(scope["source_fingerprint"]=="4f7e319c95063f4921b1fbc1c797d8957123b5365d63d631a194abed7c449fb1" and scope["universe"]==609 and scope["source_rows"]==227052 and scope["calendar_dates"]==426 and scope["last_date"]=="2026-12-09","REPLAY_SCOPE")
    require(set(d["horizons"])==set(HORIZONS) and set(d["cost_scenarios"])==set(COSTS),"REPLAY_HORIZONS")
    result={}
    for h,parts in HORIZONS.items():
        v=d["horizons"][h];blocks=v["observations"]
        require(tuple(v[k] for k in ("initial_history_blocks","development_blocks","final_blocks"))==parts and v["blocks"]==len(blocks)==sum(parts),"REPLAY_BLOCK_COUNTS")
        rows=[];prev=None
        for block in blocks:
            dates=[block[k] for k in ("signal_date","entry_date","exit_date")]
            require(all(dt.date.fromisoformat(k).isoformat()==k for k in dates),"REPLAY_DATE")
            signal,entry,exit=dates
            require(signal<entry<=exit and (prev is None or prev<signal),"REPLAY_ORDER");prev=exit
            strategies={}
            for cost in COSTS:
                value=block["scenarios"][cost]["fixed_rule"];x=value["terminal_return_percent"]
                require((x is None and value["status"]=="UNRESOLVED_OUTCOME") or (finite(x) and x>=-100 and value["status"] in ("COMPLETE_ADJUSTED_PROXY","NO_SELECTION_CASH_PROXY")),"REPLAY_OUTCOME")
                strategies[cost]=x
            bench={k:proxy(s,signal,entry,exit,int(h)) for k,s in series.items()}
            bench["CASH"]={"status":"CASH_PROXY","signal_close":0.0,"entry_close":0.0}
            rows.append({"signal_date":signal,"entry_date":entry,"exit_date":exit,"strategy":strategies,"benchmarks":bench})
        splits={};start=0
        for label,n in zip(SPLITS,parts):
            subset=rows[start:start+n];start+=n;summaries={}
            for cost in COSTS:
                require(sum(x["strategy"][cost] is not None for x in subset)==v["splits"][label]["costs"][cost]["fixed_rule"]["resolved_blocks"],"REPLAY_RESOLVED_COUNTS")
                summaries[cost]={k:{field:summarize(subset,k,cost,field) for field in ("signal_close","entry_close")} for k in ("TEDPIX","EQUAL_WEIGHT","CASH")}
            splits[label]={"blocks":n,"benchmark_date_status":{k:dict(Counter(x["benchmarks"][k]["status"] for x in subset)) for k in series},"costs":summaries}
        result[h]={"splits":splits,"observations":rows,"sample_floor_met":v["sample_floor_met"]}
    return result
def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output",type=Path,required=True);a=parser.parse_args()
    require(os.geteuid()==0 and a.output.name=="benchmark-replay.json","OUTPUT_SCOPE")
    series,ih=load_indices()
    replay,rh,_=read(REPLAY,pwd.getpwnam("mofid-agent").pw_uid,32*1024**2)
    results=evaluate(replay,series)
    report={"schema_version":"capital.benchmark-replay.1","status":"RESEARCH_ONLY","generated_at":dt.datetime.now(dt.timezone.utc).isoformat(),
        "decision":"NO_TRADE","ranking_eligible":False,"official_market_regime_verified":False,"official_calendar_verified":False,
        "execution_verified":False,"independent_holdout_verified":False,"public_requests":0,"production_database_writes":0,
        "source_sha256":{"index_report":ih,"portfolio_replay":rh},"horizons":results,
        "limitations":["Original fixed rule; no fitting or new independent holdout.","Gross index close-to-close proxies versus strategy next-open/exit-close with assumed costs; not identical execution intervals.",
        "Missing dates or mismatch in index session counts yield unresolved index comparison. No imputation.",
        "Matched means may be selection-biased; compound excess requires all paired outcomes resolved. Cash proxy has zero interest.",
        "Observed provider dates do not certify official calendar completeness or regime."]}
    raw=json.dumps(report,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    require(len(raw)<=8*1024**2,"OUTPUT_SIZE")
    fd=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as file:file.write(raw);file.flush();os.fsync(file.fileno())
    for h,v in results.items():
        print("BENCHMARK_FINAL:",h,json.dumps(v["splits"]["frozen_final_segment"],ensure_ascii=False),flush=True)
    print("BENCHMARK_REPLAY: PASS; RESEARCH_ONLY; NO_TRADE",flush=True)
if __name__=="__main__":main()
