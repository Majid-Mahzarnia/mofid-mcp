#!/usr/bin/env python3
"""Independent multi-sheet evidence pilot; no normalized accounting metrics."""
import argparse
from collections import Counter
import datetime as dt
import hashlib
from html.parser import HTMLParser
import json
import math
import os
from pathlib import Path
import re
import ssl
import time
import urllib.parse as up
import urllib.request as ur
import urllib.error as ue
import discovery as d
import statements as s

VERSION="0.3.0-multisheet-pilot"
MAX_REQUESTS=9
MAX_BYTES=16*1024*1024
MIN_INTERVAL=5
SHEETS={
    "STANDALONE":(("1","INCOME","صورت سود و زیان"),("0","BALANCE","صورت وضعیت مالی"),("9","CASH_FLOW","صورت جریان های نقدی")),
    "CONSOLIDATED":(("13","INCOME","صورت سود و زیان تلفیقی"),("14","BALANCE","صورت وضعیت مالی تلفیقی"),("15","CASH_FLOW","صورت جریان های نقدی تلفیقی")),
}
SAMPLES={"وبملت":"1650595","شپنا":"1650044","فملی":"1650540"}
def sheet_url(source,sheet):
    if sheet not in {x[0] for group in SHEETS.values() for x in group}:
        raise d.Stop("SHEET_NOT_ALLOWED")
    if d.report_link(source)!=source:raise d.Stop("SOURCE_NOT_ALLOWED")
    p=up.urlsplit(source)
    if p.path!="/Reports/Decision.aspx":raise d.Stop("SOURCE_PATH")
    q=up.parse_qs(p.query,keep_blank_values=True,strict_parsing=True)
    serial=q.get("LetterSerial",[])
    if len(serial)!=1 or not serial[0] or len(serial[0])>512:raise d.Stop("SERIAL_INVALID")
    return up.urlunsplit(("https",p.netloc,"/Reports/InterimStatement.aspx",
                          up.urlencode({"LetterSerial":serial[0],"sheetId":sheet}),""))

class Client:
    def __init__(self):
        self.opener=ur.build_opener(ur.ProxyHandler({}),d.NoRedirect(),
                                   ur.HTTPSHandler(context=ssl.create_default_context()))
        self.count=0;self.last=None
    def get(self,source,sheet):
        url=sheet_url(source,sheet)
        if self.count>=MAX_REQUESTS:raise d.Stop("REQUEST_BUDGET")
        if self.last is not None:
            wait=MIN_INTERVAL-(time.monotonic()-self.last)
            if wait>0:time.sleep(wait)
        self.count+=1;self.last=time.monotonic()
        try:
            req=ur.Request(url,headers={"Accept":"text/html","User-Agent":"ATLAS-Codal-Research/0.3","Accept-Encoding":"identity"})
            with self.opener.open(req,timeout=25) as r:
                if r.status!=200 or r.geturl()!=url or "text/html" not in r.headers.get("Content-Type","").lower():
                    raise d.Stop("UNEXPECTED_HTTP_RESPONSE")
                raw=r.read(MAX_BYTES+1)
        except ue.HTTPError as e:raise d.Stop("HTTP_"+str(e.code)) from None
        except (ue.URLError,OSError,TimeoutError) as e:raise d.Stop("NETWORK_"+type(e).__name__) from None
        if not raw or len(raw)>MAX_BYTES:raise d.Stop("RESPONSE_SIZE")
        return raw

