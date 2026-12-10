#!/usr/bin/env python3
"""Independent TSETMC historical client-type pilot; no database access or promotion."""
import argparse
from collections import Counter
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import re
import ssl
import stat
import time
import urllib.error
import urllib.request
import tsetmc_daily_pilot as t

SOURCE=Path("/var/lib/portfolio-capital-audit/tsetmc-daily-pilot-Q6ulzg/results")
PINS={"instrument":"fa372b3a5c57f797cb8da6e76630a6623350ea9d413741b80948227caabb06e1",
      "daily-list":"a4fcf3d88e9aeb6dbaaadb11796141d53ae8b558cf01af6aebad18a89798f218",
      "single-day":"6ee6fe55be750c475a7baeee3a67930d9dd50a19dff4b3ecea61b06b53155295"}
FIELDS=tuple(f"{side}_{group}_{field}" for side in ("buy","sell") for group in ("I","N") for field in ("Volume","Value","Count"))
MAX_BODY=8*1024*1024
MAX_ROWS=20000
WINDOWS=(1,5,10,20,30)
def require(ok,reason):
    if not ok:raise ValueError(reason)
def private_dir(p):
    s=p.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o077 and p.resolve()==p,"PRIVATE_DIRECTORY")
def read_pinned(path,pin):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        require(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o077 and 0<s.st_size<=MAX_BODY,"ARCHIVE_FILE")
        raw=f.read(MAX_BODY+1)
    require(len(raw)<=MAX_BODY and hashlib.sha256(raw).hexdigest()==pin,"ARCHIVE_DIGEST")
    return json.loads(raw)
def write_new(path,raw):
    require(0<len(raw)<=MAX_BODY,"OUTPUT_LIMIT")
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
    return hashlib.sha256(raw).hexdigest()
def integer(v):
    require(type(v) in (int,float) and math.isfinite(v) and 0<=v<=10**20,"FLOW_NUMERIC")
    require(type(v) is int or (v.is_integer() and v<=2**53-1),"FLOW_INTEGER_PRECISION")
    return int(v)
def key(r,today,code=t.CODE):
    require(isinstance(r,dict),"FLOW_ROW")
    require(isinstance(code,str) and re.fullmatch(r"[0-9]{1,20}",code) and type(r.get("insCode")) in (str,int) and str(r["insCode"])==code,"INSTRUMENT_CODE_MISMATCH")
    d=t.day(r.get("recDate"));require(d<=today,"FLOW_FUTURE_DATE")
    return d.isoformat()
def record(r,today,code=t.CODE):
    d=key(r,today,code)
    return {"date":d,**{k:integer(r.get(k)) for k in FIELDS}}
def history(obj,today,first,last,code=t.CODE):
    require(isinstance(obj,dict) and isinstance(obj.get("clientType"),list),"FLOW_LIST")
    raw=obj["clientType"];require(0<len(raw)<=MAX_ROWS,"FLOW_ROW_LIMIT")
    seen=set();rows={}
    for r in raw:
        d=key(r,today,code)
        require(d not in seen,"FLOW_DUPLICATE_DATE");seen.add(d)
        if first<=d<=last and d<today.isoformat():rows[d]=record(r,today,code)
    return rows,len(raw)
def comparison(price,flow):
    if flow is None:return {"status":"FLOW_MISSING","metrics":None}
    volume=integer(price["qTotTran5J"]);value=integer(price["qTotCap"])
    buyv=flow["buy_I_Volume"]+flow["buy_N_Volume"];sellv=flow["sell_I_Volume"]+flow["sell_N_Volume"]
    buyval=flow["buy_I_Value"]+flow["buy_N_Value"];sellval=flow["sell_I_Value"]+flow["sell_N_Value"]
    checks={"buy_volume_delta":buyv-volume,"sell_volume_delta":sellv-volume,
        "buy_value_delta":buyval-value,"sell_value_delta":sellval-value}
    if any(checks.values()):return {"status":"AGGREGATE_MISMATCH","deltas":checks,"metrics":None}
    for side in ("buy","sell"):
        for group in ("I","N"):
            v,a,n=(flow[f"{side}_{group}_{x}"] for x in ("Volume","Value","Count"))
            if not ((v==a==n==0) or (v>0 and a>0 and n>0)):
                return {"status":"GROUP_COUNT_VALUE_REVIEW","deltas":checks,"metrics":None}
    b=flow["buy_I_Count"];s=flow["sell_I_Count"]
    bv=flow["buy_I_Value"];sv=flow["sell_I_Value"]
    buy_pc=bv/b if b else None;sell_pc=sv/s if s else None
    return {"status":"EXACT_AGGREGATE_MATCH","deltas":checks,"metrics":{
        "retail_buy_per_capita_source_value":buy_pc,"retail_sell_per_capita_source_value":sell_pc,
        "buyer_power":buy_pc/sell_pc if buy_pc is not None and sell_pc else None,
        "net_retail_money_source_value":bv-sv}}
