#!/usr/bin/env python3
"""Independent fundamental evidence ledger and fail-closed eligibility gate."""
import argparse
from collections import Counter
import datetime as dt
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import accounting as a
import accounting_extension as ext
import discovery as d
import normalization_preflight as n
import statements as s
import template_batch as batch

BASE=Path("/var/lib/portfolio-capital-audit")
EXPECTED={"1650595":"وبملت","1650044":"شپنا","1650540":"فملی",
    "1652056":"فایرا","1640349":"آلومینا","1587543":"دامین"}
PILOT={"1650595","1650044","1650540"}
def require(ok,reason):
    if not ok:raise d.Stop(reason)
def load(path):
    raw=n.read_fixed(path)
    return json.loads(raw),hashlib.sha256(raw).hexdigest()
def directory(path):
    st=path.lstat()
    require(stat.S_ISDIR(st.st_mode) and not st.st_mode&0o022,"UNSAFE_DIRECTORY")
    require(path.resolve()==path.absolute(),"DIRECTORY_SYMLINK")
    return path
def prior_pilot(base):
    candidates=[]
    paths=sorted(base.glob("codal-accounting-*"))
    require(len(paths)<=128,"PILOT_DIRECTORY_BUDGET")
    for path in paths:
        if not re.fullmatch(r"codal-accounting-[A-Za-z0-9]+",path.name):continue
        if not (path/"results/accounting-pilot.json").is_file():continue
        directory(path);directory(path/"results")
        report,digest=load(path/"results/accounting-pilot.json")
        if report.get("schema_version")!="capital.codal.accounting-pilot.1" or report.get("ranking_eligible") is not False:continue
        items=report.get("issuers",[])
        if len(items)!=3 or {x.get("tracing_no") for x in items}!=PILOT:continue
        if not all("facts" in x and "checks" in x for x in items):continue
        stamp=dt.datetime.fromisoformat(report["generated_at"])
        require(stamp.tzinfo is not None,"PILOT_TIMESTAMP")
        candidates.append((stamp,path/"results",report,digest))
    if not candidates:return None
    candidates.sort(key=lambda x:x[0],reverse=True)
    require(len(candidates)==1 or candidates[0][0]!=candidates[1][0] or candidates[0][3]==candidates[1][3],"PILOT_AMBIGUITY")
    return candidates[0][1:]
def compare_database(path,items):
    st=path.lstat()
    require(stat.S_ISREG(st.st_mode) and not st.st_mode&0o022 and 0<st.st_size<=32*1024*1024,"RESEARCH_DB_FILE")
    db=sqlite3.connect(path.absolute().as_uri()+"?mode=ro",uri=True,timeout=3)
    try:
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        require(db.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"SQLITE_INTEGRITY")
        require(not db.execute("PRAGMA foreign_key_check").fetchall(),"SQLITE_FOREIGN_KEYS")
        expected_reports=[];expected_facts=[];expected_checks=[];expected_ratios=[]
        for r in items:
            trace=r["tracing_no"]
            require(EXPECTED.get(trace)==r["symbol"] and r.get("ranking_eligible") is False,"REPORT_IDENTITY")
            expected_reports.append((trace,r["symbol"],r["issuer"],r["scope"],r["published_at"],r["period_end"],r["status"]))
            for metric,roles in r["facts"].items():
                for role,f in roles.items():
                    require(type(f["value"]) is int and f["tracing_no"]==trace
                        and re.fullmatch(r"[a-f0-9]{64}",f["html_sha256"])
                        and re.fullmatch(r"[A-Z]{1,4}[1-9][0-9]{0,5}",f["address"])
                        and f["unit"] in ("MILLION_IRR","IRR_PER_SHARE"),"FACT_PROVENANCE")
                    expected_facts.append((trace,metric,role,str(f["value"]),f["unit"],f["period"],f["sheet_id"],f["address"],f["html_sha256"],n.dump_key(f)))
            for c in r["checks"]:
                expected_checks.append((trace,c["name"],c["status"],n.dump_key(c)))
            for k,v in r["ratios"].items():expected_ratios.append((trace,k,v))
        for table,rows in (("reports",expected_reports),("facts",expected_facts),("checks",expected_checks),("ratios",expected_ratios)):
            actual=db.execute("SELECT * FROM "+table).fetchall()
            require(sorted(actual)==sorted(rows),"SQLITE_MANIFEST_MISMATCH_"+table)
        return {"reports":len(expected_reports),"facts":len(expected_facts),"checks":len(expected_checks),"ratios":len(expected_ratios)}
    finally:db.close()
