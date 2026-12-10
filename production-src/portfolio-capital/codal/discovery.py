#!/usr/bin/env python3
"""Bounded public Codal discovery pilot. No financial statement inference.

Candidate endpoint contracts are based on the public website's undocumented
search interface, not a guaranteed official API. Live verification is required.
No credentials, browser cookies, proxy, redirects, retries, or CAPTCHA handling.
"""
import argparse
from collections import Counter
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
import time
import unicodedata
import urllib.parse as up
import urllib.request as ur
import urllib.error as ue
from contextlib import closing
from zoneinfo import ZoneInfo

VERSION="0.1.0-discovery"
HOST="search.codal.ir"
BASE="https://"+HOST+"/api/search/"
DB=Path("/home/mofid-agent/database/market.db")
MAX_BYTES=16*1024*1024
MAX_REQUESTS=6
MIN_INTERVAL=5.0
TIMEOUT=25
ISIN=re.compile(r"[A-Z0-9]{12}\Z")
KEY=re.compile(r"[A-Za-z][A-Za-z0-9_]{0,79}\Z")
SAMPLES=("فولاد","وبملت","شپنا","فملی")
def norm(s):
    if not isinstance(s,str):return ""
    return unicodedata.normalize("NFKC",s).replace("ي","ی").replace("ك","ک").replace("\u200c","").replace(" ","").strip()
class Stop(Exception):pass
class NoRedirect(ur.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):return None
class Client:
    def __init__(self):
        self.http=ur.build_opener(ur.ProxyHandler({}),NoRedirect(),ur.HTTPSHandler(context=ssl.create_default_context()))
        self.count=0;self.last=None
    def get(self,path,params=None):
        if path not in ("v1/companies","v1/IndustryGroup","v1/categories","v2/q"):raise Stop("ENDPOINT_NOT_ALLOWED")
        if self.count>=MAX_REQUESTS:raise Stop("REQUEST_BUDGET")
        if self.last is not None:
            delay=MIN_INTERVAL-(time.monotonic()-self.last)
            if delay>0:time.sleep(delay)
        self.count+=1
        self.last=time.monotonic()
        url=BASE+path+("?"+up.urlencode(params) if params else "")
        req=ur.Request(url,headers={"Accept":"application/json","User-Agent":"ATLAS-Codal-Research/0.1","Accept-Encoding":"identity"})
        try:
            with self.http.open(req,timeout=TIMEOUT) as r:
                if r.status!=200 or up.urlsplit(r.geturl()).hostname!=HOST:raise Stop("UNEXPECTED_HTTP_RESPONSE")
                if "json" not in r.headers.get("Content-Type","").lower():raise Stop("NON_JSON_RESPONSE")
                raw=r.read(MAX_BYTES+1)
        except ue.HTTPError as e:raise Stop("HTTP_"+str(e.code)) from None
        except (ue.URLError,TimeoutError,OSError) as e:raise Stop("NETWORK_"+type(e).__name__) from None
        if len(raw)>MAX_BYTES:raise Stop("RESPONSE_SIZE_LIMIT")
        try:d=json.loads(raw)
        except (ValueError,RecursionError):raise Stop("INVALID_JSON") from None
        return d,hashlib.sha256(raw).hexdigest(),len(raw)

def market_universe(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        rows=db.execute("""SELECT u.isin,u.symbol,u.company,u.asset_group,i.sector FROM market_universe u
             LEFT JOIN instruments i ON i.isin=u.isin ORDER BY u.isin LIMIT 10001""").fetchall()
    if not 1<=len(rows)<=10000 or any(not ISIN.fullmatch(r[0]) for r in rows):raise Stop("INVALID_UNIVERSE")
    return rows

def safe_scalar(v):
    if type(v) in (str,int,bool):return v[:300] if isinstance(v,str) else v
    return None

def inventory(d):
    # Discovery only: do not infer official field semantics from guessed names.
    root_keys=sorted(k for k in d if isinstance(k,str) and KEY.fullmatch(k)) if isinstance(d,dict) else []
    arrays=[("root",d)] if isinstance(d,list) else [(k,v) for k,v in d.items() if isinstance(k,str) and KEY.fullmatch(k) and isinstance(v,list)] if isinstance(d,dict) else []
    out={}
    for name,rows in arrays:
        keys=Counter()
        for row in rows:
            if isinstance(row,dict):keys.update(k for k in row if isinstance(k,str) and KEY.fullmatch(k))
        out[name]={"count":len(rows),"fields":dict(sorted(keys.items()))}
    return {"root_type":type(d).__name__,"root_keys":root_keys,"arrays":out}

def report_link(value):
    if not isinstance(value,str) or not value:return None
    if any(ord(x)<32 for x in value) or "\\" in value:return None
    try:p=up.urlsplit(up.urljoin("https://www.codal.ir/",value))
    except ValueError:return None
    if p.scheme!="https" or p.netloc not in ("www.codal.ir","codal.ir") or p.fragment:return None
    if p.path not in ("/Reports/Decision.aspx","/Reports/Attachment.aspx","/Reports/Attachment_Partial.aspx"):return None
    return p.geturl()

def letters(d,symbol):
    if not isinstance(d,dict) or not isinstance(d.get("Letters"),list):raise Stop("SEARCH_SCHEMA_UNKNOWN")
    rows=d["Letters"]
    if len(rows)>200:raise Stop("PAGE_SIZE_UNEXPECTED")
    items=[];seen=set();rejected=Counter()
    for x in rows:
        if not isinstance(x,dict):rejected["INVALID_RECORD"]+=1;continue
        if norm(x.get("Symbol"))!=norm(symbol):rejected["SYMBOL_MISMATCH"]+=1;continue
        trace=x.get("TracingNo")
        if type(trace) not in (str,int) or not re.fullmatch(r"[0-9]{1,20}",str(trace)):
            rejected["INVALID_TRACING_NUMBER"]+=1;continue
        if str(trace) in seen:rejected["DUPLICATE_TRACING_NUMBER"]+=1;continue
        seen.add(str(trace))
        # Raw source labels; neither audit status nor fiscal period is inferred.
        items.append({"tracing_no":str(trace),"symbol":safe_scalar(x.get("Symbol")),
            "company_name":safe_scalar(x.get("CompanyName")),"title":safe_scalar(x.get("Title")),
            "letter_code":safe_scalar(x.get("LetterCode")),"publish_date_source":safe_scalar(x.get("PublishDateTime")),
            "sent_date_source":safe_scalar(x.get("SentDateTime")),"report_url":report_link(x.get("Url")),
            "issuer_identity_verified":False,"financial_period_verified":False,"audit_status_verified":False,
            "restatement_chain_verified":False})
    return {"returned_rows":len(rows),"exact_symbol_candidate_count":len(items),"rejected":dict(rejected),
        "total_source":safe_scalar(d.get("Total")),"page_source":safe_scalar(d.get("Page")),"letters":items,
        "complete_history":False}

def write_new(path,data):
    if path.exists() or path.is_symlink():raise Stop("OUTPUT_EXISTS")
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"w",encoding="utf-8") as f:
        json.dump(data,f,ensure_ascii=False,allow_nan=False,separators=(",",":"));f.flush();os.fsync(f.fileno())

