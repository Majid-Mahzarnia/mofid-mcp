#!/usr/bin/env python3
"""Codal statement pilot: exact-title candidate selection, raw HTML and cell evidence.
No JavaScript execution, no accounting metric inference, no trading inputs.
"""
import argparse
import calendar
import datetime as dt
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import ssl
import time
import urllib.parse as up
import urllib.request as ur
import urllib.error as ue
from collections import Counter
from zoneinfo import ZoneInfo
import discovery as d

VERSION="0.2.1-statement-pilot"
TEHRAN=ZoneInfo("Asia/Tehran")
# Title eligibility follows the current and preceding verified Solar Hijri years.
DIGITS=str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩","01234567890123456789")
MAX_BYTES=16*1024*1024
MAX_CELLS=60000
MAX_REQUESTS=8 # Includes at most one validated redirect per report
MIN_INTERVAL=5
TITLE=re.compile(r"اطلاعات و صورت های مالی(?: میان دوره ای| میاندوره ای| سالانه)?(?: (?P<consolidated>تلفیقی))? دوره (?P<months>3|6|9|12) ماهه منتهی به (?P<end>\d{4}/\d{2}/\d{2}) \((?P<audit>حسابرسی شده|حسابرسی نشده)\)(?: ?(?P<revision>\(اصلاحیه\)))?\Z")
def clean(s):
    if not isinstance(s,str):return ""
    return " ".join(s.translate(DIGITS).replace("ي","ی").replace("ك","ک").replace("\u200c"," ").split())
# Bounded Solar Hijri calendar data from the Iranian Calendar Center,
# University of Tehran (1206-1498 AP), CC0 transcription by Roozbeh Pournader:
# https://github.com/roozbehp/persiancalendar/blob/main/kabise.txt
# Each year start was checked against the transcription before committing.
# Do not extrapolate beyond the published table.
SHAMSI_FIRST_YEAR=1206
SHAMSI_LAST_YEAR=1498
SHAMSI_FIRST_DAY=dt.date(1827,3,22)
SHAMSI_LEAP_YEARS=frozenset((
    1210, 1214, 1218, 1222, 1226, 1230, 1234, 1238, 1243, 1247,
    1251, 1255, 1259, 1263, 1267, 1271, 1276, 1280, 1284, 1288,
    1292, 1296, 1300, 1304, 1309, 1313, 1317, 1321, 1325, 1329,
    1333, 1337, 1342, 1346, 1350, 1354, 1358, 1362, 1366, 1370,
    1375, 1379, 1383, 1387, 1391, 1395, 1399, 1403, 1408, 1412,
    1416, 1420, 1424, 1428, 1432, 1436, 1441, 1445, 1449, 1453,
    1457, 1461, 1465, 1469, 1474, 1478, 1482, 1486, 1490, 1494,
    1498,
))
def shamsi(s):
    m=re.fullmatch(r"([0-9]{4})/([0-9]{2})/([0-9]{2})(?: ([0-9]{2}):([0-9]{2}):([0-9]{2}))?",clean(s))
    if not m:return None
    year,month,day=map(int,m.groups()[:3])
    if not SHAMSI_FIRST_YEAR<=year<=SHAMSI_LAST_YEAR:return None
    if not 1<=month<=12:return None
    max_day=31 if month<=6 else 30 if month<12 or year in SHAMSI_LEAP_YEARS else 29
    if not 1<=day<=max_day:return None
    year_days=365*(year-SHAMSI_FIRST_YEAR)+sum(y<year for y in SHAMSI_LEAP_YEARS)
    month_days=(month-1)*31 if month<=6 else 186+(month-7)*30
    date=SHAMSI_FIRST_DAY+dt.timedelta(days=year_days+month_days+day-1)
    try:return dt.datetime.combine(date,dt.time(*map(int,m.groups()[3:])) if m.group(4) else dt.time(),TEHRAN)
    except ValueError:return None
def current_shamsi_year(day):
    year=day.year-621
    start=shamsi(f"{year:04d}/01/01")
    if start is None:raise d.Stop("CALENDAR_YEAR_REVIEW")
    if day<start.date():year-=1
    if not SHAMSI_FIRST_YEAR<=year<=SHAMSI_LAST_YEAR:raise d.Stop("CALENDAR_YEAR_REVIEW")
    return year

def cutoff(now):
    x=now.astimezone(TEHRAN).date()
    y,m=divmod(x.year*12+x.month-7,12)
    return x.replace(year=y,month=m+1,day=min(x.day,calendar.monthrange(y,m+1)[1]))