def observation(facts,metric):
    f=facts.get(metric,{}).get("current")
    return f["value"] if f is not None and type(f.get("value")) is int else None
def quality(r,source,now):
    facts=r["facts"];checks=r["checks"];warnings=r.get("warnings",[])
    reasons=[]
    require(r.get("ranking_eligible") is False,"RANKING_FLAG")
    published=dt.datetime.fromisoformat(r["published_at"])
    require(published.tzinfo is not None and published<=now,"PUBLICATION_TIMESTAMP")
    if published.astimezone(s.TEHRAN).date()<s.cutoff(now):reasons.append("PUBLICATION_OUTSIDE_ACTIVE_WINDOW")
    if r["status"]!="INTERNAL_CHECKS_PASS" or not checks or any(c["status"]!="PASS" for c in checks) or warnings:
        reasons.append("ACCOUNTING_CHECKS_REVIEW")
    if r.get("audit_assurance")=="TITLE_COLUMN_CONFLICT_REVIEW":reasons.append("AUDIT_LABEL_CONFLICT")
    if r.get("official_isin_mapping_verified") is not True:reasons.append("OFFICIAL_ISIN_MAPPING_UNVERIFIED")
    if r.get("financial_values_verified") is not True:reasons.append("FINANCIAL_VALUES_UNVERIFIED")
    if r.get("restatement_chain_verified") is not True:reasons.append("RESTATEMENT_CHAIN_UNVERIFIED")
    if r.get("comparative_duration_verified") is not True:reasons.append("COMPARATIVE_DURATION_UNVERIFIED")
    if r.get("opening_balance_date_verified") is not True:reasons.append("OPENING_BALANCE_DATE_UNVERIFIED")
    if not source["raw_replay_this_run"]:reasons.append("RAW_REPLAY_NOT_PERFORMED_THIS_RUN")
    # No sector percentile or financial score until the complete model and inputs are independently validated.
    reasons.extend(["AUDITOR_ASSURANCE_NOT_INDEPENDENTLY_VERIFIED","SECTOR_MODEL_NOT_VALIDATED","POINT_IN_TIME_HISTORY_UNVERIFIED","VALUATION_PRICE_BASIS_UNVERIFIED"])
    p=observation(facts,"net_profit");cash=observation(facts,"operating_cash_flow")
    ca=observation(facts,"current_assets");cl=observation(facts,"current_liabilities")
    equity=observation(facts,"equity");assets=observation(facts,"assets");liab=observation(facts,"liabilities")
    cash_ok=all(any(c["name"]==k and c["status"]=="PASS" for c in checks)
        for k in ("cash_reconcile","cash_open_cross","cash_close_cross"))
    def positive(v):return None if v is None else v>0
    signals={"positive_net_profit":positive(p),"positive_equity":positive(equity),
        "positive_operating_cash_flow":positive(cash) if cash_ok else None,
        "operating_cash_flow_at_least_net_profit":cash>=p if cash_ok and cash is not None and p is not None and p>0 else None,
        "current_assets_cover_current_liabilities":ca>=cl if ca is not None and cl is not None and cl>0 and r["industry_model"]!="BANK" else None,
        "liabilities_exceed_assets":liab>assets if liab is not None and assets is not None and assets>0 else None}
    # These are descriptive observations, not scores, investment filters, or calibrated thresholds.
    return {"symbol":r["symbol"],"tracing_no":r["tracing_no"],"scope":r["scope"],"industry_model":r["industry_model"],
        "published_at":r["published_at"],"period_end":r["period_end"],"source":source,
        "accounting_status":r["status"],"audit_assurance":r.get("audit_assurance"),
        "checks_passed":sum(c["status"]=="PASS" for c in checks),"checks_total":len(checks),
        "descriptive_signals":signals,"unavailable_metrics":r.get("unavailable_metrics",[]),
        "fundamental_score":None,"score_status":"INSUFFICIENT_VERIFIED_EVIDENCE",
        "blocking_reasons":sorted(set(reasons)),"ranking_eligible":False,"decision":"NO_TRADE"}
