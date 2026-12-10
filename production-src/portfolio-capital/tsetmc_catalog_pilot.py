#!/usr/bin/env python3
"""One-shot bulk instrument mapping discovery; no promotion or market database changes."""
import argparse
from collections import Counter,defaultdict
from contextlib import closing
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
import stat
import time
import urllib.error
import urllib.parse
import urllib.request
import tsetmc_daily_pilot as t

DB=Path("/home/mofid-agent/database/market.db")
MAX_BODY=16*1024*1024
MAX_ROWS=20000
MAX_REQUESTS=3
PARAMS={"market":0,"industrialGroup":"","showTraded":"false","withBestLimits":"false","hEven":0,"RefID":0}
PARAMS.update({f"paperTypes[{i}]":i+1 for i in range(9)})
WATCH="ClosingPrice/GetMarketWatch?"+urllib.parse.urlencode(PARAMS)
SAMPLES=("فولاد","وبملت")
def require(ok,reason):
    if not ok:raise ValueError(reason)
def isin(v):
    return v if isinstance(v,str) and re.fullmatch(r"[A-Z0-9]{12}",v) else None
def code(v):
    return str(v) if type(v) in (str,int) and re.fullmatch(r"[0-9]{1,20}",str(v)) else None
def symbol(v):
    s=t.symbol(v)
    return s if s and len(s)<=60 and not any(ord(c)<32 for c in s) else None
