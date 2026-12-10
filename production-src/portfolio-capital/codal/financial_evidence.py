#!/usr/bin/env python3
"""Single new issuer, three bounded sheets; exact existing template only."""
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import accounting as a
import discovery as d
import market_map as m
import multisheet as multi
import normalization_preflight as n
import statement_plan as sp
import statements as s
import worker as w

ISIN="IRO1ALIR0001"
TRACE="1652056"
def require(ok,reason):
    if not ok:raise d.Stop(reason)
def selected(db,map_path,now):
    plan=sp.plan(db,map_path,now)
    queue,digest=w.get_queue(map_path)
    require(digest==plan["map_sha256"],"MAP_CHANGED")
    mapping=json.loads(n.read_fixed(map_path))
    require(all(0<=(now-dt.datetime.fromisoformat(mapping[k])).total_seconds()<=7*86400
        for k in ("market_export_at","catalog_discovery_at")),"MAP_STALE")
    require(not db.execute("SELECT 1 FROM queue WHERE status LIKE 'BLOCKED%' OR status='RUNNING' LIMIT 1").fetchone(),"COLLECTOR_REVIEW")
    matches=[x for x in plan["reports"] if x["isin"]==ISIN and x["tracing_no"]==TRACE]
    require(len(matches)==1,"PINNED_REPORT_NOT_ELIGIBLE")
    c=matches[0]
    require(c["scope"]=="CONSOLIDATED" and c["fiscal_end"]=="2026-09-22" and c["period_months"]==6
        and c["audit_title_label"]=="AUDITED","REPORT_SCOPE")
    issuer=next(q["issuer"] for q in queue if q["isin"]==ISIN)
    return c,issuer,digest
