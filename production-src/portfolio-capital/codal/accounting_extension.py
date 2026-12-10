#!/usr/bin/env python3
"""Offline accounting extension for two observed layouts. No ranking or assurance inference."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import stat
import accounting as a
import discovery as d
import multisheet as multi
import normalization_preflight as n
import template_batch as batch

# Exact observed template versions, dates, and sheet hashes from the controlled pilot.
SPECS={
 "1640349":{"isin":"IRO1ALMN0001","symbol":"آلومینا","scope":"STANDALONE","end":"2026-09-22",
    "period":"1405/06/31","flow":"1404/06/31","balance":"1404/12/29",
    "templates":(("IncomeStatement","0",1),("BalanceSheet","1",0),("CashFlow","1",9)),
    "hashes":("276513f58cb20728eb6f0e39f6f6a2d0b4385f7406786919b508c35905b4d533",
      "efda3b7e1564937aa9c9d4997c1761c5638b98376fbc4399a5d248657af9f268",
      "7664da4bbab64088fd244ed894927eb439b67b8e00a3724fe26f3a11b1175a13")},
 "1587543":{"isin":"IRO1AMIN0001","symbol":"دامین","scope":"CONSOLIDATED","end":"2026-06-21",
    "period":"1405/03/31","flow":"1404/06/31","balance":"1404/09/30",
    "templates":(("ConsolidatedIncomeStatement","0",13),("ConsolidatedBalanceSheet","1",14),("ConsolidatedCashFlow","1",15)),
    "hashes":("256e16bcd80dae757f1150c50de557d46c8df9ad20ccb8827e5c892b3fa37ed2",
      "985c817e4e0038f28223e231ed226ac51b6ff702f6b8946a80bf1286fd29b836",
      "399d31d82f56affbcd29c62a4d06d11702144274ba489fa5a0de7b43ed9912bf")}}
KINDS=("INCOME","BALANCE","CASH_FLOW")
STANDALONE={
 "INCOME":{"revenue":(4,3,"درآمدهای عملیاتی"),"cost_of_revenue":(5,4,"بهای تمام شده درآمدهای عملیاتی"),
    "gross_profit":(6,5,"سود(زیان) ناخالص"),"operating_profit":(11,9,"سود(زیان) عملیاتی"),
    "pretax_profit":(14,13,"سود(زیان) عملیات در حال تداوم قبل از مالیات"),
    "continuing_profit":(18,15,"سود(زیان) خالص عملیات در حال تداوم"),
    "discontinued_profit":(20,21,"سود (زیان) خالص عملیات متوقف شده"),
    "net_profit":(21,17,"سود(زیان) خالص"),"eps_source":(28,41,"سود (زیان) خالص هر سهم – ریال")},
 "BALANCE":{"cash":(18,4,"موجودی نقد"),"noncurrent_assets":(12,19,"جمع دارایی‌های غیرجاری"),
    "current_assets":(21,11,"جمع دارایی‌های جاری"),"assets":(22,33,"جمع دارایی‌ها"),
    "capital":(25,21,"سرمایه"),"equity":(35,39,"جمع حقوق مالکانه"),
    "noncurrent_liabilities":(42,18,"جمع بدهی‌های غیرجاری"),"current_liabilities":(52,12,"جمع بدهی‌های جاری"),
    "liabilities":(53,19,"جمع بدهی‌ها"),"total_le":(54,43,"جمع حقوق مالکانه و بدهی‌ها")},
 "CASH_FLOW":{"cash_from_operations_before_tax":(4,56,"نقد حاصل از عملیات"),
    "operating_cash_flow":(6,5,"جریان خالص ورود (خروج) نقد حاصل از فعالیت‌های عملیاتی"),
    "ppe_cash_purchase":(9,16,"پرداخت‌های نقدی برای خرید دارایی‌های ثابت مشهود"),
    "cash_change":(44,36,"خالص افزایش (کاهش) در موجودی نقد"),"opening_cash":(45,37,"مانده موجودی نقد در ابتدای سال"),
    "fx_cash_effect":(46,38,"تاثیر تغییرات نرخ ارز"),"closing_cash":(47,39,"مانده موجودی نقد در پایان سال")}}
CONSOLIDATED={kind:dict(rows) for kind,rows in a.IND.items()}
CONSOLIDATED["CASH_FLOW"]["operating_cash_flow"]=(6,5,"جریان خالص ورود (خروج) نقد حاصل از فعالیت‌های عملیاتی")
CONSOLIDATED["CASH_FLOW"]["fx_cash_effect"]=(56,42,"تاثیر تغییرات نرخ ارز")
CONSOLIDATED["INCOME"]["operating_profit"]=(11,9,"سود(زیان) عملیاتی")

def require(ok,reason):
    if not ok:raise d.Stop(reason)
def column(table,col,period):
    matches=[c for c in table["columns"] if c["column"]==col]
    require(len(matches)==1,"COLUMN_MISSING")
    c=matches[0]
    require(any(period in str(h["value"]) for h in c["headers"]),"COLUMN_HEADER_DATE")
    require([v["value"] for v in c["metadata"]["periodEndToDate"]]==[period],"COLUMN_PERIOD_METADATA")
    require([v["value"] for v in c["metadata"]["columnCode"]]==[col],"COLUMN_CODE_METADATA")
    require(True in [v["value"] for v in c["metadata"]["isVisible"]],"COLUMN_HIDDEN")
    return [h["value"] for h in c["headers"]]
def audit_header(headers):
    labels=[a.label(h) for h in headers if isinstance(h,str)]
    if a.label("جهت ارائه به حسابرس") in labels:return "SUBMITTED_TO_AUDITOR"
    if a.label("حسابرسی شده") in labels and a.label("حسابرسی نشده") not in labels:return "AUDITED_COLUMN_LABEL"
    return "UNKNOWN_OR_UNAUDITED"
def comparability(spec):
    return "SAME_END_DATE_PRIOR_YEAR_DURATION_UNVERIFIED" if spec["period"][5:]==spec["flow"][5:] else "FISCAL_END_MISMATCH"
def safe_ratios(facts,checks):
    # Do not interpret restated comparison columns as independent same-period history.
    current={key:{"current":roles["current"]} for key,roles in facts.items() if "current" in roles}
    result,missing=a.ratios(current,checks,"INDUSTRIAL_TEMPLATE_RESEARCH")
    forbidden=("revenue_nominal_growth_pct","net_profit_nominal_growth_pct","eps_source_nominal_growth_pct","roa_six_month_pct","roe_six_month_pct")
    for key in forbidden:result.pop(key,None)
    return result,sorted(set(missing)|set(forbidden))

def analyze(c,issuer,sheets):
    trace=c["tracing_no"];spec=SPECS[trace]
    mapping=STANDALONE if spec["scope"]=="STANDALONE" else CONSOLIDATED
    require(len(sheets)==3 and {x["kind"] for x in sheets}==set(KINDS),"GROUP_INCOMPLETE")
    facts={};warnings=[];headers={};checks=[]
    for x in sheets:
        kind=x["kind"];idx=KINDS.index(kind);alias,version,code=spec["templates"][idx]
        meta=x["sheet_metadata"]
        require((meta.get("aliasName"),meta.get("versionNo"),meta.get("code"))==(alias,version,code),"TEMPLATE_UNSUPPORTED")
        require(x["tracing_no"]==trace and x["scope"]==spec["scope"] and x["sheet_id"]==str(code) and x["sha256"]==spec["hashes"][idx],"SHEET_IDENTITY")
        require(a.label("کلیه مبالغ درج شده به میلیون ریال می باشد") in [a.label(v) for v in x["unit_source_text"]],"UNIT_UNVERIFIED")
        require(all(not t["warnings"] for t in x["tables"]),"COORDINATE_WARNINGS")
        table=x["tables"][0];prior=spec["balance"] if kind=="BALANCE" else spec["flow"]
        current_headers=column(table,2,spec["period"])
        prior_headers=column(table,3,prior)
        headers[kind]={"current":current_headers,"comparative":prior_headers,"current_audit_label":audit_header(current_headers)}
        for key,row in mapping[kind].items():
            for col,date,role in ((2,spec["period"],"current"),(3,prior,"comparative")):
                try:facts.setdefault(key,{})[role]=a.amount(table,row,col,date,"IRR_PER_SHARE" if key=="eps_source" else "MILLION_IRR",x)
                except d.Stop as ex:warnings.append({"fact":key,"role":role,"reason":str(ex)})
    def val(k,p="current"):return facts.get(k,{}).get(p,{}).get("value")
    def add(*vs):return sum(vs) if all(v is not None for v in vs) else None
    for role,suffix in (("current","current"),("comparative","prior")):
        def v(k):return val(k,role)
        checks.extend([a.equation("balance_"+suffix,facts,v("assets"),add(v("liabilities"),v("equity"))),
            a.equation("total_le_"+suffix,facts,v("assets"),v("total_le")),
            a.equation("gross_"+suffix,facts,v("gross_profit"),add(v("revenue"),v("cost_of_revenue"))),
            a.equation("net_"+suffix,facts,v("net_profit"),add(v("continuing_profit"),v("discontinued_profit"))),
            a.equation("asset_split_"+suffix,facts,v("assets"),add(v("current_assets"),v("noncurrent_assets"))),
            a.equation("liability_split_"+suffix,facts,v("liabilities"),add(v("current_liabilities"),v("noncurrent_liabilities")))])
    checks.extend([a.equation("cash_open_cross",facts,val("opening_cash"),val("cash","comparative")),
        a.equation("cash_close_cross",facts,val("closing_cash"),val("cash")),
        a.equation("cash_reconcile",facts,val("closing_cash"),add(val("opening_cash"),val("cash_change"),val("fx_cash_effect")))])
    ratios,missing=safe_ratios(facts,checks)
    audit_review=any(x["current_audit_label"]!="AUDITED_COLUMN_LABEL" for x in headers.values())
    internal_ok=all(x["status"]=="PASS" for x in checks) and not warnings
    return {"symbol":c["symbol"],"issuer":issuer,"isin":spec["isin"],"tracing_no":trace,
        "scope":spec["scope"],"industry_model":"INDUSTRIAL_TEMPLATE_RESEARCH",
        "published_at":c["published_at"],"period_end":spec["period"],
        "status":"INTERNAL_CHECKS_PASS" if internal_ok else "PARTIAL_OR_FAILED_CHECKS",
        "audit_assurance":"TITLE_COLUMN_CONFLICT_REVIEW" if audit_review else "TITLE_AND_COLUMN_LABEL_ONLY",
        "comparability":comparability(spec),"comparative_duration_verified":False,"opening_balance_date_verified":False,
        "column_evidence":headers,"checks":checks,"facts":facts,"ratios":ratios,"unavailable_metrics":missing,
        "warnings":warnings,"page_identity_matched":True,"official_isin_mapping_verified":False,
        "financial_values_verified":False,"restatement_chain_verified":False,"ranking_eligible":False}

def run(source,out):
    saved=json.loads(n.read_fixed(source/"template-batch.json"))
    require(saved.get("schema_version")=="capital.codal.template-batch.1" and saved.get("status")=="LEXICAL_EVIDENCE_ONLY"
        and saved.get("request_count")==6 and saved.get("ranking_eligible") is False
        and saved.get("financial_values_verified") is False,"BATCH_SOURCE")
    groups=saved["reports"]
    require(len(groups)==2 and {g["candidate"]["tracing_no"] for g in groups}==set(SPECS),"BATCH_TARGETS")
    report={"schema_version":"capital.codal.accounting-extension.1","generated_at":dt.datetime.now(dt.timezone.utc).isoformat(),
        "status":"RESEARCH_ONLY","decision":"NO_TRADE","ranking_eligible":False,"financial_values_verified":False,
        "restatement_chain_verified":False,"official_isin_mapping_verified":False,"public_requests":0,"issuers":[]}
    for group in groups:
        c=group["candidate"];issuer=group["issuer"];trace=c["tracing_no"];spec=SPECS[trace]
        require((c["isin"],c["symbol"],c["scope"],c["fiscal_end"])==(spec["isin"],spec["symbol"],spec["scope"],spec["end"])
            and c["period_months"]==6 and c["audit_title_label"]=="AUDITED" and len(group["sheets"])==3,"REPORT_IDENTITY")
        sheets=[]
        for sheet,kind,label in multi.SHEETS[spec["scope"]]:
            matches=[x for x in group["sheets"] if x["sheet_id"]==sheet and x["kind"]==kind]
            require(len(matches)==1,"BATCH_SHEET")
            stem="sheet-"+trace+"-"+sheet;raw=n.read_fixed(source/(stem+".html"))
            require(hashlib.sha256(raw).hexdigest()==matches[0]["sha256"]==spec["hashes"][KINDS.index(kind)],"PINNED_HTML_HASH")
            x=batch.inspect(raw,c,issuer,sheet,kind,label)
            require(x==json.loads(n.read_fixed(source/(stem+".lexical.json"))),"LEXICAL_REPLAY_MISMATCH")
            sheets.append(x)
        result=analyze(c,issuer,sheets)
        report["issuers"].append(result)
        print("ACCOUNTING_EXTENSION:",json.dumps({k:v for k,v in result.items() if k not in ("facts","column_evidence")},ensure_ascii=False),flush=True)
    report["sqlite_counts"]=a.write_db(out/"fundamental-research.sqlite3",report)
    d.write_new(out/"accounting-extension.json",report)
    print("ACCOUNTING_EXTENSION_REPLAY: PASS",report["sqlite_counts"],flush=True)
    print("RANKING_ELIGIBLE: FALSE; PUBLIC_REQUESTS: 0",flush=True)
    return 0
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--source",type=Path,required=True)
    parser.add_argument("--output-dir",type=Path,required=True)
    args=parser.parse_args();out=args.output_dir
    require(out.is_dir() and not out.is_symlink() and out.stat().st_uid==os.geteuid()
        and not out.stat().st_mode&0o077 and not any(out.iterdir()),"NEW_PRIVATE_OUTPUT_REQUIRED")
    return run(args.source,out)
if __name__=="__main__":raise SystemExit(main())
