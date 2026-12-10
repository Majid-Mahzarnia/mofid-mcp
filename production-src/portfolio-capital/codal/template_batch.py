#!/usr/bin/env python3
"""Bounded evidence for two previously untested reporting layouts, plus offline replay."""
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

TARGETS=(("IRO1ALMN0001","1640349","STANDALONE","2026-09-22"),
         ("IRO1AMIN0001","1587543","CONSOLIDATED","2026-06-21"))
def require(ok,reason):
    if not ok:raise d.Stop(reason)
def select(db,map_path,now):
    plan=sp.plan(db,map_path,now)
    queue,digest=w.get_queue(map_path)
    require(digest==plan["map_sha256"],"MAP_CHANGED")
    mapping=json.loads(n.read_fixed(map_path))
    require(all(0<=(now-dt.datetime.fromisoformat(mapping[k])).total_seconds()<=7*86400
        for k in ("market_export_at","catalog_discovery_at")),"MAP_STALE")
    require(not db.execute("SELECT 1 FROM queue WHERE status LIKE 'BLOCKED%' OR status='RUNNING' LIMIT 1").fetchone(),"COLLECTOR_REVIEW")
    by={q["isin"]:q for q in queue};result=[]
    for isin,trace,scope,end in TARGETS:
        matches=[c for c in plan["reports"] if c["isin"]==isin and c["tracing_no"]==trace]
        require(len(matches)==1,"PINNED_REPORT_NOT_ELIGIBLE")
        c=matches[0]
        require(c["scope"]==scope and c["fiscal_end"]==end and c["period_months"]==6 and c["audit_title_label"]=="AUDITED","REPORT_SCOPE")
        result.append((c,by[isin]["issuer"]))
    return result,digest
def inspect(raw,c,issuer,sheet,kind,label):
    _,summary=multi.analyze(raw,sheet)
    require(summary["selected_sheet_verified"] and len(summary["selected_sheet_source"])==1
        and s.clean(summary["selected_sheet_source"][0]["text"])==s.clean(label),"SHEET_LABEL_MISMATCH")
    entry={"symbol":c["symbol"],"tracing_no":c["tracing_no"],"scope":c["scope"],"sheet_id":sheet,"kind":kind,
        "fiscal_end_title":c["fiscal_end"],"sha256":hashlib.sha256(raw).hexdigest(),"structure":summary}
    x=n.inspect_sheet(raw,entry)
    require(m.norm(a.page_value(x,"ctl00_txbSymbol"))==m.norm(c["symbol"])
        and m.norm(a.page_value(x,"ctl00_txbCompanyName"))==m.norm(issuer),"PAGE_IDENTITY_MISMATCH")
    period=s.shamsi(a.page_value(x,"ctl00_lblPeriodEndToDate"))
    require(period is not None and period.date().isoformat()==c["fiscal_end"]
        and a.page_value(x,"ctl00_lblPeriod")=="6 ماهه","PAGE_PERIOD_MISMATCH")
    return x
def collect(selected,out,client):
    require(client.count==0,"NEW_CLIENT_REQUIRED")
    require([(c["isin"],c["tracing_no"],c["scope"],c["fiscal_end"]) for c,_ in selected]==list(TARGETS),"PINNED_TARGETS")
    for c,issuer in selected:
        require(c["period_months"]==6 and c["audit_title_label"]=="AUDITED","REPORT_SCOPE")
        require(c["sheets"]==[{"sheet_id":i,"kind":k,"menu_label":l} for i,k,l in multi.SHEETS[c["scope"]]],"SHEET_PLAN")
    report={"schema_version":"capital.codal.template-batch.1","status":"LEXICAL_EVIDENCE_ONLY",
        "decision":"NO_TRADE","ranking_eligible":False,"financial_values_verified":False,
        "restatement_chain_verified":False,"official_isin_mapping_verified":False,
        "generated_at":dt.datetime.now(dt.timezone.utc).isoformat(),"reports":[]}
    d.write_new(out/"attempt.json",{"status":"STARTED","request_budget":6,"automatic_retry":False})
    try:
        for c,issuer in selected:
            group={"candidate":c,"issuer":issuer,"sheets":[]}
            report["reports"].append(group)
            for sheet,kind,label in multi.SHEETS[c["scope"]]:
                count=client.count
                require(count<6,"REQUEST_BUDGET")
                raw=client.get(c["decision_url"],sheet)
                require(client.count==count+1,"REQUEST_COUNT")
                stem="sheet-"+c["tracing_no"]+"-"+sheet
                s.save_bytes(out/(stem+".html"),raw)
                x=inspect(raw,c,issuer,sheet,kind,label)
                d.write_new(out/(stem+".lexical.json"),x)
                evidence={"sheet_id":sheet,"kind":kind,"sha256":x["sha256"],
                    "sheet_metadata":x["sheet_metadata"],"cells":sum(t["cell_count"] for t in x["tables"]),
                    "warnings":[t["warnings"] for t in x["tables"]],"unit":x["unit_source_text"],
                    "period":a.page_value(x,"ctl00_lblPeriodEndToDate"),
                    "columns":[{"column":col["column"],"headers":[h["value"] for h in col["headers"]],
                        "periods":[v["value"] for v in col["metadata"]["periodEndToDate"]],
                        "codes":[v["value"] for v in col["metadata"]["columnCode"]]} for col in x["tables"][0]["columns"]],
                    "rows":[{"row":row["row"],"label":row["label"],"code":row["label_code"]} for row in x["tables"][0]["row_map"]]}
                group["sheets"].append(evidence)
                print("TEMPLATE_EVIDENCE:",c["symbol"],kind,json.dumps(evidence,ensure_ascii=False),flush=True)
    except d.Stop as ex:
        report["status"]="STOPPED_INCOMPLETE";report["reason"]=str(ex)
    report["request_count"]=client.count
    d.write_new(out/"template-batch.json",report)
    print("TEMPLATE_BATCH:",report["status"],"REQUESTS:",client.count,
        "SHEETS:",sum(len(x["sheets"]) for x in report["reports"]),flush=True)
    return 0 if report["status"]=="LEXICAL_EVIDENCE_ONLY" else 2