def fetch(c,issuer,out,client,now):
    require(c["isin"]==ISIN and c["tracing_no"]==TRACE and c["scope"]=="CONSOLIDATED"
        and c["fiscal_end"]=="2026-09-22" and c["period_months"]==6 and c["audit_title_label"]=="AUDITED","PINNED_REPORT_SCOPE")
    require(client.count==0,"NEW_CLIENT_REQUIRED")
    tasks=multi.SHEETS["CONSOLIDATED"]
    require(c["sheets"]==[{"sheet_id":i,"kind":k,"menu_label":l} for i,k,l in tasks],"SHEET_PLAN")
    report={"schema_version":"capital.codal.financial-evidence-extension.1","generated_at":now.isoformat(),
        "status":"RESEARCH_ONLY","decision":"NO_TRADE","ranking_eligible":False,"financial_values_verified":False,
        "official_isin_mapping_verified":False,"restatement_chain_verified":False,"complete_six_month_coverage":False,
        "candidate":c,"issuer":issuer,"sheets":[],"issuers":[]}
    d.write_new(out/"attempt.json",{"status":"STARTED","tracing_no":TRACE,"request_budget":3,"automatic_retry":False})
    sheets=[]
    try:
        for index,(sheet,kind,label) in enumerate(tasks,1):
            require(client.count==index-1,"REQUEST_BUDGET")
            raw=client.get(c["decision_url"],sheet)
            require(client.count==index,"REQUEST_COUNT")
            stem="sheet-"+TRACE+"-"+sheet
            s.save_bytes(out/(stem+".html"),raw)
            _,summary=multi.analyze(raw,sheet)
            require(summary["selected_sheet_verified"] and len(summary["selected_sheet_source"])==1
                and s.clean(summary["selected_sheet_source"][0]["text"])==s.clean(label),"SHEET_LABEL_MISMATCH")
            entry={"symbol":c["symbol"],"tracing_no":TRACE,"scope":c["scope"],"sheet_id":sheet,"kind":kind,
                "fiscal_end_title":c["fiscal_end"],"sha256":hashlib.sha256(raw).hexdigest(),"structure":summary}
            x=n.inspect_sheet(raw,entry)
            require(m.norm(a.page_value(x,"ctl00_txbSymbol"))==m.norm(c["symbol"])
                and m.norm(a.page_value(x,"ctl00_txbCompanyName"))==m.norm(issuer),"PAGE_IDENTITY_MISMATCH")
            require(a.page_value(x,"ctl00_lblPeriodEndToDate")==a.PERIOD
                and a.page_value(x,"ctl00_lblPeriod")=="6 ماهه","PAGE_PERIOD_MISMATCH")
            d.write_new(out/(stem+".lexical.json"),x)
            sheets.append(x)
            report["sheets"].append({"sheet_id":sheet,"kind":kind,"sha256":entry["sha256"],
                "cells":sum(t["cell_count"] for t in x["tables"]),"sheet_metadata":x["sheet_metadata"],
                "warnings":[t["warnings"] for t in x["tables"]],"status":"LEXICAL_EVIDENCE_ONLY"})
            print("FINANCIAL_SHEET:",kind,sheet,report["sheets"][-1]["cells"],flush=True)
        try:
            result=a.analyze_issuer(c["symbol"],sheets,c["published_at"],issuer_spec=(TRACE,issuer,"INDUSTRIAL_TEMPLATE_RESEARCH","CONSOLIDATED"))
            report["issuers"].append(result)
            report["status"]=result["status"]
            report["sqlite_counts"]=a.write_db(out/"fundamental-research.sqlite3",report)
            print("ACCOUNTING_CHECKS:",json.dumps({"status":result["status"],"checks":result["checks"],
                "warnings":result["warnings"],"ratios":result["ratios"],"unavailable_metrics":result["unavailable_metrics"]},ensure_ascii=False))
        except d.Stop as ex:
            report["status"]="TEMPLATE_REVIEW_REQUIRED";report["reason"]=str(ex)
            # Save compact template/row evidence for an explicit new model.
            for x in sheets:
                print("TEMPLATE_EVIDENCE:",x["kind"],json.dumps({"metadata":x["sheet_metadata"],
                    "rows":[{"row":r["row"],"label":r["label"],"code":r["label_code"]} for r in x["tables"][0]["row_map"]]},ensure_ascii=False))
    except d.Stop as ex:
        report["status"]="STOPPED_INCOMPLETE";report["reason"]=str(ex)
    report["request_count"]=client.count
    d.write_new(out/"financial-evidence.json",report)
    print("FINANCIAL_EVIDENCE:",json.dumps({k:v for k,v in report.items() if k not in ("candidate","issuers")},ensure_ascii=False))
    return 0 if report["status"] in ("INTERNAL_CHECKS_PASS","PARTIAL_OR_FAILED_CHECKS","TEMPLATE_REVIEW_REQUIRED") else 2
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--map",type=Path,required=True)
    parser.add_argument("--db",type=Path,required=True)
    parser.add_argument("--output-dir",type=Path,required=True)
    args=parser.parse_args()
    require(args.output_dir.is_dir() and not args.output_dir.is_symlink() and args.output_dir.stat().st_uid==os.geteuid()
        and not args.output_dir.stat().st_mode&0o077 and not any(args.output_dir.iterdir()),"NEW_PRIVATE_OUTPUT_REQUIRED")
    st=args.db.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o077 and 0<st.st_size<=128*1024*1024,"STATE_FILE")
    lock=os.open(args.db.parent/"worker.lock",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        ls=os.fstat(lock)
        require(stat.S_ISREG(ls.st_mode) and ls.st_uid==os.geteuid() and not ls.st_mode&0o077,"LOCK_FILE")
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise d.Stop("COLLECTOR_BUSY") from None
        now=dt.datetime.now(dt.timezone.utc)
        db=sqlite3.connect(args.db.absolute().as_uri()+"?mode=ro",uri=True,timeout=3)
        try:
            db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
            c,issuer,digest=selected(db,args.map,now)
        finally:db.close()
        require(w.get_queue(args.map)[1]==digest,"MAP_CHANGED")
        return fetch(c,issuer,args.output_dir,multi.Client(),now)
    finally:os.close(lock)
if __name__=="__main__":raise SystemExit(main())
