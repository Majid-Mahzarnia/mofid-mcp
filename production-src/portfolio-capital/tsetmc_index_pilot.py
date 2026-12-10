#!/usr/bin/env python3
"""Bounded TSETMC benchmark evidence pilot. No trading or regime promotion."""
import argparse
import datetime as dt
import json
import math
import os
from pathlib import Path
import re
import ssl
import time
import urllib.error
import urllib.request
import tsetmc_daily_pilot as t
import tsetmc_catalog_pilot as c
import tsetmc_catalog_replay as r

LIST="Index/GetIndexB1LastAll/SelectedIndexes/1"
NAMES={"TEDPIX":"شاخص کل","EQUAL_WEIGHT":"شاخص کل (هم وزن)"}
MAX_REQUESTS=3
MAX_BODY=8*1024*1024
WINDOWS=(1,5,10,20,22,60,90)
def require(ok,why):t.require(ok,why)
def label(v):
    s=t.symbol(v.replace("\u200c"," ") if isinstance(v,str) else v)
    return " ".join(s.split()) if s else None
def catalog(obj):
    rows=obj.get("indexB1") if isinstance(obj,dict) else None
    require(isinstance(rows,list) and 0<len(rows)<=1000 and all(isinstance(x,dict) for x in rows),"INDEX_CATALOG_SCHEMA")
    result={}
    for key,name in NAMES.items():
        matches=[x for x in rows if label(x.get("lVal30"))==name]
        require(len(matches)==1,"INDEX_NAME_NOT_UNIQUE_"+key)
        d=matches[0];code=c.code(d.get("insCode"))
        require(code is not None,"INDEX_CODE_"+key)
        require(sum(c.code(x.get("insCode"))==code for x in rows)==1,"INDEX_CODE_NOT_UNIQUE")
        result[key]={"name":name,"ins_code":code}
    require(len({x["ins_code"] for x in result.values()})==2,"INDEX_CODE_COLLISION")
    return result
def history(obj,code,today):
    rows=obj.get("indexB2") if isinstance(obj,dict) else None
    require(isinstance(rows,list) and 0<len(rows)<=20000,"INDEX_HISTORY_SCHEMA")
    seen=set();out={}
    cutoff=today-dt.timedelta(days=730)
    for x in rows:
        require(isinstance(x,dict) and c.code(x.get("insCode"))==code,"INDEX_HISTORY_IDENTITY")
        day=t.day(x.get("dEven"))
        require(day<=today and day not in seen,"INDEX_HISTORY_DATE")
        seen.add(day)
        value=x.get("xNivInuClMresIbs")
        require(type(value) in (int,float) and math.isfinite(value) and 0<=value<=10**12,"INDEX_LEVEL")
        if cutoff<=day<today:
            require(value>0,"INDEX_WINDOW_NONPOSITIVE")
            out[day.isoformat()]=value
    require(bool(out),"INDEX_WINDOW_EMPTY")
    return out,len(rows)
def describe(values):
    days=sorted(values)
    last=values[days[-1]]
    returns={str(n):100*(last/values[days[-n-1]]-1) if len(days)>n else None for n in WINDOWS}
    means={str(n):sum(values[d] for d in days[-n:])/n if len(days)>=n else None for n in (20,60,90)}
    return {"first_date":days[0],"last_date":days[-1],"observed_dates":len(days),"last_level":last,
        "observed_session_returns_percent":returns,"moving_average_levels":means}