def candidate(x,symbol,now):
    if not isinstance(x,dict) or d.norm(x.get("Symbol"))!=d.norm(symbol):return None,"SYMBOL_MISMATCH"
    title=clean(x.get("Title"))
    # Whole-title match: any extra subsidiary name or unrecognized suffix is rejected.
    m=TITLE.fullmatch(title)
    if not m:return None,"TITLE_SCOPE_UNVERIFIED"
    current=current_shamsi_year(now.astimezone(TEHRAN).date())
    if int(m["end"][:4]) not in (current-1,current):return None,"TITLE_YEAR_OUTSIDE_SCOPE"
    if x.get("IsEstimate") is not False:return None,"ESTIMATE_OR_UNKNOWN"
    published=shamsi(x.get("PublishDateTime"))
    end=shamsi(m["end"])
    if published is None or end is None or published>now or published.date()<cutoff(now) or end.date()>published.date():return None,"DATE_UNVERIFIED_OR_OUTSIDE_SCOPE"
    if x.get("HasHtml") is not True:return None,"HTML_UNAVAILABLE"
    url=d.report_link(x.get("Url"))
    if not url or up.urlsplit(url).path!="/Reports/Decision.aspx":return None,"REPORT_URL_UNVERIFIED"
    query=up.parse_qs(up.urlsplit(url).query)
    if len(query.get("LetterSerial",[]))!=1 or not query["LetterSerial"][0]:return None,"REPORT_SERIAL_UNVERIFIED"
    trace=x.get("TracingNo")
    if type(trace) not in (int,str) or not re.fullmatch(r"[0-9]{1,20}",str(trace)):return None,"TRACE_UNVERIFIED"
    return {"symbol":symbol,"company_name":x.get("CompanyName"),"title":x["Title"],"tracing_no":str(trace),
      "url":url,"published_at":published.isoformat(),"fiscal_end":end.date().isoformat(),
      "period_months":int(m["months"]),"scope":"CONSOLIDATED" if m["consolidated"] else "STANDALONE",
      "audit_title_label":"AUDITED" if m["audit"]=="حسابرسی شده" else "UNAUDITED",
      "revision_title_label":bool(m["revision"]),"issuer_identity_verified":False,
      "statement_scope_verified":False,"financial_period_verified":False,"restatement_chain_verified":False},None

def select(rows,symbol,now):
    found=[];reject=Counter();seen=set()
    for x in rows:
        c,e=candidate(x,symbol,now)
        if c is None:reject[e]+=1;continue
        if c["tracing_no"] in seen:reject["DUPLICATE_TRACE"]+=1;continue
        seen.add(c["tracing_no"]);found.append(c)
    # Choose latest audited-title candidate if present; never merge scopes or replace past versions.
    found.sort(key=lambda c:(c["audit_title_label"]=="AUDITED",c["published_at"],int(c["tracing_no"])),reverse=True)
    return found[0] if found else None,dict(reject),len(found)

class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables=[];self.table=None;self.row=None;self.cell=None;self.cells=0;self.stack=[]
        self.options=[];self.option=None;self.scripts=[];self.script=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="table":
            if len(self.stack)>=32:raise d.Stop("TABLE_NESTING_BUDGET")
            self.stack.append((self.table,self.row,self.cell))
            self.table={"id":a.get("id"),"rows":[]};self.row=None;self.cell=None
        if tag=="tr" and self.table is not None:self.row=[]
        if tag in ("td","th") and self.row is not None:self.cell={"tag":tag,"text":"","rowspan":a.get("rowspan"),"colspan":a.get("colspan"),"id":a.get("id")}
        if tag=="option":self.option={"value":a.get("value"),"text":""}
        if tag=="script":self.script=[]
    def handle_data(self,data):
        if self.cell is not None:self.cell["text"]+=data
        if self.option is not None:self.option["text"]+=data
        if self.script is not None:self.script.append(data)
    def handle_endtag(self,tag):
        if tag in ("td","th") and self.cell is not None:
            self.cells+=1
            if self.cells>MAX_CELLS:raise d.Stop("CELL_BUDGET")
            self.cell["text"]=" ".join(self.cell["text"].split())[:1000]
            self.row.append(self.cell);self.cell=None
        if tag=="tr" and self.row is not None:
            if self.table is not None:self.table["rows"].append(self.row)
            self.row=None;self.cell=None
        if tag=="table" and self.table is not None:
            self.tables.append(self.table)
            self.table,self.row,self.cell=self.stack.pop() if self.stack else (None,None,None)
        if tag=="option" and self.option is not None:
            if len(self.options)<1000:self.options.append(self.option)
            self.option=None
        if tag=="script" and self.script is not None:
            self.scripts.append("".join(self.script));self.script=None

