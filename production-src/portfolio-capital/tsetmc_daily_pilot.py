#!/usr/bin/env python3
"""Independent public TSETMC source pilot. No broker authentication or database writes."""
import argparse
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
from zoneinfo import ZoneInfo
from collections import Counter

BASE="https://cdn.tsetmc.com/api/"
CODE="35425587644337450"
ISIN="IRO1MSMI0001"
COMPANY_ISIN="IRO1MSMI0000"
SYMBOL="فملی"
TEHRAN=ZoneInfo("Asia/Tehran")
MAX_BODY=4*1024*1024
MAX_REQUESTS=4
MIN_INTERVAL=5
PRICE_KEYS=("priceFirst","priceMax","priceMin","pClosing","pDrCotVal","priceYesterday","qTotTran5J","zTotTran","qTotCap")
def require(ok,reason):
    if not ok:raise ValueError(reason)
def number(v):
    require(type(v) in (int,float) and math.isfinite(v) and 0<=v<=10**20,"NUMERIC_VALUE")
    return v
def identity_code(v):
    require(type(v) in (str,int) and str(v)==CODE,"INSTRUMENT_CODE_MISMATCH")
def day(v):
    require(type(v) is int and 19000101<=v<=21001231,"DATE_FORMAT")
    return dt.datetime.strptime(str(v),"%Y%m%d").date()
def symbol(v):
    return v.replace("ي","ی").replace("ك","ک").replace("\u200c","").strip() if isinstance(v,str) else None
def identity(data):
    require(isinstance(data,dict),"INSTRUMENT_OBJECT")
    d=data.get("instrumentInfo")
    require(isinstance(d,dict),"INSTRUMENT_INFO")
    identity_code(d.get("insCode"))
    require(d.get("instrumentID")==ISIN and d.get("cIsin")==COMPANY_ISIN and symbol(d.get("lVal18AFC"))==SYMBOL,"IDENTITY_MISMATCH")
    require(d.get("yVal") in ("300",300) and d.get("flow") in (1,"1"),"INSTRUMENT_CLASS")
    return {"ins_code":CODE,"instrument_id":ISIN,"company_isin":COMPANY_ISIN,"symbol":SYMBOL,"identity_contract_match":True}
def record(d,today):
    require(isinstance(d,dict),"DAILY_ROW")
    identity_code(d.get("insCode"))
    date=day(d.get("dEven"))
    require(date<=today,"FUTURE_DATE")
    r={"date":date.isoformat()}
    for k in PRICE_KEYS:r[k]=number(d.get(k))
    trades=r["zTotTran"];volume=r["qTotTran5J"]
    if trades==0 or volume==0:
        require(trades==0 and volume==0,"TRADE_VOLUME_CONFLICT")
        r["status"]="NO_TRADES"
    else:
        o,h,l,c,last=(r[k] for k in PRICE_KEYS[:5])
        require(0<l<=o<=h and l<=last<=h and c>0,"EXECUTED_PRICE_GEOMETRY")
        # Closing price is not necessarily the last traded price. Preserve both.
        r["status"]="TRADED_CLOSING_OUTSIDE_RANGE" if not l<=c<=h else "TRADED"
    return r
def history(data,today):
    require(isinstance(data,dict) and isinstance(data.get("closingPriceDaily"),list),"DAILY_LIST")
    rows=data["closingPriceDaily"]
    require(0<len(rows)<=10000,"DAILY_ROW_LIMIT")
    out={}
    for d in rows:
        r=record(d,today)
        require(r["date"] not in out,"DUPLICATE_DATE")
        out[r["date"]]=r
    return out