def run(base,fayra,extension,raw_batch,out):
    now=dt.datetime.now(dt.timezone.utc)
    records=[];sources=[]
    def add(path,report,digest,raw_replayed):
        items=report["issuers"]
        counts=compare_database(path/"fundamental-research.sqlite3",items)
        src={"manifest_sha256":digest,"schema_version":report["schema_version"],"raw_replay_this_run":raw_replayed,
             "manifest_database_match":True,"counts":counts}
        sources.append(src)
        records.extend(quality(x,src,now) for x in items)
    # Rebuild the three recent reports directly from saved, hashed HTML.
    fr,fh=load(fayra/"financial-evidence.json")
    require(fr.get("decision")=="NO_TRADE" and fr.get("candidate",{}).get("tracing_no")=="1652056","FAYRA_SOURCE")
    f_out=out/"fayra-replay";f_out.mkdir(mode=0o700)
    batch.replay(fayra,f_out)
    add(fayra,fr,fh,True)
    er,eh=load(extension/"accounting-extension.json")
    require(er.get("schema_version")=="capital.codal.accounting-extension.1" and er.get("decision")=="NO_TRADE"
        and er.get("ranking_eligible") is False,"EXTENSION_SOURCE")
    e_out=out/"extension-replay";e_out.mkdir(mode=0o700)
    ext.run(raw_batch,e_out)
    replayed,_=load(e_out/"accounting-extension.json")
    require(replayed["issuers"]==er["issuers"],"EXTENSION_REPLAY_MISMATCH")
    add(extension,er,eh,True)
    # Earlier pilot: manifest/SQLite consistency only; not a new raw replay.
    old=prior_pilot(base)
    if old is not None:
        path,report,digest=old
        require(report.get("decision")=="NO_TRADE","PILOT_DECISION")
        add(path,report,digest,False)
        print("PRIOR_PILOT_SOURCE:",path,flush=True)
    traces=[x["tracing_no"] for x in records]
    require(len(traces)==len(set(traces)) and set(traces)<=set(EXPECTED),"DUPLICATE_REPORT")
    result={"schema_version":"capital.fundamental.quality-ledger.1","generated_at":now.isoformat(),
        "status":"RESEARCH_ONLY","decision":"NO_TRADE","ranking_eligible":False,"trade_actions_available":False,
        "score_model_validated":False,"financial_values_verified":False,"full_fundamental_analysis":False,
        "public_requests":0,"expected_reports":len(EXPECTED),"reports":len(records),
        "missing_traces":sorted(set(EXPECTED)-set(traces)),"raw_replayed_reports":sum(x["source"]["raw_replay_this_run"] for x in records),
        "scoring_eligible_reports":0,"sources":sources,"score_status_counts":dict(Counter(x["score_status"] for x in records)),
        "items":sorted(records,key=lambda x:x["tracing_no"])}
    d.write_new(out/"fundamental-quality.json",result)
    for x in result["items"]:print("FUNDAMENTAL_QUALITY:",json.dumps(x,ensure_ascii=False),flush=True)
    print("FUNDAMENTAL_LEDGER:",json.dumps({k:v for k,v in result.items() if k not in ("items","sources")},ensure_ascii=False),flush=True)
    return 0
def main():
    parser=argparse.ArgumentParser()
    for arg in ("fayra","extension","raw-batch","output-dir"):parser.add_argument("--"+arg,type=Path,required=True)
    args=parser.parse_args()
    base=directory(BASE)
    for path,kind in ((args.fayra,"financial-evidence"),(args.extension,"accounting-extension"),(args.raw_batch,"template-batch")):
        require(path.parent.parent==base and path.name=="results"
            and re.fullmatch("codal-"+kind+r"-[A-Za-z0-9]+",path.parent.name),"SOURCE_PATH")
        directory(path.parent);directory(path)
    out=directory(args.output_dir)
    require(out.stat().st_uid==os.geteuid() and not out.stat().st_mode&0o077 and not any(out.iterdir()),"NEW_PRIVATE_OUTPUT")
    return run(base,args.fayra,args.extension,args.raw_batch,out)
if __name__=="__main__":raise SystemExit(main())