def extract(raw):
    try:text=raw.decode("utf-8-sig")
    except UnicodeDecodeError:raise d.Stop("UNSUPPORTED_HTML_ENCODING") from None
    page=Page();page.feed(text);page.close()
    embedded=[]
    # Only literal JSON objects/arrays after observed candidate variable names.
    # No eval, browser scripting, JS emulation or arbitrary nested parsing.
    pattern=re.compile(r"\b(?:var|let|const)\s+(datasource|dataSource)\s*=\s*")
    for script in page.scripts:
        for m in pattern.finditer(script):
            if len(embedded)>=4:raise d.Stop("EMBEDDED_DATA_BUDGET")
            try:obj,end=json.JSONDecoder().raw_decode(script[m.end():].lstrip())
            except (ValueError,RecursionError):continue
            if isinstance(obj,(dict,list)):embedded.append({"variable":m.group(1),"data":obj})
    return {"html_tables":page.tables,"html_cell_count":page.cells,"sheet_options":page.options,
      "embedded_json":embedded,"verified_statement_values":False,
      "unit_verified":False,"period_verified":False,"issuer_verified":False}
def structure(x):
    return {"table_count":len(x["html_tables"]),"cell_count":x["html_cell_count"],
      "table_preview":[{"id":t["id"],"row_count":len(t["rows"]),"first_rows":[r[:12] for r in t["rows"][:2]]} for t in x["html_tables"][:8]],
      "sheet_options":x["sheet_options"][:40],
      "embedded_json":[{"variable":e["variable"],"schema":d.inventory(e["data"])} for e in x["embedded_json"]],
      "verified_statement_values":False}

def interim_target(source,location):
    """Only the observed same-origin interim statement redirect, same serial."""
    if not isinstance(location,str) or not location or any(ord(x)<32 for x in location) or "\\" in location:
        raise d.Stop("REDIRECT_LOCATION_INVALID")
    try:
        p=up.urlsplit(source)
        target=up.urlsplit(up.urljoin(source,location))
        before=up.parse_qs(p.query,keep_blank_values=True,strict_parsing=True)
        after=up.parse_qs(target.query,keep_blank_values=True,strict_parsing=True)
    except ValueError:raise d.Stop("REDIRECT_LOCATION_INVALID") from None
    serial=before.get("LetterSerial",[])
    if (p.scheme!="https" or p.netloc not in ("www.codal.ir","codal.ir") or
        p.path!="/Reports/Decision.aspx" or p.fragment or
        target.scheme!=p.scheme or target.netloc!=p.netloc or target.fragment or
        target.path!="/Reports/InterimStatement.aspx" or
        len(serial)!=1 or not serial[0] or after!={"LetterSerial":serial}):
        raise d.Stop("REDIRECT_NOT_APPROVED")
    return target.geturl()

class Client:
    def __init__(self):
        self.http=ur.build_opener(ur.ProxyHandler({}),d.NoRedirect(),ur.HTTPSHandler(context=ssl.create_default_context()))
        self.count=0;self.last=None;self.last_trace=[]
    def _request(self,url):
        if self.count>=MAX_REQUESTS:raise d.Stop("REQUEST_BUDGET")
        if self.last is not None:
            wait=MIN_INTERVAL-(time.monotonic()-self.last)
            if wait>0:time.sleep(wait)
        self.count+=1;self.last=time.monotonic()
        try:
            req=ur.Request(url,headers={"Accept":"text/html","User-Agent":"ATLAS-Codal-Research/0.2","Accept-Encoding":"identity"})
            with self.http.open(req,timeout=25) as r:
                self.last_trace.append({"path":up.urlsplit(url).path,"status":r.status})
                if r.status!=200 or r.geturl()!=url or "text/html" not in r.headers.get("Content-Type","").lower():raise d.Stop("UNEXPECTED_HTML_RESPONSE")
                raw=r.read(MAX_BYTES+1)
        except ue.HTTPError as e:
            self.last_trace.append({"path":up.urlsplit(url).path,"status":e.code})
            if e.code==302:return None,e.headers.get("Location")
            raise d.Stop("HTTP_"+str(e.code)) from None
        except (ue.URLError,OSError,TimeoutError) as e:raise d.Stop("NETWORK_"+type(e).__name__) from None
        if len(raw)>MAX_BYTES:raise d.Stop("RESPONSE_SIZE_LIMIT")
        return raw,None
    def get(self,url):
        self.last_trace=[]
        if d.report_link(url)!=url or up.urlsplit(url).path!="/Reports/Decision.aspx":raise d.Stop("URL_NOT_ALLOWED")
        raw,location=self._request(url)
        if raw is not None:return raw
        target=interim_target(url,location)
        raw,location=self._request(target)
        if raw is None:raise d.Stop("ADDITIONAL_REDIRECT_BLOCKED")
        return raw