def windows(dates,items):
    out={}
    for n in WINDOWS:
        days=dates[-n:];good=[items[k]["metrics"] for k in days if items[k]["status"]=="EXACT_AGGREGATE_MATCH"]
        full=len(days)==n and len(good)==n
        powers=[x["buyer_power"] for x in good if x["buyer_power"] is not None]
        out[str(n)]={"scope":"OBSERVED_SYMBOL_TRADING_DATES_NOT_OFFICIAL_CALENDAR",
          "expected":n,"available":len(days),"matched":len(good),
          "status":"COMPLETE_CANDIDATE_WINDOW" if full else "INSUFFICIENT_EVIDENCE",
          "net_retail_money_source_value":sum(x["net_retail_money_source_value"] for x in good) if full else None,
          "buyer_power_observations":len(powers),"mean_daily_buyer_power":sum(powers)/n if full and len(powers)==n else None}
    return out
class Client:
    def __init__(self,out,code=t.CODE):
        require(isinstance(code,str) and re.fullmatch(r"[0-9]{1,20}",code),"INSTRUMENT_CODE_SCOPE")
        self.code=code;self.out=out;self.requests=[];self.last=None
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),t.NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    def get(self,name,day=None):
        require((name=="flow-history" and day is None) or (name=="flow-day" and isinstance(day,str) and dt.date.fromisoformat(day).isoformat()==day),"ENDPOINT_SCOPE")
        require(len(self.requests)<2 and name not in {x["name"] for x in self.requests},"REQUEST_BUDGET")
        endpoint="ClientType/GetClientTypeHistory/"+self.code+("/"+day.replace("-","") if day else "")
        if self.last is not None:time.sleep(max(0,5-(time.monotonic()-self.last)))
        r={"name":name,"endpoint":endpoint,"started_at":dt.datetime.now(dt.timezone.utc).isoformat(),"status":"IN_FLIGHT"}
        self.requests.append(r);self.last=time.monotonic()
        try:
            url=t.BASE+endpoint
            req=urllib.request.Request(url,method="GET",headers={"Accept":"application/json","Accept-Encoding":"identity","User-Agent":"ATLAS-Research-Pilot/1.0"})
            with self.opener.open(req,timeout=25) as res:
                r["http"]=res.status
                require(res.status==200 and res.geturl()==url,"HTTP_OR_REDIRECT")
                require(res.headers.get_content_type() in ("application/json","text/json") and res.headers.get("Content-Encoding","identity").lower()=="identity","CONTENT_TYPE")
                length=res.headers.get("Content-Length")
                if length is not None:require(length.isdecimal() and 0<int(length)<=MAX_BODY,"DECLARED_BODY_LIMIT")
                raw=res.read(MAX_BODY+1)
            require(0<len(raw)<=MAX_BODY,"BODY_LIMIT")
            r["sha256"]=write_new(self.out/(name+".json"),raw);r["bytes"]=len(raw)
            obj=json.loads(raw);require(isinstance(obj,dict),"RESPONSE_OBJECT")
            r["status"]="CAPTURED"
            print("FLOW_REQUEST:",name,"HTTP",r["http"],"BYTES",r["bytes"],flush=True)
            return obj
        except urllib.error.HTTPError as ex:
            r.update(http=ex.code,status="HTTP_STOP");ex.close();raise ValueError("HTTP_STOP_"+str(ex.code)) from None
        except Exception:r["status"]="SOURCE_REVIEW";raise
