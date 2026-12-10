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
    check(status in ("UNAVAILABLE","SNAPSHOT_TRANSITION","BLOCKED_REVIEW","CATALOG_STALE","RUNNING_OR_INTERRUPTED","HOLD_REVIEW_REQUIRED","TRANSITION_REVIEW","FLOW_LEDGER_REVIEW","INITIAL_QUEUE_EXHAUSTED","STATE_REVIEW","PENDING","CATALOG_PROOF_REVIEW"))
    out={**safe,"status":status,"generated_at":generated.isoformat(),"expires_at":expires.isoformat()}
    if status in ("UNAVAILABLE","SNAPSHOT_TRANSITION"):return out
    check(count(d["universe"],609)==609 and count(d["mapped"],600)==600 and count(d["missing_mapping"],9)==9)
    p=d["price"]
    price={k:count(p[k],600) for k in ("completed","quarantined","pending","running","blocked")}
    check(sum(price.values())==600 and price["running"]<=1)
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
        check(sum(flow.values())==price["completed"] and flow["completed"]>=3)
        flow["matched_days"]=count(f["matched_days"],600*190)
        check(flow["matched_days"]<=(flow["completed"]+flow["review"])*190)
        flow["network_requests"]=count(f["network_requests"],1200)
        check(flow["network_requests"]==2*(flow["completed"]+flow["review"]-3))
        flow["archive_bytes"]=count(f["archive_bytes"],6*1024**3)
    c=d["catalog"];captured=ts(c["captured_at"]);age=(generated-captured).total_seconds()
    check(age>=0 and count(c["age_seconds"],10**10)==int(age) and type(c["fresh"]) is bool and c["fresh"]==(age<=172800))
    seq=c["refresh_sequence_verified"]
    if seq is not None:count(seq,8)
    hold=d["hold"];check(hold in ("NONE","RUN_OR_INTERRUPTION","EXHAUSTED","REVIEW"))
    return {**out,"universe":609,"mapped":600,"missing_mapping":9,"price":price,"flow":flow,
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

def capital_dashboard():
 import datetime,stat
 unavailable={'schema_version':'capital.dashboard.1','status':'UNAVAILABLE','decision':'NO_TRADE','forecast_status':'UNKNOWN','trade_actions_available':False}
 progress=read_tsetmc_progress()
 unavailable['tsetmc_progress']=progress
 path=Path(os.environ.get('CC_CAPITAL_TEST_SUMMARY','/var/lib/portfolio-capital-public/latest.json')) if TEST else Path('/var/lib/portfolio-capital-public/latest.json')
 try:
  fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
  with os.fdopen(fd,'rb') as f:
   info=os.fstat(f.fileno())
   if not stat.S_ISREG(info.st_mode) or info.st_size>8*1024*1024 or info.st_mode&0o022 or (not TEST and info.st_uid!=0):return unavailable
   raw=f.read(8*1024*1024+1)
  if len(raw)>8*1024*1024:return unavailable
  d=json.loads(raw)
  if d.get('schema_version')!='capital.dashboard.1' or d.get('status')!='RESEARCH_ONLY' or d.get('model_version')!='0.3.0-research' or d.get('decision')!='NO_TRADE' or d.get('trade_actions_available') is not False or d.get('forecast_status')!='UNKNOWN':return unavailable
  stamp=datetime.datetime.fromisoformat(d['generated_at'])
  age=(datetime.datetime.now(datetime.timezone.utc)-stamp).total_seconds()
  if not 0<=age<=3600:return {**unavailable,'status':'STALE'}
  if not isinstance(d.get('rows'),list) or not 1<=len(d['rows'])<=10000:return unavailable
  d['final_decision']=read_final_decision()
  d['tsetmc_progress']=progress
  return d
 except (OSError,ValueError,TypeError,KeyError,AttributeError):return unavailable