class Client:
    def __init__(self,out):
        self.out=out;self.requests=[];self.last=None
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),t.NoRedirect(),
            urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    def get(self,name,code=None):
        require((name=="index-catalog" and code is None) or (name in NAMES and c.code(code)==code and code is not None),"INDEX_ENDPOINT")
        require(len(self.requests)<MAX_REQUESTS and name not in {x["name"] for x in self.requests},"INDEX_BUDGET")
        endpoint=LIST if code is None else "Index/GetIndexB2History/"+code
        if self.last is not None:time.sleep(max(0,5-(time.monotonic()-self.last)))
        request={"name":name,"endpoint":endpoint,"started_at":dt.datetime.now(dt.timezone.utc).isoformat(),"status":"IN_FLIGHT"}
        self.requests.append(request);self.last=time.monotonic()
        # Persist an attempt before sending a request.
        c.write_new(self.out/(name+"-attempt.json"),json.dumps(request,separators=(",",":")).encode())
        try:
            url=t.BASE+endpoint
            req=urllib.request.Request(url,method="GET",headers={"Accept":"application/json","Accept-Encoding":"identity","User-Agent":"ATLAS-Research-Pilot/1.0"})
            with self.opener.open(req,timeout=25) as res:
                request["http"]=res.status
                require(res.status==200 and res.geturl()==url,"HTTP_OR_REDIRECT")
                require(res.headers.get_content_type() in ("application/json","text/json") and res.headers.get("Content-Encoding","identity").lower()=="identity","CONTENT_TYPE")
                length=res.headers.get("Content-Length")
                if length is not None:require(length.isdecimal() and 0<int(length)<=MAX_BODY,"DECLARED_BODY_LIMIT")
                raw=res.read(MAX_BODY+1)
            require(0<len(raw)<=MAX_BODY,"BODY_LIMIT")
            pin=c.write_new(self.out/(name+".json"),raw)
            obj,h,n=r.read(self.out/(name+".json"))
            require(h==pin and n==len(raw) and isinstance(obj,dict),"INDEX_CAPTURE_REPLAY")
            request.update(status="CAPTURED",sha256=pin,bytes=n)
            print("INDEX_REQUEST:",name,"HTTP",200,"BYTES",n,flush=True)
            return obj
        except urllib.error.HTTPError as ex:
            request.update(http=ex.code,status="HTTP_STOP");ex.close();raise ValueError("HTTP_STOP_"+str(ex.code)) from None
        except Exception:
            request["status"]="SOURCE_REVIEW";raise
def run(out):
    today=dt.datetime.now(t.TEHRAN).date()
    client=Client(out)
    report={"schema_version":"capital.tsetmc-index-pilot.1","status":"SOURCE_REVIEW_REQUIRED",
        "decision":"NO_TRADE","ranking_eligible":False,"official_market_regime_verified":False,
        "official_session_calendar_verified":False,"production_database_writes":0,"request_budget":MAX_REQUESTS}
    try:
        obj=client.get("index-catalog")
        # Show only bounded public catalog labels/codes for diagnostics, even
        # if the expected exact labels are absent.
        raw=obj.get("indexB1")
        if isinstance(raw,list) and len(raw)<=1000:
            report["catalog_labels"]=[{"name":label(x.get("lVal30")),"ins_code":c.code(x.get("insCode"))} for x in raw if isinstance(x,dict) and isinstance(x.get("lVal30"),str) and len(x["lVal30"])<=100]
        mapping=catalog(obj)
        series={};items={}
        for key,d in mapping.items():
            values,n=history(client.get(key,d["ins_code"]),d["ins_code"],today)
            series[key]=values
            items[key]={**d,"source_rows":n,**describe(values)}
        require(dt.datetime.now(t.TEHRAN).date()==today,"SESSION_DATE_CHANGED")
        common=set(series["TEDPIX"])&set(series["EQUAL_WEIGHT"])
        report.update(indices=items,common_dates=len(common),
            dates_only_tedpix=sorted(set(series["TEDPIX"])-common),
            dates_only_equal_weight=sorted(set(series["EQUAL_WEIGHT"])-common),
            latest_dates_match=items["TEDPIX"]["last_date"]==items["EQUAL_WEIGHT"]["last_date"],
            levels=series,status="BENCHMARK_CANDIDATES_ONLY")
    except Exception as exc:
        report["review_reason"]=str(exc) if type(exc) is ValueError and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc)) else type(exc).__name__
    report["generated_at"]=dt.datetime.now(dt.timezone.utc).isoformat()
    report["requests"]=client.requests
    report["limitations"]=["Index identity comes from exact selected-index catalog names; not hard-coded codes.",
        "Observed provider dates do not certify official calendar completeness, point-in-time availability or finality.",
        "Returns are descriptive, not regime rules or investment signals. No current-day levels used."]
    c.write_new(out/"index-pilot.json",json.dumps(report,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode())
    print("INDEX_PILOT:",json.dumps({k:v for k,v in report.items() if k!="levels"},ensure_ascii=False,indent=2),flush=True)
    return 0 if report["status"]=="BENCHMARK_CANDIDATES_ONLY" else 2
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--output",type=Path,required=True);a=p.parse_args()
    require(os.geteuid()==0 and a.output.name=="results","OUTPUT_SCOPE")
    r.private_dir(a.output);require(not any(a.output.iterdir()),"OUTPUT_NOT_EMPTY")
    raise SystemExit(run(a.output))