def run(out):
    today=dt.datetime.now(t.TEHRAN).date()
    report={"schema_version":"capital.tsetmc-flow-pilot.1","status":"SOURCE_REVIEW_REQUIRED","provider":"TSETMC","isin":t.ISIN,
        "decision":"NO_TRADE","ranking_eligible":False,"flow_finality_verified":False,"money_flow_imports":0,
        "production_database_writes":0,"request_budget":2}
    client=Client(out)
    try:
        private_dir(SOURCE.parent);private_dir(SOURCE)
        report["identity"]=t.identity(read_pinned(SOURCE/"instrument.json",PINS["instrument"]))
        prices=t.history(read_pinned(SOURCE/"daily-list.json",PINS["daily-list"]),today)
        # Match the original pilot's actual captured window, not a moving cutoff.
        prices={k:v for k,v in prices.items() if "2026-06-06"<=k<="2026-12-09"}
        traded={k:v for k,v in prices.items() if v["status"]!="NO_TRADES"}
        require(len(prices)==128 and len(traded)==121,"PRICE_ARCHIVE_COUNTS")
        latest=max(traded)
        one=read_pinned(SOURCE/"single-day.json",PINS["single-day"])
        require(t.record(one["closingPriceDaily"],today)==traded[latest],"PRICE_SINGLE_REPLAY")
        obj=client.get("flow-history")
        rows,n=history(obj,today,min(prices),max(prices))
        report["source_rows"]=n;report["window_flow_rows"]=len(rows)
        report["window_price_rows"]=len(prices);report["window_traded_days"]=len(traded)
        require(latest in rows,"LATEST_FLOW_MISSING")
        day=client.get("flow-day",latest)
        require(record(day.get("clientType"),today)==rows[latest],"FLOW_SINGLE_DAY_MISMATCH")
        report["single_day_replay"]={"date":latest,"fields_match":True,"same_provider":True}
        items={k:comparison(v,rows.get(k)) for k,v in sorted(traded.items())}
        report["comparison_counts"]=dict(Counter(v["status"] for v in items.values()))
        report["flow_only_dates"]=sorted(set(rows)-set(prices))
        report["flow_on_no_trade_dates"]=sorted(k for k in rows if k in prices and prices[k]["status"]=="NO_TRADES" and any(rows[k][f] for f in FIELDS))
        report["latest"]={"date":latest,"price_volume":traded[latest]["qTotTran5J"],"price_trade_value":traded[latest]["qTotCap"],"client_type":rows[latest],**items[latest]}
        report["windows"]=windows(sorted(traded),items)
        report["daily_comparisons"]=[{"date":k,**v} for k,v in items.items()]
        require(any(v["status"]=="EXACT_AGGREGATE_MATCH" for v in items.values()),"NO_EXACT_AGGREGATE_MATCH")
        report["status"]="FLOW_CANDIDATES_ONLY"
    except Exception as exc:
        report["review_reason"]=str(exc) if type(exc) is ValueError and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc)) else type(exc).__name__
    report["requests"]=client.requests;report["generated_at"]=dt.datetime.now(dt.timezone.utc).isoformat()
    report["limitations"]=["Third-party endpoint schema references; live responses verified only during this pilot.",
       "All value metrics remain in source units until unit verification. Count semantics are not independently verified.",
       "Exact arithmetic agreement and same-provider endpoint replay do not establish session finality or independent market provenance.",
       "No missing values filled with zeros. No production import, scoring, or trade eligibility.",
       "Two sequential calls are locally spaced; no global provider rate coordination with the existing price scheduler."]
    write_new(out/"tsetmc-flow-pilot.json",json.dumps(report,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode())
    print("TSETMC_FLOW_PILOT:",json.dumps({k:v for k,v in report.items() if k!="daily_comparisons"},ensure_ascii=False,indent=2),flush=True)
    return 0 if report["status"]=="FLOW_CANDIDATES_ONLY" else 2
def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output",type=Path,required=True);a=parser.parse_args()
    require(os.geteuid()==0 and a.output.name=="results","ROOT_OUTPUT")
    private_dir(a.output);require(not any(a.output.iterdir()),"OUTPUT_NOT_EMPTY")
    raise SystemExit(run(a.output))
if __name__=="__main__":main()
