#!/usr/bin/env python3
"""Offline Codal normalization preflight. Evidence only; no forecast or ratio inference."""
import argparse
from collections import Counter,defaultdict
from contextlib import contextmanager
import datetime as dt
from decimal import Decimal,InvalidOperation
import hashlib
from html.parser import HTMLParser
import json
import math
import os
from pathlib import Path
import re
import stat
import discovery as d
import statements as s
import multisheet as m

VERSION="0.1.0-normalization-preflight"
LIMIT=16*1024*1024
ADDRESS=re.compile(r"([A-Z]{1,4})([1-9][0-9]{0,5})\Z")
META=("financialConcept","periodEndToDate","yearEndToDate","isAudited","isVisible",
      "dataTypeName","valueTypeName","decimalPlace","rowCode","columnCode","metaTableCode","metaTableId",
      "rowTypeName","cellGroupName","category","rowSpan","colSpan","formula","validations")
COL_META=("columnCode","periodEndToDate","yearEndToDate","isAudited","isVisible","dataTypeName","valueTypeName","decimalPlace")
TARGETS={
 "INCOME":r"درآمد.{0,12}عملیات|درآمد.{0,12}تسهیلات|درآمد.{0,12}مشاع|بها.{0,12}تمام شده|سود.{0,8}ناخالص|سود.{0,8}عملیاتی|سود.{0,8}خالص|قبل از مالیات|سود.{0,18}هر سهم|هزینه.{0,10}مالی|سود.{0,10}سپرده|جمع درآمد",
 "BALANCE":r"جمع.{0,8}دارای|جمع.{0,8}بدهی|جمع.{0,10}حقوق|حقوق.{0,8}مالکانه|موجودی نقد|تسهیلات اعطایی|سپرده.{0,12}مشتری|مطالبات غیرجاری|سرمایه$|کل دارایی|کل بدهی",
 "CASH_FLOW":r"خالص.{0,28}نقد.{0,15}عملیات|خالص.{0,28}نقد.{0,15}سرمایه|خالص.{0,28}نقد.{0,15}تامین|موجودی نقد.{0,20}(ابتدا|پایان)|افزایش.{0,20}موجودی نقد|خرید.{0,20}دارای.{0,10}ثابت|نقد حاصل از عملیات|تاثیر.{0,10}تسعیر",
}
def read_fixed(path,limit=LIMIT):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or not 0<st.st_size<=limit:raise d.Stop("INVALID_INPUT")
        raw=f.read(limit+1)
    if len(raw)>limit:raise d.Stop("INPUT_BUDGET")
    return raw

def dump_key(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(",",":"))

def normalize_lexical(x):
    """Preserve zero vs blank; no unit conversion or semantic classification."""
    if x is None:return "MISSING",None
    if isinstance(x,bool):return "NON_NUMERIC",None
    if type(x) is int:return "NUMBER",str(x)
    if type(x) is float:
        if not math.isfinite(x):return "INVALID_NUMBER",None
        return "JSON_FLOAT_REVIEW",str(x)
    if not isinstance(x,str):return "NON_NUMERIC",None
    v=x.translate(s.DIGITS).strip().replace("\u2212","-")
    if not v:return "MISSING",None
    if v in ("-","—","–","−"):return "DASH_UNINTERPRETED",None
    if len(v)>100:return "TEXT",None
    neg=v.startswith("(") and v.endswith(")")
    if neg:v=v[1:-1]
    if not re.fullmatch(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:[,٬][0-9]{3})+)(?:[.٫][0-9]+)?",v):
        return "TEXT",None
    if neg and v.startswith(("+","-")):return "INVALID_NUMBER",None
    try:n=Decimal(("-" if neg else "")+v.replace(",","").replace("٬","").replace("٫","."))
    except InvalidOperation:return "INVALID_NUMBER",None
    return "NUMBER",format(n,"f")

def col_index(s):
    n=0
    for ch in s:n=n*26+ord(ch)-64
    return n

def scalar_meta(x):
    if x is None or type(x) in (str,int,bool):return x
    if type(x) is float and math.isfinite(x):return x
    return None