def replay(prior,out):
    saved=json.loads(n.read_fixed(prior/"financial-evidence.json"))
    require(saved.get("schema_version")=="capital.codal.financial-evidence-extension.1"
        and saved.get("status")=="INTERNAL_CHECKS_PASS" and saved.get("ranking_eligible") is False
        and saved.get("financial_values_verified") is False,"REPLAY_SOURCE")
    c=saved["candidate"];issuer=saved["issuer"]
    require(c["isin"]=="IRO1ALIR0001" and c["tracing_no"]=="1652056" and c["scope"]=="CONSOLIDATED"
        and c["fiscal_end"]=="2026-09-22" and len(saved["sheets"])==3,"REPLAY_IDENTITY")
    sheets=[]
    for sheet,kind,label in multi.SHEETS["CONSOLIDATED"]:
        matches=[x for x in saved["sheets"] if x["sheet_id"]==sheet and x["kind"]==kind]
        require(len(matches)==1,"REPLAY_SHEET")
        stem="sheet-"+c["tracing_no"]+"-"+sheet
        raw=n.read_fixed(prior/(stem+".html"))
        require(hashlib.sha256(raw).hexdigest()==matches[0]["sha256"],"REPLAY_HASH")
        x=inspect(raw,c,issuer,sheet,kind,label)
        require(x==json.loads(n.read_fixed(prior/(stem+".lexical.json"))),"REPLAY_LEXICAL_MISMATCH")
        sheets.append(x)
    rebuilt=a.analyze_issuer(c["symbol"],sheets,c["published_at"],issuer_spec=(c["tracing_no"],issuer,"INDUSTRIAL_TEMPLATE_RESEARCH","CONSOLIDATED"))
    require(saved["issuers"]==[rebuilt],"REPLAY_ACCOUNTING_MISMATCH")
    d.write_new(out/"replay.json",{"status":"REPLAY_PASS","tracing_no":c["tracing_no"],"facts":sum(len(x) for x in rebuilt["facts"].values()),
        "checks":len(rebuilt["checks"]),"ratios":len(rebuilt["ratios"]),"public_requests":0,"ranking_eligible":False,"decision":"NO_TRADE"})
    print("FINANCIAL_REPLAY: PASS",flush=True)
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--map",type=Path,required=True)
    parser.add_argument("--db",type=Path,required=True)
    parser.add_argument("--output-dir",type=Path,required=True)
    parser.add_argument("--replay-source",type=Path,required=True)
    args=parser.parse_args()
    out=args.output_dir
    require(out.is_dir() and not out.is_symlink() and out.stat().st_uid==os.geteuid()
        and not out.stat().st_mode&0o077 and not any(out.iterdir()),"NEW_PRIVATE_OUTPUT_REQUIRED")
    st=args.db.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o077 and 0<st.st_size<=128*1024*1024,"STATE_FILE")
    replay(args.replay_source,out)
    lock=os.open(args.db.parent/"worker.lock",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        st=os.fstat(lock)
        require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o077,"LOCK_FILE")
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise d.Stop("COLLECTOR_BUSY") from None
        db=sqlite3.connect(args.db.absolute().as_uri()+"?mode=ro",uri=True,timeout=3)
        try:
            db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
            selected,digest=select(db,args.map,dt.datetime.now(dt.timezone.utc))
        finally:db.close()
        require(w.get_queue(args.map)[1]==digest,"MAP_CHANGED")
        return collect(selected,out,multi.Client())
    finally:os.close(lock)
if __name__=="__main__":raise SystemExit(main())