def save_bytes(path,raw):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
def load(path):
    if path.stat().st_size>MAX_BYTES:raise d.Stop("INPUT_SIZE")
    return json.loads(path.read_text())
def run(source,out,client,now):
    manifest=load(source/"codal-discovery.json")
    if manifest.get("schema_version")!="capital.codal.discovery.1" or manifest.get("status")!="DISCOVERY_ONLY":raise d.Stop("DISCOVERY_REQUIRED")
    companies=load(source/"response-01.json");industries=load(source/"response-02.json")
    if not isinstance(companies,list) or not isinstance(industries,list):raise d.Stop("CATALOG_SCHEMA")
    report={"schema_version":"capital.codal.statement-pilot.1","version":VERSION,"generated_at":now.isoformat(),
       "status":"PILOT_ONLY","decision":"NO_TRADE","trade_actions_available":False,
       "issuer_identity_verified":False,"financial_statement_values_verified":False,"complete_six_month_coverage":False,
       "history_cutoff":cutoff(now).isoformat(),"samples":[]}
    for n,symbol in enumerate(d.SAMPLES,3):
        records=[r for r in manifest["requests"] if r.get("endpoint")=="v2/q" and r.get("symbol")==symbol and r.get("local_response")==f"response-{n:02d}.json"]
        if len(records)!=1:raise d.Stop("DISCOVERY_SAMPLE_MISMATCH")
        payload=load(source/f"response-{n:02d}.json")
        if payload.get("IsAttacker") is True:raise d.Stop("SOURCE_SECURITY_FLAG")
        if not isinstance(payload.get("Letters"),list) or len(payload["Letters"])>200:raise d.Stop("SEARCH_SCHEMA_UNKNOWN")
        c,rejected,count=select(payload["Letters"],symbol,now)
        cats=[{k:d.safe_scalar(x.get(k)) for k in ("sy","n","i","IG","RT","st","t")} for x in companies if isinstance(x,dict) and d.norm(x.get("sy"))==d.norm(symbol)]
        ids={str(x["IG"]) for x in cats}
        group=[{k:d.safe_scalar(x.get(k)) for k in ("Id","Name")} for x in industries if isinstance(x,dict) and str(x.get("Id")) in ids]
        result={"symbol":symbol,"catalog_exact_symbol_count":len(cats),"catalog_preview":cats[:5],"industry_source_labels":group[:10],
           "candidate_count":count,"rejected":rejected,"candidate":c,"status":"NO_STRICT_TITLE_CANDIDATE" if c is None else "TITLE_CANDIDATE_ONLY"}
        report["samples"].append(result)
        if c is None:continue
        try:
            raw=client.get(c["url"])
            stem="statement-"+c["tracing_no"]
            save_bytes(out/(stem+".html"),raw)
            x=extract(raw)
            d.write_new(out/(stem+".cells.json"),x)
            result.update(status="HTML_STRUCTURE_EXTRACTED" if x["html_cell_count"] or x["embedded_json"] else "HTML_RECEIVED_STRUCTURE_EMPTY",bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),
              local_html=stem+".html",local_cells=stem+".cells.json",structure=structure(x),http_trace=getattr(client,"last_trace",[]))
            print("STATEMENT_STRUCTURE:",symbol,c["tracing_no"],len(raw),x["html_cell_count"],len(x["embedded_json"]),flush=True)
        except d.Stop as e:
            result["http_trace"]=getattr(client,"last_trace",[]);result["status"]="STOPPED";report["status"]="STOPPED_INCOMPLETE";report["stop_reason"]=str(e);break
    report["request_count"]=client.count
    report["structure_counts"]=dict(Counter(x["status"] for x in report["samples"]))
    if report["status"]=="PILOT_ONLY" and not report["structure_counts"].get("HTML_STRUCTURE_EXTRACTED"):
        report["status"]="NO_EXTRACTABLE_STRUCTURE"
    d.write_new(out/"statement-pilot.json",report)
    print(json.dumps(report,ensure_ascii=False,allow_nan=False))
    print("CODAL_STATEMENT_PILOT:",report["status"])
    return 0 if report["status"]=="PILOT_ONLY" else 2
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--source",type=Path,required=True);p.add_argument("--output-dir",type=Path,required=True)
    a=p.parse_args()
    if not a.output_dir.is_dir() or a.output_dir.is_symlink() or any(a.output_dir.iterdir()):p.error("New empty output directory required")
    return run(a.source,a.output_dir,Client(),dt.datetime.now(dt.timezone.utc))
if __name__=="__main__":raise SystemExit(main())