def adjustment(data,today):
    require(isinstance(data,dict) and isinstance(data.get("priceAdjust"),list),"ADJUSTMENT_LIST")
    rows=data["priceAdjust"]
    require(len(rows)<=10000,"ADJUSTMENT_LIMIT")
    dates=set();fields=set()
    for r in rows:
        require(isinstance(r,dict),"ADJUSTMENT_ROW")
        identity_code(r.get("insCode"))
        date=day(r.get("dEven"))
        require(date<=today,"FUTURE_ADJUSTMENT")
        dates.add(date.isoformat())
        fields.update(k for k in r if isinstance(k,str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,40}",k))
    return {"records":len(rows),"unique_dates":sorted(dates),"field_names":sorted(fields),"corporate_action_completeness_verified":False}
def write_new(path,raw):
    require(0<len(raw)<=MAX_BODY,"OUTPUT_LIMIT")
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    return hashlib.sha256(raw).hexdigest()
def save(path,data):
    return write_new(path,json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode())
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):return None
class Client:
    def __init__(self,out):
        self.out=out;self.requests=[];self.last=None
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    def get(self,name,endpoint):
        allowed={
            "instrument":"Instrument/GetInstrumentInfo/"+CODE,
            "daily-list":"ClosingPrice/GetClosingPriceDailyList/"+CODE+"/190",
            "adjustments":"ClosingPrice/GetPriceAdjustList/"+CODE,
        }
        require((name in allowed and endpoint==allowed[name]) or (name=="single-day" and re.fullmatch(r"ClosingPrice/GetClosingPriceDaily/"+CODE+r"/[0-9]{8}",endpoint)),"ENDPOINT_SCOPE")
        require(len(self.requests)<MAX_REQUESTS and name not in {x["name"] for x in self.requests},"REQUEST_BUDGET")
        if self.last is not None:time.sleep(max(0,MIN_INTERVAL-(time.monotonic()-self.last)))
        r={"name":name,"endpoint":endpoint,"started_at":dt.datetime.now(dt.timezone.utc).isoformat(),"status":"IN_FLIGHT"}
        self.requests.append(r);self.last=time.monotonic()
        try:
            url=BASE+endpoint
            req=urllib.request.Request(url,method="GET",headers={"Accept":"application/json","Accept-Encoding":"identity","User-Agent":"ATLAS-Research-Pilot/1.0"})
            with self.opener.open(req,timeout=25) as res:
                r["http"]=res.status
                require(res.status==200 and res.geturl()==url,"HTTP_OR_REDIRECT")
                require(res.headers.get_content_type() in ("application/json","text/json"),"NON_JSON_RESPONSE")
                require(res.headers.get("Content-Encoding","identity").lower()=="identity","CONTENT_ENCODING")
                length=res.headers.get("Content-Length")
                if length is not None:require(length.isdecimal() and 0<int(length)<=MAX_BODY,"DECLARED_BODY_LIMIT")
                raw=res.read(MAX_BODY+1)
            require(0<len(raw)<=MAX_BODY,"BODY_LIMIT")
            obj=json.loads(raw)
            require(isinstance(obj,dict),"RESPONSE_OBJECT")
            r["sha256"]=write_new(self.out/(name+".json"),raw);r["bytes"]=len(raw);r["status"]="CAPTURED"
            print("TSETMC_REQUEST:",name,"HTTP",r["http"],"BYTES",r["bytes"],flush=True)
            return obj
        except urllib.error.HTTPError as ex:
            r["http"]=ex.code;r["status"]="HTTP_STOP";ex.close()
            raise ValueError("HTTP_STOP_"+str(ex.code)) from None
        except Exception:
            r["status"]="SOURCE_REVIEW";raise
def run(out):
    now=dt.datetime.now(dt.timezone.utc);today=now.astimezone(TEHRAN).date()
    report={"schema_version":"capital.tsetmc-daily-pilot.1","generated_at":now.isoformat(),
        "status":"SOURCE_REVIEW_REQUIRED","provider":"TSETMC","decision":"NO_TRADE","ranking_eligible":False,
        "raw_basis_verified":False,"daily_raw_imports":0,"database_writes":0,"request_budget":MAX_REQUESTS,
        "identity":None,"daily_history":None,"adjustments":None,"single_day_replay":None}
    c=Client(out)
    try:
        report["identity"]=identity(c.get("instrument","Instrument/GetInstrumentInfo/"+CODE))
        print("TSETMC_IDENTITY: MATCH",ISIN,CODE,flush=True)
        rows=history(c.get("daily-list","ClosingPrice/GetClosingPriceDailyList/"+CODE+"/190"),today)
        cutoff=(today-dt.timedelta(days=190)).isoformat()
        complete={k:v for k,v in rows.items() if cutoff<=k<today.isoformat()}
        traded={k:v for k,v in complete.items() if v["status"]!="NO_TRADES"}
        require(traded,"NO_COMPLETED_TRADING_DAYS")
        dates=sorted(complete);latest=max(traded)
        report["daily_history"]={"returned_rows":len(rows),"completed_in_window":len(complete),"traded_rows":len(traded),
            "first_date":dates[0],"last_date":dates[-1],"status_counts":dict(Counter(v["status"] for v in complete.values())),
            "latest_traded":traded[latest],"today_excluded":today.isoformat() in rows}
        report["adjustments"]=adjustment(c.get("adjustments","ClosingPrice/GetPriceAdjustList/"+CODE),today)
        d=c.get("single-day","ClosingPrice/GetClosingPriceDaily/"+CODE+"/"+latest.replace("-",""))
        single=record(d.get("closingPriceDaily"),today)
        require(single==traded[latest],"DAILY_ENDPOINT_MISMATCH")
        report["single_day_replay"]={"date":latest,"fields_match":True,"same_provider":True}
        report["status"]="INDEPENDENT_PROVIDER_DAILY_CANDIDATES_ONLY"
    except Exception as exc:
        reason=str(exc) if type(exc) is ValueError and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc)) else type(exc).__name__
        report["review_reason"]=reason
    report["requests"]=c.requests
    report["generated_at"]=dt.datetime.now(dt.timezone.utc).isoformat()
    report["limitations"]=["Public endpoint contracts derived from third-party references, live responses tested only by this pilot.",
        "Same-provider daily endpoint agreement is not proof of unadjusted price basis or session finality.",
        "No cross-provider or corporate action reconciliation has been completed.",
        "Closing price and last traded price are retained separately; source volume/value units still require verification."]
    save(out/"tsetmc-daily-pilot.json",report)
    print("TSETMC_DAILY_PILOT:",json.dumps(report,ensure_ascii=False,indent=2),flush=True)
    return 0 if report["status"]=="INDEPENDENT_PROVIDER_DAILY_CANDIDATES_ONLY" else 2
def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output",type=Path,required=True);a=parser.parse_args()
    p=a.output;s=p.lstat()
    require(p.name=="results" and p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==os.geteuid() and not s.st_mode&0o077 and not any(p.iterdir()),"PRIVATE_OUTPUT")
    raise SystemExit(run(p))
if __name__=="__main__":main()