class Metadata(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title=False;self.title_text=[];self.select=None
        self.selected=[];self.option=None;self.unit_text=[];self.challenge=False
        self.ignore=0
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag in ("script","style"):self.ignore+=1
        if tag=="title":self.title=True
        if tag=="select":self.select=(a.get("id",""),a.get("name",""))
        if tag=="option" and self.select is not None and "selected" in a:
            self.option={"select_id":self.select[0],"select_name":self.select[1],"value":a.get("value"),"text":""}
        if tag in ("input","img") and any("captcha" in str(a.get(k,"")).lower() for k in ("id","name","src")):
            self.challenge=True
    def handle_endtag(self,tag):
        if tag in ("script","style"):self.ignore=max(0,self.ignore-1)
        if tag=="title":self.title=False
        if tag=="option" and self.option is not None:
            self.selected.append(self.option);self.option=None
        if tag=="select":self.select=None
    def handle_data(self,data):
        if self.ignore:return
        x=s.clean(data)
        if self.title:self.title_text.append(x[:400])
        if self.option is not None:self.option["text"]+=x
        if ("ریال" in x or "تومان" in x) and len(x)<=300 and len(self.unit_text)<20:
            self.unit_text.append(x)

def scalar(x):
    if isinstance(x,str):return x[:220]
    if type(x) in (bool,int) or x is None:return x
    if type(x) is float and math.isfinite(x):return x
    return None

def cell_inventory(data):
    """Find explicit cell arrays; keep coordinates and source text, no unit conversion."""
    tables=[];count=0;visited=0
    def walk(x,path,depth):
        nonlocal count,visited
        visited+=1
        if depth>20 or visited>200000:raise d.Stop("JSON_STRUCTURE_BUDGET")
        if isinstance(x,dict):
            for k,v in x.items():
                if k.lower()=="cells" and isinstance(v,list):
                    if len(tables)>=100:raise d.Stop("TABLE_BUDGET")
                    count+=len(v)
                    if count>s.MAX_CELLS:raise d.Stop("CELL_BUDGET")
                    keys=Counter()
                    preview=[];numeric=0;units=[]
                    for c in v:
                        if not isinstance(c,dict):continue
                        keys.update(c.keys())
                        value=c.get("value",c.get("Value"))
                        if type(value) in (int,float) and math.isfinite(value):
                            numeric+=1
                        elif isinstance(value,str):
                            z=value.translate(s.DIGITS).replace(",","").replace("٬","").strip()
                            if re.fullmatch(r"[-+]?\d+(?:\.\d+)?|\(\d+(?:\.\d+)?\)",z):numeric+=1
                            if ("ریال" in s.clean(value) or "تومان" in s.clean(value)) and len(units)<12:
                                units.append(value[:220])
                        if len(preview)<18:
                            preview.append({k:scalar(val) for k,val in c.items() if k.lower() in (
                                "address","rowsequence","columnsequence","rowindex","columnindex",
                                "value","text","cellgroupname","celltype","rowspan","colspan")})
                    tables.append({"path":path+[k],"cell_count":len(v),"numeric_looking_cells":numeric,
                                   "cell_fields":dict(sorted(keys.items())),"preview":preview,"unit_source_text":units})
                elif isinstance(v,(dict,list)):walk(v,path+[str(k)[:80]],depth+1)
        elif isinstance(x,list):
            for i,v in enumerate(x):
                if isinstance(v,(dict,list)):walk(v,path+[i],depth+1)
    walk(data,[],0)
    return tables

def analyze(raw,sheet):
    try:text=raw.decode("utf-8-sig")
    except UnicodeDecodeError:raise d.Stop("UNSUPPORTED_HTML_ENCODING") from None
    m=Metadata();m.feed(text);m.close()
    title=" ".join(m.title_text)
    if m.challenge or "کد امنیتی" in title or "تایید کاربر" in title or "تأیید کاربر" in title:
        raise d.Stop("CAPTCHA_OR_SECURITY_CHALLENGE")
    x=s.extract(raw)
    tables=[]
    for e in x["embedded_json"]:tables.extend(cell_inventory(e["data"]))
    if sum(t["cell_count"] for t in tables)>s.MAX_CELLS:raise d.Stop("CELL_BUDGET")
    selected=[a for a in m.selected if "ddltable" in (a["select_id"]+" "+a["select_name"]).lower()]
    if selected and (len(selected)!=1 or selected[0]["value"]!=sheet):
        raise d.Stop("RETURNED_SHEET_MISMATCH")
    numeric=sum(t["numeric_looking_cells"] for t in tables)
    html_numeric=sum(bool(re.fullmatch(r"[-+]?\d+(?:\.\d+)?|\(\d+(?:\.\d+)?\)",c["text"].translate(s.DIGITS).replace(",","").replace("٬","").strip()))
                     for t in x["html_tables"] for row in t["rows"] for c in row)
    summary={"page_title":title[:400],"selected_sheet_source":selected,"selected_sheet_verified":bool(selected),
        "embedded_json_count":len(x["embedded_json"]),"structured_table_count":len(tables),
        "structured_cell_count":sum(t["cell_count"] for t in tables),"numeric_looking_structured_cells":numeric,
        "html_table_count":len(x["html_tables"]),"html_cell_count":x["html_cell_count"],
        "numeric_looking_html_cells":html_numeric,"unit_source_text":m.unit_text,
        "structured_tables":tables,"html_preview":[{"id":t["id"],"rows":len(t["rows"]),
              "first_rows":[[c["text"][:150] for c in r[:8]] for r in t["rows"][:3]]} for t in x["html_tables"][:3]],
        "financial_values_verified":False,"unit_verified":False,"period_verified":False,"issuer_verified":False}
    return x,summary

def run(source,out,client):
    p=s.load(source/"statement-pilot.json")
    if p.get("schema_version")!="capital.codal.statement-pilot.1" or p.get("status")!="PILOT_ONLY":
        raise d.Stop("STATEMENT_PILOT_REQUIRED")
    tasks=[]
    for symbol,trace in SAMPLES.items():
        matches=[a for a in p["samples"] if a.get("symbol")==symbol and a.get("status")=="HTML_STRUCTURE_EXTRACTED"]
        if len(matches)!=1:raise d.Stop("EXPECTED_SAMPLE_MISSING")
        a=matches[0];c=a["candidate"]
        if c.get("tracing_no")!=trace or a.get("local_html")!="statement-"+trace+".html":raise d.Stop("TRACE_MISMATCH")
        path=source/("statement-"+trace+".html")
        if path.stat().st_size>MAX_BYTES:raise d.Stop("INPUT_SIZE")
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=a["sha256"]:raise d.Stop("SOURCE_HASH_MISMATCH")
        x=s.extract(raw)
        options={o["value"]:s.clean(o["text"]) for o in x["sheet_options"]}
        for sheet,kind,label in SHEETS[c["scope"]]:
            if options.get(sheet)!=s.clean(label):raise d.Stop("SHEET_MENU_MISMATCH")
            tasks.append((symbol,trace,c,sheet,kind,label))
    report={"schema_version":"capital.codal.multisheet.1","version":VERSION,
        "generated_at":dt.datetime.now(dt.timezone.utc).isoformat(),"status":"PILOT_ONLY",
        "decision":"NO_TRADE","trade_actions_available":False,"verified_accounting_values":False,
        "planned_sheets":len(tasks),"sheets":[]}
    for symbol,trace,c,sheet,kind,label in tasks:
        entry={"symbol":symbol,"tracing_no":trace,"scope":c["scope"],"fiscal_end_title":c["fiscal_end"],
               "sheet_id":sheet,"kind":kind,"menu_label":label,"status":"REQUESTED"}
        report["sheets"].append(entry)
        try:
            raw=client.get(c["url"],sheet)
            stem="sheet-"+trace+"-"+sheet
            s.save_bytes(out/(stem+".html"),raw)
            x,summary=analyze(raw,sheet)
            d.write_new(out/(stem+".cells.json"),x)
            entry.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),
                         local_html=stem+".html",local_cells=stem+".cells.json",structure=summary)
            if not summary["structured_cell_count"] and summary["numeric_looking_html_cells"]<10:
                raise d.Stop("NO_NUMERIC_TABLE_STRUCTURE")
            entry["status"]="RAW_TABLE_EVIDENCE"
            print("CODAL_SHEET:",symbol,kind,sheet,summary["structured_cell_count"],
                  summary["numeric_looking_structured_cells"],summary["numeric_looking_html_cells"],flush=True)
        except d.Stop as e:
            entry["status"]="STOPPED";report["status"]="STOPPED_INCOMPLETE";report["stop_reason"]=str(e);break
    report["request_count"]=client.count
    report["status_counts"]=dict(Counter(a["status"] for a in report["sheets"]))
    d.write_new(out/"multisheet-pilot.json",report)
    # Compact console: source labels, coordinates and schema remain in the full local report.
    for a in report["sheets"]:
        st=a.get("structure",{})
        print(json.dumps({k:v for k,v in a.items() if k!="structure"}|
            {"structure":{k:v for k,v in st.items() if k not in ("structured_tables","html_preview")}|
             {"tables":[{k:v for k,v in t.items() if k!="preview"}|
                         {"preview":t["preview"][:5]} for t in st.get("structured_tables",[])[:2]]}},
            ensure_ascii=False,allow_nan=False))
    print("CODAL_MULTISHEET:",report["status"],"REQUESTS:",client.count,"COUNTS:",report["status_counts"])
    if "stop_reason" in report:print("STOP_REASON:",report["stop_reason"])
    return 0 if report["status"]=="PILOT_ONLY" else 2

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--source",type=Path,required=True);p.add_argument("--output-dir",type=Path,required=True)
    a=p.parse_args()
    if not a.output_dir.is_dir() or a.output_dir.is_symlink() or any(a.output_dir.iterdir()):p.error("New empty output directory required")
    return run(a.source,a.output_dir,Client())
if __name__=="__main__":raise SystemExit(main())