class PageLabels(HTMLParser):
    """Inspect explicit metadata element IDs without executing page code."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[];self.found=[];self.ignore=0
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag in ("script","style"):self.ignore+=1
        id_=a.get("id","")
        active=bool(re.search(r"(companyname|symbol|fiscal|period|letterserial|tracingno|reporttype|audit|unit|capital)",id_,re.I))
        if tag in ("input","img","br","hr","meta","link","area","base","col","embed","param","source","track","wbr"):
            if active and tag=="input" and a.get("type","").lower()!="hidden" and len(self.found)<60:
                self.found.append({"id":id_,"text":str(a.get("value",""))[:300]})
            return
        self.stack.append([tag,id_ if active else None,[]])
        if len(self.stack)>300:raise d.Stop("HTML_NESTING_BUDGET")
    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs);self.handle_endtag(tag)
    def handle_data(self,data):
        if self.ignore:return
        for item in self.stack:
            if item[1] and sum(map(len,item[2]))<300:item[2].append(data[:300])
    def handle_endtag(self,tag):
        if tag in ("script","style"):self.ignore=max(0,self.ignore-1)
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                ending=self.stack[i:];del self.stack[i:]
                for _,id_,texts in ending:
                    text=s.clean(" ".join(texts))
                    if id_ and text and len(self.found)<60:self.found.append({"id":id_,"text":text[:300]})
                break

def inspect_table(table,index,kind):
    cells=table.get("cells")
    if not isinstance(cells,list) or len(cells)>s.MAX_CELLS:raise d.Stop("TABLE_SCHEMA")
    seen=set();counts=Counter();warnings=Counter();columns=defaultdict(list);rows=defaultdict(list);all_cells=[]
    for c in cells:
        if not isinstance(c,dict):raise d.Stop("CELL_SCHEMA")
        address=c.get("address");mch=ADDRESS.fullmatch(address) if isinstance(address,str) else None
        row=c.get("rowSequence");col=c.get("columnSequence")
        if not mch or type(row) is not int or type(col) is not int or row<1 or col<1:raise d.Stop("CELL_COORDINATE_SCHEMA")
        if row!=int(mch[2]) or col!=col_index(mch[1]):warnings["ADDRESS_SEQUENCE_MISMATCH"]+=1
        if (row,col) in seen:warnings["DUPLICATE_COORDINATE"]+=1
        seen.add((row,col))
        state,decimal=normalize_lexical(c.get("value"))
        counts[state]+=1
        a={"address":address,"row":row,"column":col,"source_value":c.get("value"),"lexical_status":state,"decimal_source_units":decimal,
           "metadata":{k:c.get(k) for k in META}}
        all_cells.append(a);columns[col].append(a);rows[row].append(a)
    out_cols=[]
    for col,group in sorted(columns.items()):
        headers=[{"address":x["address"],"value":x["source_value"],"rowSpan":x["metadata"]["rowSpan"],"colSpan":x["metadata"]["colSpan"]} for x in group if x["metadata"]["cellGroupName"]=="Header"]
        bodies=[x for x in group if x["metadata"]["cellGroupName"]=="Body"]
        meta={}
        for k in COL_META:
            freq=Counter(dump_key(x["metadata"][k]) for x in bodies)
            meta[k]=[{"value":json.loads(v),"count":n} for v,n in freq.most_common(8)]
        out_cols.append({"column":col,"headers":headers,"body_cells":len(bodies),
                         "numeric_body_cells":sum(x["lexical_status"]=="NUMBER" for x in bodies),"metadata":meta})
    rowmap=[]
    for row,group in sorted(rows.items()):
        group.sort(key=lambda x:x["column"])
        labels=[x for x in group if x["column"]==1 and x["metadata"]["cellGroupName"]=="Body"]
        if len(labels)!=1:continue
        label=labels[0];value=label["source_value"]
        if not isinstance(value,str) or not value.strip():continue
        rowmap.append({"row":row,"label":value,"label_code":label["metadata"]["rowCode"],
          "label_concept":label["metadata"]["financialConcept"],
          "values":[{"address":x["address"],"value":x["source_value"],"decimal":x["decimal_source_units"],
                     "concept":x["metadata"]["financialConcept"],"rowCode":x["metadata"]["rowCode"],
                     "columnCode":x["metadata"]["columnCode"],"period":x["metadata"]["periodEndToDate"],
                     "audited":x["metadata"]["isAudited"],"visible":x["metadata"]["isVisible"],
                     "type":x["metadata"]["dataTypeName"]} for x in group if x["column"]!=1]})
    return {"index":index,"table_metadata":{k:scalar_meta(v) for k,v in table.items() if k!="cells" and not isinstance(v,(dict,list))},
            "cells":all_cells,"cell_count":len(cells),"lexical_counts":dict(counts),"warnings":dict(warnings),
            "columns":out_cols,"row_map":rowmap}
def inspect_sheet(raw,e):
    if hashlib.sha256(raw).hexdigest()!=e["sha256"]:raise d.Stop("SOURCE_HASH_MISMATCH")
    x,summary=m.analyze(raw,e["sheet_id"])
    if not summary["selected_sheet_verified"] or len(x["embedded_json"])!=1:raise d.Stop("SHEET_SCHEMA_UNVERIFIED")
    data=x["embedded_json"][0]["data"]
    if not isinstance(data,dict) or not isinstance(data.get("sheets"),list) or len(data["sheets"])!=1:raise d.Stop("SHEET_STRUCTURE")
    sheet=data["sheets"][0]
    if not isinstance(sheet,dict) or not isinstance(sheet.get("tables"),list) or not 1<=len(sheet["tables"])<=10:raise d.Stop("TABLE_STRUCTURE")
    tables=[inspect_table(t,i,e["kind"]) for i,t in enumerate(sheet["tables"])]
    if sum(t["cell_count"] for t in tables)!=e["structure"]["structured_cell_count"]:raise d.Stop("CELL_COUNT_MISMATCH")
    labels=PageLabels();labels.feed(raw.decode("utf-8-sig"));labels.close()
    return {k:e[k] for k in ("symbol","tracing_no","scope","sheet_id","kind","fiscal_end_title","sha256")}|{
       "status":"LEXICAL_EVIDENCE_ONLY","page_title":summary["page_title"],"unit_source_text":summary["unit_source_text"],
       "page_metadata":labels.found,"root_keys":sorted(data),"sheet_keys":sorted(sheet),
       "sheet_metadata":{k:scalar_meta(v) for k,v in sheet.items() if k!="tables" and not isinstance(v,(dict,list))},
       "tables":tables,"unit_verified":False,"period_verified":False,"issuer_verified":False,"accounting_values_verified":False}

def compact(x):
    main=x["tables"][0]
    cols=[]
    for c in main["columns"]:
        cols.append({"col":c["column"],"headers":[h["value"] for h in c["headers"]],
                     "numeric":c["numeric_body_cells"],"metadata":{k:[a["value"] for a in v] for k,v in c["metadata"].items()
                     if k in ("columnCode","periodEndToDate","yearEndToDate","isAudited","isVisible","dataTypeName","valueTypeName")}})
    pattern=re.compile(TARGETS[x["kind"]])
    selected=[r for r in main["row_map"] if pattern.search(s.clean(r["label"]))]
    if not selected:selected=main["row_map"][:6]
    print("SHEET:",x["symbol"],x["kind"],x["scope"],x["sheet_id"],"CELLS:",sum(t["cell_count"] for t in x["tables"]))
    print("META:",dump_key({"title":x["page_title"],"unit":x["unit_source_text"],"sheet":x["sheet_metadata"],"page":x["page_metadata"][:10],
                             "warnings":[t["warnings"] for t in x["tables"]]}))
    print("COLUMNS:",dump_key(cols))
    # Keep compact rows but retain the full map with original values and metadata locally.
    for r in selected[:16]:
        vs=[{"a":v["address"],"v":v["value"],"c":v["concept"],"p":v["period"],"t":v["type"]} for v in r["values"]
            if v["decimal"] is not None]
        print("ROW:",dump_key({"r":r["row"],"label":r["label"],"code":r["label_code"],"concept":r["label_concept"],"values":vs}))
    print("ROW_MAP_COUNT:",len(main["row_map"]),"CANDIDATE_PREVIEW:",min(16,len(selected)))

def run(source,out):
    p=json.loads(read_fixed(source/"multisheet-pilot.json"))
    if p.get("schema_version")!="capital.codal.multisheet.1" or p.get("status")!="PILOT_ONLY" or p.get("request_count")!=9:raise d.Stop("MULTISHEET_REQUIRED")
    entries=p.get("sheets")
    if not isinstance(entries,list) or len(entries)!=9:raise d.Stop("EXPECTED_NINE_SHEETS")
    expected={(symbol,trace,scope,sheet,kind) for symbol,trace in m.SAMPLES.items()
              for scope in ("STANDALONE" if symbol=="وبملت" else "CONSOLIDATED",)
              for sheet,kind,_ in m.SHEETS[scope]}
    observed={(a["symbol"],a["tracing_no"],a["scope"],a["sheet_id"],a["kind"]) for a in entries}
    if observed!=expected:raise d.Stop("SAMPLE_IDENTITY_MISMATCH")
    items=[]
    for e in entries:
        name="sheet-"+e["tracing_no"]+"-"+e["sheet_id"]+".html"
        if e["status"]!="RAW_TABLE_EVIDENCE" or e["local_html"]!=name:raise d.Stop("SOURCE_ENTRY_MISMATCH")
        items.append(inspect_sheet(read_fixed(source/name),e))
    n=sum(t["cell_count"] for x in items for t in x["tables"])
    report={"schema_version":"capital.codal.normalization-preflight.1","version":VERSION,
            "generated_at":dt.datetime.now(dt.timezone.utc).isoformat(),"status":"LEXICAL_EVIDENCE_ONLY",
            "decision":"NO_TRADE","trade_actions_available":False,"accounting_values_verified":False,
            "external_requests":0,"sheets":items,"total_cells":n,
            "limitations":["No semantic column or concept mapping yet","No currency conversion or accounting ratio","Comparative columns not treated as historical observations"]}
    d.write_new(out/"normalization-preflight.json",report)
    for x in items:compact(x)
    print("CODAL_NORMALIZATION_PREFLIGHT: PASS",len(items),"SHEETS",n,"CELLS; OFFLINE; NO_TRADE")
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--source",type=Path,required=True);p.add_argument("--output-dir",type=Path,required=True)
    a=p.parse_args()
    if not a.output_dir.is_dir() or a.output_dir.is_symlink() or any(a.output_dir.iterdir()):p.error("New empty output directory required")
    run(a.source,a.output_dir)
if __name__=="__main__":main()