def run(rows,out,client):
    report={"schema_version":"capital.codal.discovery.1","version":VERSION,
        "generated_at":dt.datetime.now(dt.timezone.utc).isoformat(),"universe":len(rows),
        "status":"DISCOVERY_ONLY","decision":"NO_TRADE","trade_actions_available":False,
        "requests":[],"samples":[],"official_issuer_mapping_verified":False,"financial_statement_values_verified":False,
        "complete_six_month_coverage":False,"codal_statements_collected":False}
    # Two catalog probes plus four exact-symbol samples. No mass scraping.
    tasks=[("v1/companies",None,None),("v1/IndustryGroup",None,None)]
    for symbol in SAMPLES:
        matches=[r for r in rows if norm(r[1])==norm(symbol) and r[3]=="EQUITY" and r[0].endswith("1")]
        if len(matches)==1:
            tasks.append(("v2/q",{"Symbol":symbol,"PageNumber":1,"LetterType":6,"search":"true"},matches[0]))
        else:
            report["samples"].append({"symbol":symbol,"status":"UNIVERSE_IDENTITY_REVIEW","match_count":len(matches)})
    for path,params,match in tasks:
        try:
            data,digest,size=client.get(path,params)
            record={"endpoint":path,"symbol":match[1] if match else None,"status":"RESPONSE_RECEIVED",
                "http_body_sha256":digest,"bytes":size,"schema":inventory(data)}
            # Store source response locally for manual schema verification.
            # No raw response is printed or placed in repository.
            raw_name="response-%02d.json"%client.count
            write_new(out/raw_name,data);record["local_response"]=raw_name
            report["requests"].append(record)
            if match:
                result=letters(data,match[1])
                report["samples"].append({"isin":match[0],"symbol":match[1],"status":"EXACT_SYMBOL_CANDIDATES_ONLY",**result})
            print("CODAL_PROBE:",path,match[1] if match else "-",size,"bytes",flush=True)
        except Stop as e:
            report["status"]="STOPPED_INCOMPLETE";report["stop_reason"]=str(e)
            print("CODAL_PROBE_STOP:",str(e),flush=True)
            break
    report["request_count"]=client.count
    write_new(out/"codal-discovery.json",report)
    print(json.dumps({**report,"samples":[{**s,"letters":s.get("letters",[])[:3]} for s in report["samples"]]},ensure_ascii=False,allow_nan=False))
    print("CODAL_DISCOVERY:",report["status"])
    return 0 if report["status"]=="DISCOVERY_ONLY" else 2

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--db",type=Path,default=DB)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--export-universe",type=Path)
    mode.add_argument("--universe",type=Path)
    p.add_argument("--output-dir",type=Path)
    a=p.parse_args()
    if a.export_universe:
        rows=market_universe(a.db)
        # Only the public identity fields needed by the fixed sample query.
        write_new(a.export_universe,{"universe":len(rows),"rows":[[r[0],r[1],None,r[3],None] for r in rows]})
        print("PUBLIC_UNIVERSE_EXPORT:",len(rows))
        return 0
    if not a.output_dir or not a.output_dir.is_dir() or a.output_dir.is_symlink() or any(a.output_dir.iterdir()):p.error("Use a new empty isolated output directory")
    if a.universe.stat().st_size>4*1024*1024:p.error("Universe input too large")
    d=json.loads(a.universe.read_text())
    rows=d["rows"]
    if not isinstance(rows,list) or not 1<=len(rows)<=10000 or len(rows)!=d["universe"] or any(not isinstance(r,list) or len(r)!=5 or not isinstance(r[0],str) or not ISIN.fullmatch(r[0]) or not isinstance(r[1],str) or not isinstance(r[3],str) for r in rows):
        p.error("Invalid public universe")
    return run(rows,a.output_dir,Client())
if __name__=="__main__":raise SystemExit(main())