def load_universe(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        rows=db.execute("SELECT isin,symbol FROM market_universe WHERE asset_group='EQUITY' AND substr(isin,-1)='1' ORDER BY isin LIMIT 10001").fetchall()
    require(0<len(rows)<=10000 and len({x[0] for x in rows})==len(rows),"UNIVERSE")
    require(all(isin(i) and symbol(s) for i,s in rows),"UNIVERSE_IDENTITY")
    return rows
def parse_watch(obj):
    require(isinstance(obj,dict) and isinstance(obj.get("marketwatch"),list),"MARKETWATCH_SCHEMA")
    rows=obj["marketwatch"];require(0<len(rows)<=MAX_ROWS,"MARKETWATCH_ROWS")
    byid=defaultdict(set);byname=defaultdict(set);code_identity=defaultdict(set)
    field_counts=Counter();invalid=Counter();fields=set()
    for r in rows:
        require(isinstance(r,dict),"WATCH_ROW")
        fields.update(k for k in r if isinstance(k,str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,40}",k))
        c=code(r.get("insCode"));i=isin(r.get("instrumentID"));s=symbol(r.get("lVal18AFC"))
        for k,v in (("insCode",c),("instrumentID",i),("lVal18AFC",s)):
            if v is not None:field_counts[k]+=1
        if not c:invalid["INVALID_CODE"]+=1;continue
        if not s:invalid["MISSING_SYMBOL"]+=1
        if i:
            byid[i].add((c,s))
            code_identity[c].add(i)
        if s:byname[s].add((c,i))
    return byid,byname,code_identity,{"source_rows":len(rows),"field_presence":dict(field_counts),"field_names":sorted(fields),"invalid_counts":dict(invalid)}
def map_universe(universe,obj):
    byid,byname,code_identity,meta=parse_watch(obj)
    result=[]
    for i,raw_name in universe:
        s=symbol(raw_name)
        exact=byid.get(i,set())
        candidates=byname.get(s,set())
        status="NOT_FOUND";c=None
        if exact:
            if len(exact)==1:
                k,name=next(iter(exact))
                if name==s and code_identity[k]=={i}:status="BULK_ID_AND_SYMBOL_CANDIDATE";c=k
                else:status="BULK_IDENTITY_CONFLICT"
            else:status="BULK_IDENTITY_CONFLICT"
        elif candidates:
            codes={k for k,_ in candidates}
            if len(codes)==1 and all(j in (None,i) for _,j in candidates):
                status="SYMBOL_ONLY_CANDIDATE";c=next(iter(codes))
            else:status="SYMBOL_AMBIGUOUS_OR_CONFLICT"
        result.append({"isin":i,"symbol":raw_name,"status":status,"ins_code":c,"verified":False})
    mapped=Counter(r["ins_code"] for r in result if r["ins_code"] is not None)
    for r in result:
        if r["ins_code"] is not None and mapped[r["ins_code"]]>1:
            r.update(status="LOCAL_MAPPING_COLLISION",ins_code=None)
    return result,meta
def confirm(obj,row):
    d=obj.get("instrumentInfo") if isinstance(obj,dict) else None
    if not isinstance(d,dict):return "INFO_SCHEMA_REVIEW"
    if code(d.get("insCode"))!=row["ins_code"] or isin(d.get("instrumentID"))!=row["isin"] or symbol(d.get("lVal18AFC"))!=symbol(row["symbol"]):
        return "INFO_IDENTITY_CONFLICT"
    if d.get("yVal") not in (300,"300") or d.get("flow") not in (1,2,4,"1","2","4"):
        return "INFO_CLASS_REVIEW"
    return "EXACT_INFO_IDENTITY_MATCH"
def write_new(path,raw):
    require(0<len(raw)<=MAX_BODY,"OUTPUT_LIMIT")
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    return hashlib.sha256(raw).hexdigest()
class Client:
    def __init__(self,out):
        self.out=out;self.requests=[];self.last=None
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),t.NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    def get(self,name,endpoint):
        require((name=="marketwatch" and endpoint==WATCH) or (name in ("sample-1","sample-2") and re.fullmatch(r"Instrument/GetInstrumentInfo/[0-9]{1,20}",endpoint)),"ENDPOINT_SCOPE")
        require(len(self.requests)<MAX_REQUESTS and name not in {x["name"] for x in self.requests},"REQUEST_BUDGET")
        if self.last is not None:time.sleep(max(0,5-(time.monotonic()-self.last)))
        r={"name":name,"endpoint":endpoint,"started_at":dt.datetime.now(dt.timezone.utc).isoformat(),"status":"IN_FLIGHT"}
        self.requests.append(r);self.last=time.monotonic()
        try:
            url=t.BASE+endpoint
            req=urllib.request.Request(url,method="GET",headers={"Accept":"application/json","Accept-Encoding":"identity","User-Agent":"ATLAS-Research-Pilot/1.0"})
            with self.opener.open(req,timeout=30) as res:
                r["http"]=res.status
                require(res.status==200 and res.geturl()==url,"HTTP_OR_REDIRECT")
                require(res.headers.get_content_type() in ("application/json","text/json") and res.headers.get("Content-Encoding","identity").lower()=="identity","CONTENT_TYPE")
                length=res.headers.get("Content-Length")
                if length is not None:require(length.isdecimal() and 0<int(length)<=MAX_BODY,"DECLARED_BODY_LIMIT")
                raw=res.read(MAX_BODY+1)
            require(0<len(raw)<=MAX_BODY,"BODY_LIMIT")
            obj=json.loads(raw);require(isinstance(obj,dict),"RESPONSE_OBJECT")
            r.update(status="CAPTURED",sha256=write_new(self.out/(name+".json"),raw),bytes=len(raw))
            print("CATALOG_REQUEST:",name,"HTTP",r["http"],"BYTES",r["bytes"],flush=True)
            return obj
        except urllib.error.HTTPError as ex:
            r.update(http=ex.code,status="HTTP_STOP");ex.close();raise ValueError("HTTP_STOP_"+str(ex.code)) from None
        except Exception:r["status"]="SOURCE_REVIEW";raise
def run(out):
    c=Client(out)
    result={"schema_version":"capital.tsetmc-catalog-pilot.1","status":"SOURCE_REVIEW_REQUIRED","provider":"TSETMC","decision":"NO_TRADE",
       "ranking_eligible":False,"raw_basis_verified":False,"database_writes":0,"daily_raw_imports":0,
       "request_budget":MAX_REQUESTS,"universe_count":0,"candidate_counts":{},"sample_checks":[],"mapping_rows":[]}
    try:
        universe=load_universe(DB);result["universe_count"]=len(universe)
        result["universe_sha256"]=hashlib.sha256(json.dumps(universe,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
        rows,meta=map_universe(universe,c.get("marketwatch",WATCH))
        result["marketwatch"]=meta;result["mapping_rows"]=rows
        result["candidate_counts"]=dict(Counter(r["status"] for r in rows))
        f=[r for r in rows if r["isin"]==t.ISIN]
        require(len(f)==1,"CONTROL_SYMBOL_MISSING")
        result["known_fmli_control"]={"status":f[0]["status"],"code_matches_prior_info":f[0]["ins_code"]==t.CODE}
        if f[0]["ins_code"] is not None:require(f[0]["ins_code"]==t.CODE,"CONTROL_CODE_CONFLICT")
        for idx,name in enumerate(SAMPLES,1):
            choices=[r for r in rows if symbol(r["symbol"])==name and r["ins_code"] is not None]
            if len(choices)!=1:
                result["sample_checks"].append({"symbol":name,"status":"NO_UNIQUE_CANDIDATE"});continue
            row=choices[0];info=c.get("sample-"+str(idx),"Instrument/GetInstrumentInfo/"+row["ins_code"])
            verdict=confirm(info,row)
            result["sample_checks"].append({"symbol":name,"isin":row["isin"],"ins_code":row["ins_code"],"status":verdict})
            if verdict!="EXACT_INFO_IDENTITY_MATCH":require(False,"SAMPLE_IDENTITY_REVIEW")
        result["status"]="CATALOG_CANDIDATES_ONLY"
    except Exception as exc:
        result["review_reason"]=str(exc) if type(exc) is ValueError and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc)) else type(exc).__name__
    result["requests"]=c.requests;result["generated_at"]=dt.datetime.now(dt.timezone.utc).isoformat()
    result["limitations"]=["Bulk marketwatch may omit inactive symbols and may omit instrumentID; missing is not zero or delisting evidence.",
       "Even exact bulk identity candidates remain unverified mapping rows. Sample info checks do not authorize any other symbol.",
       "No production import, scheduler or automated trading."]
    write_new(out/"tsetmc-catalog-pilot.json",json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode())
    print("TSETMC_CATALOG:",json.dumps({k:v for k,v in result.items() if k!="mapping_rows"},ensure_ascii=False,indent=2),flush=True)
    return 0 if result["status"]=="CATALOG_CANDIDATES_ONLY" else 2
def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output",type=Path,required=True);a=parser.parse_args()
    p=a.output;s=p.lstat()
    require(os.geteuid()==0 and p.name=="results" and p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o077 and not any(p.iterdir()),"PRIVATE_OUTPUT")
    raise SystemExit(run(p))
if __name__=="__main__":main()
