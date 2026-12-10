#!/usr/bin/env python3
"""Three-issuer accounting pilot. No trading inputs, no universal taxonomy."""
import argparse
import datetime as dt
from decimal import Decimal, localcontext
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import unicodedata
import discovery as d
import statements as s
import multisheet as m
import normalization_preflight as n

VERSION="0.1.1-accounting-pilot"
PERIOD="1405/06/31"
PRIOR_FLOW="1404/06/31"
PRIOR_BALANCE="1404/12/29"
ISSUERS={"وبملت":("1650595","بانک ملت","BANK","STANDALONE"),"شپنا":("1650044","پالایش نفت اصفهان","REFINING","CONSOLIDATED"),"فملی":("1650540","ملی صنایع مس ایران","METALS","CONSOLIDATED")}
TEMPLATES={
 ("STANDALONE","INCOME"):("IncomeStatement","7",1),
 ("STANDALONE","BALANCE"):("BalanceSheet","4",0),
 ("STANDALONE","CASH_FLOW"):("CashFlow","4",9),
 ("CONSOLIDATED","INCOME"):("ConsolidatedIncomeStatement","0",13),
 ("CONSOLIDATED","BALANCE"):("ConsolidatedBalanceSheet","1",14),
 ("CONSOLIDATED","CASH_FLOW"):("ConsolidatedCashFlow","1",15)}
# Exact observed row label and code within a specific template; row positions also checked.
BANK={
 "INCOME":{"revenue":(9,98,"درآمد عملیاتی"),"deposit_interest_expense":(10,64,"هزینه سود سپرده‌ها"),
 "gross_profit":(11,99,"سود(زیان) ناخالص"),"operating_profit":(18,100,"سود(زیان) عملیاتی"),
 "pretax_profit":(22,27,"سود(زیان)عملیات در حال تداوم قبل از مالیات"),
 "tax":(23,103,"هزینه مالیات بر درآمد"),"continuing_profit":(24,29,"سود(زیان)خالص عملیات در حال تداوم"),
 "discontinued_profit":(26,83,"سود(زیان)خالص عملیات متوقف شده"),"net_profit":(27,31,"سود(زیان)خالص"),
 "eps_source":(34,53,"سود (زیان) خالص هر سهم– ریال"),"loan_income":(4,63,"درآمد تسهيلات اعطايي")},
 "BALANCE":{"cash":(4,3,"موجودی نقد"),"assets":(18,29,"جمع دارایی‌ها"),"liabilities":(30,29,"جمع بدهی‌ها"),
 "equity":(42,90,"جمع حقوق مالکانه"),"total_le":(43,100,"جمع بدهی‌ها و حقوق مالکانه"),"capital":(32,17,"سرمایه"),
 "customer_deposits":(21,93,"سپرده‌های مشتریان"),"government_loans":(7,68,"تسهیلات اعطایی و مطالبات از اشخاص دولتی"),
 "nongovernment_loans":(8,69,"تسهیلات اعطایی و مطالبات از اشخاص غیر دولتی")},
 "CASH_FLOW":{"cash_from_operations_before_tax":(4,46,"نقد حاصل از عملیات"),"operating_cash_flow":(6,None,"جریان خالص ورود (خروج) نقد حاصل از فعالیت‌های عملیاتی"),
 "cash_change":(38,28,"خالص افزایش (کاهش) در موجودی نقد"),"opening_cash":(39,77,"مانده موجودی نقد در ابتدای سال"),
 "closing_cash":(41,31,"مانده موجودی نقد در پایان سال")}}
IND={
 "INCOME":{"revenue":(4,3,"درآمدهای عملیاتی"),"cost_of_revenue":(5,4,"بهای تمام شده درآمدهای عملیاتی"),
 "gross_profit":(6,5,"سود(زیان) ناخالص"),"pretax_profit":(17,15,"سود(زیان) عملیات در حال تداوم قبل از مالیات"),
 "continuing_profit":(21,17,"سود(زیان) خالص عملیات در حال تداوم"),"discontinued_profit":(23,18,"سود (زیان) خالص عملیات متوقف شده"),
 "net_profit":(24,19,"سود(زیان) خالص"),"eps_source":(34,47,"سود (زیان) خالص هر سهم– ریال")},
 "BALANCE":{"cash":(20,3,"موجودی نقد"),"noncurrent_assets":(14,19,"جمع دارایی‌های غیرجاری"),
 "current_assets":(23,10,"جمع دارایی‌های جاری"),"assets":(24,36,"جمع دارایی‌ها"),
 "capital":(27,21,"سرمایه"),"parent_equity":(39,44,"حقوق مالکانه قابل انتساب به مالکان شرکت اصلی"),
 "equity":(41,46,"جمع حقوق مالکانه"),"noncurrent_liabilities":(48,18,"جمع بدهی‌های غیرجاری"),
 "current_liabilities":(58,12,"جمع بدهی‌های جاری"),"liabilities":(59,19,"جمع بدهی‌ها"),"total_le":(60,50,"جمع حقوق مالکانه و بدهی‌ها")},
 "CASH_FLOW":{"cash_from_operations_before_tax":(4,46,"نقد حاصل از عملیات"),
 "operating_cash_flow":(6,None,"جریان خالص ورود (خروج) نقد حاصل از فعالیت‌های عملیاتی"),
 "ppe_cash_purchase":(9,17,"پرداخت‌های نقدی برای خرید دارایی‌های ثابت مشهود"),
 "cash_change":(54,40,"خالص افزایش (کاهش) در موجودی نقد"),"opening_cash":(55,41,"مانده موجودی نقد در ابتدای سال"),
 "closing_cash":(57,43,"مانده موجودی نقد در پایان سال")}}
def label(x):
    # Normalize script variants/spacing only, retain meaningful words and punctuation.
    return "".join(c for c in unicodedata.normalize("NFKC",s.clean(x)).replace("ى","ی")
                   if not c.isspace() and unicodedata.category(c)!="Cf")
def require(ok,reason):
    if not ok:raise d.Stop(reason)
def page_value(x,key):
    vs=[a["text"] for a in x["page_metadata"] if a["id"]==key]
    require(len(vs)==1,"PAGE_METADATA_"+key)
    return vs[0]
def check_sheet(x,symbol,issuer,scope):
    kind=x["kind"];alias,version,code=TEMPLATES[scope,kind]
    meta=x["sheet_metadata"]
    require((meta.get("aliasName"),meta.get("versionNo"),meta.get("code"))==(alias,version,code),"TEMPLATE_UNSUPPORTED")
    require(x["sheet_id"]==str(code) and x["scope"]==scope,"SCOPE_MISMATCH")
    require(label(page_value(x,"ctl00_txbSymbol"))==label(symbol),"SYMBOL_MISMATCH")
    require(label(page_value(x,"ctl00_txbCompanyName"))==label(issuer),"COMPANY_MISMATCH")
    require(page_value(x,"ctl00_lblPeriodEndToDate")==PERIOD and page_value(x,"ctl00_lblPeriod")=="6 ماهه"
            and x["fiscal_end_title"]=="2026-09-22","PERIOD_MISMATCH")
    require(label("کلیه مبالغ درج شده به میلیون ریال می باشد") in [label(v) for v in x["unit_source_text"]],"UNIT_UNVERIFIED")
    require(all(not t["warnings"] for t in x["tables"]),"COORDINATE_WARNINGS")
    table=x["tables"][0]
    prior=PRIOR_BALANCE if kind=="BALANCE" else PRIOR_FLOW
    for col,date,code in ((2,PERIOD,2),(3,prior,3)):
        matches=[a for a in table["columns"] if a["column"]==col]
        require(len(matches)==1,"COLUMN_MISSING")
        c=matches[0]
        require(any(date in str(h["value"]) for h in c["headers"]),"COLUMN_HEADER_DATE")
        require([a["value"] for a in c["metadata"]["periodEndToDate"]]==[date],"COLUMN_PERIOD_METADATA")
        require([a["value"] for a in c["metadata"]["columnCode"]]==[code],"COLUMN_CODE_METADATA")
        require(True in [a["value"] for a in c["metadata"]["isVisible"]],"COLUMN_HIDDEN")
    return table,prior

def amount(table,spec,col,period,unit,source):
    row,code,name=spec
    rows=[r for r in table["row_map"] if r["row"]==row and label(r["label"])==label(name)
          and (code is None or r["label_code"]==code)]
    require(len(rows)==1,"ROW_MAPPING_"+name)
    cells=[c for c in table["cells"] if c["row"]==row and c["column"]==col]
    require(len(cells)==1,"VALUE_CELL_MISSING")
    c=cells[0];meta=c["metadata"]
    require(meta["cellGroupName"]=="Body" and meta["isVisible"] is True and meta["periodEndToDate"]==period
            and meta["columnCode"]==col,"VALUE_CELL_METADATA")
    require(meta["rowCode"]==rows[0]["label_code"],"VALUE_ROW_CODE_MISMATCH")
    require(c["lexical_status"]=="NUMBER" and re.fullmatch(r"-?\d{1,30}",c["decimal_source_units"] or ""),"INTEGER_VALUE_REQUIRED")
    return {"value":int(c["decimal_source_units"]),"unit":unit,"period":period,"address":c["address"],"label":rows[0]["label"],
            "row_code":rows[0]["label_code"],"column_code":meta["columnCode"],"sheet_id":source["sheet_id"],
            "tracing_no":source["tracing_no"],"html_sha256":source["sha256"],
            "comparative_as_published_in_current_report":col==3}

def equation(name,values,lhs,rhs):
    if lhs is None or rhs is None:return {"name":name,"status":"UNRESOLVED"}
    return {"name":name,"status":"PASS" if lhs==rhs else "FAIL","lhs":lhs,"rhs":rhs,"difference":lhs-rhs}
def ratios(facts,checks,industry):
    # Only output descriptive arithmetic when required core identities pass.
    if any(c["status"]!="PASS" for c in checks if not c["name"].startswith("cash_")):
        return {},["CORE_ACCOUNTING_IDENTITY_FAILED"]
    result={};missing=[]
    def v(k,p="current"):
        return facts.get(k,{}).get(p,{}).get("value")
    def ratio(key,a,b,scale=100,subtract=0):
        if a is None or b is None or b<=0:
            missing.append(key);return
        with localcontext() as ctx:
            ctx.prec=40
            result[key]=str((Decimal(a)*scale/Decimal(b)-subtract).quantize(Decimal("0.0001")))
    def growth(k):
        a,b=v(k),v(k,"comparative")
        ratio(k+"_nominal_growth_pct",a,b,100,100)
    for k in ("revenue","net_profit","eps_source"):growth(k)
    a,e,li,p=v("assets"),v("equity"),v("liabilities"),v("net_profit")
    ratio("liabilities_assets_pct",li,a);ratio("equity_assets_pct",e,a)
    for key,k in (("roa_six_month_pct","assets"),("roe_six_month_pct","equity")):
        c,b=v(k),v(k,"comparative")
        if c is not None and b is not None and p is not None and c>0 and b>0:ratio(key,p,c+b,200)
        else:missing.append(key)
    if industry=="BANK":
        ratio("customer_deposits_assets_pct",v("customer_deposits"),a)
        if v("government_loans") is not None and v("nongovernment_loans") is not None:
            ratio("reported_loans_and_claims_customer_deposits_pct",v("government_loans")+v("nongovernment_loans"),v("customer_deposits"))
        expense=v("deposit_interest_expense")
        ratio("deposit_interest_expense_loan_income_pct",-expense if expense is not None and expense<=0 else None,v("loan_income"))
        missing.extend(["regulatory_capital_adequacy","nonperforming_loan_ratio","net_interest_margin"])
    else:
        ratio("gross_margin_pct",v("gross_profit"),v("revenue"))
        ratio("net_margin_pct",p,v("revenue"))
        ratio("current_ratio",v("current_assets"),v("current_liabilities"),1)
        if v("current_assets") is not None and v("current_liabilities") is not None:
            result["working_capital_million_irr"]=str(v("current_assets")-v("current_liabilities"))
    # Net CFO (not gross cash from operations), only if cash reconciliation is complete.
    cash_checks=[c for c in checks if c["name"] in ("cash_reconcile","cash_open_cross","cash_close_cross")]
    if len(cash_checks)==3 and all(c["status"]=="PASS" for c in cash_checks):
        ratio("operating_cash_flow_net_profit_ratio",v("operating_cash_flow"),p,1)
        if industry!="BANK" and v("operating_cash_flow") is not None and v("ppe_cash_purchase") is not None and v("ppe_cash_purchase")<=0:
            result["cfo_less_ppe_purchase_million_irr"]=str(v("operating_cash_flow")+v("ppe_cash_purchase"))
    else:missing.append("cash_quality_ratios")
    return result,missing

def analyze_issuer(symbol,sheets,published,issuer_spec=None):
    trace,issuer,industry,scope=ISSUERS[symbol] if issuer_spec is None else issuer_spec
    require(industry in ("BANK","REFINING","METALS","INDUSTRIAL_TEMPLATE_RESEARCH"),"INDUSTRY_MODEL_UNSUPPORTED")
    mapping=BANK if industry=="BANK" else IND
    facts={};warnings=[];evidence=[];checks=[]
    for x in sheets:
        require(x["tracing_no"]==trace,"TRACE_MISMATCH")
        table,prior=check_sheet(x,symbol,issuer,scope)
        kind=x["kind"]
        for key,spec in mapping[kind].items():
            for col,date,role in ((2,PERIOD,"current"),(3,prior,"comparative")):
                try:facts.setdefault(key,{})[role]=amount(table,spec,col,date,"IRR_PER_SHARE" if key=="eps_source" else "MILLION_IRR",x)
                except d.Stop as ex:warnings.append({"fact":key,"role":role,"reason":str(ex)})
        if kind=="CASH_FLOW":
            # The actual intervening line must be identified, never infer it as the balancing residual.
            row=mapping[kind]["opening_cash"][0]+1
            r=next((v for v in table["row_map"] if v["row"]==row),None)
            if r:
                evidence.append({"cash_bridge_row":r})
                norm=label(r["label"])
                # Observed bank template omits the preposition "bar" in its FX label.
                bank_alias = industry=="BANK" and norm==label("تاثیر تغییرات نرخ ارز موجودی نقد")
                if bank_alias or re.fullmatch(r"(?:اثر|تاثیر|تأثیر)(?:تغییرات)?(?:تسعیر|نرخ)?(?:نرخ)?ارز(?:برموجودینقد)?",norm):
                    for col,date,role in ((2,PERIOD,"current"),(3,prior,"comparative")):
                        try:facts.setdefault("fx_cash_effect",{})[role]=amount(table,(row,r["label_code"],r["label"]),col,date,"MILLION_IRR",x)
                        except d.Stop as ex:warnings.append({"fact":"fx_cash_effect","role":role,"reason":str(ex)})
            if "fx_cash_effect" not in facts:warnings.append({"fact":"fx_cash_effect","reason":"EXPLICIT_BRIDGE_LABEL_REVIEW"})
    def val(k,p="current"):return facts.get(k,{}).get(p,{}).get("value")
    def add(*vs):return sum(vs) if all(v is not None for v in vs) else None
    for p,suffix in (("current","current"),("comparative","prior")):
        def v(k):return val(k,p)
        checks.extend([equation("balance_"+suffix,facts,v("assets"),add(v("liabilities"),v("equity"))),
                       equation("total_le_"+suffix,facts,v("assets"),v("total_le")),
                       equation("gross_"+suffix,facts,v("gross_profit"),add(v("revenue"),v("deposit_interest_expense" if industry=="BANK" else "cost_of_revenue"))),
                       equation("net_"+suffix,facts,v("net_profit"),add(v("continuing_profit"),v("discontinued_profit")))])
        if industry!="BANK":
            checks.extend([equation("asset_split_"+suffix,facts,v("assets"),add(v("current_assets"),v("noncurrent_assets"))),
                           equation("liability_split_"+suffix,facts,v("liabilities"),add(v("current_liabilities"),v("noncurrent_liabilities")))])
        else:checks.append(equation("tax_"+suffix,facts,v("continuing_profit"),add(v("pretax_profit"),v("tax"))))
    checks.extend([equation("cash_open_cross",facts,val("opening_cash"),val("cash","comparative")),
                   equation("cash_close_cross",facts,val("closing_cash"),val("cash")),
                   equation("cash_reconcile",facts,val("closing_cash"),add(val("opening_cash"),val("cash_change"),val("fx_cash_effect")))])
    result,missing=ratios(facts,checks,industry)
    return {"symbol":symbol,"issuer":issuer,"tracing_no":trace,"industry_model":industry,"scope":scope,
            "published_at":published,"period_end":PERIOD,"status":"INTERNAL_CHECKS_PASS" if all(c["status"]=="PASS" for c in checks) and not warnings else "PARTIAL_OR_FAILED_CHECKS",
            "checks":checks,"facts":facts,"ratios":result,"unavailable_metrics":missing,"warnings":warnings,"cash_bridge_evidence":evidence,
            "page_identity_matched":True,"official_isin_mapping_verified":False,"audit_assurance":"INTERIM_REVIEW_TITLE_LABEL_ONLY",
            "restatement_chain_verified":False,"ranking_eligible":False}

def write_db(path,report):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600);os.close(fd)
    db=sqlite3.connect(path)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            db.executescript("""CREATE TABLE reports(trace TEXT PRIMARY KEY,symbol TEXT NOT NULL,issuer TEXT NOT NULL,scope TEXT NOT NULL,published_at TEXT NOT NULL,period_end TEXT NOT NULL,status TEXT NOT NULL);
CREATE TABLE facts(trace TEXT REFERENCES reports(trace),metric TEXT,role TEXT,value TEXT,unit TEXT,period TEXT,sheet_id TEXT,address TEXT,html_sha256 TEXT,provenance_json TEXT,PRIMARY KEY(trace,metric,role));
CREATE TABLE checks(trace TEXT REFERENCES reports(trace),name TEXT,status TEXT,evidence_json TEXT,PRIMARY KEY(trace,name));
CREATE TABLE ratios(trace TEXT REFERENCES reports(trace),name TEXT,value TEXT,PRIMARY KEY(trace,name));""")
            for r in report["issuers"]:
                if "facts" not in r:continue
                trace=r["tracing_no"]
                db.execute("INSERT INTO reports VALUES(?,?,?,?,?,?,?)",(trace,r["symbol"],r["issuer"],r["scope"],r["published_at"],r["period_end"],r["status"]))
                for k,roles in r["facts"].items():
                    for role,f in roles.items():
                        db.execute("INSERT INTO facts VALUES(?,?,?,?,?,?,?,?,?,?)",(trace,k,role,str(f["value"]),f["unit"],f["period"],f["sheet_id"],f["address"],f["html_sha256"],n.dump_key(f)))
                for c in r["checks"]:db.execute("INSERT INTO checks VALUES(?,?,?,?)",(trace,c["name"],c["status"],n.dump_key(c)))
                for k,v in r["ratios"].items():db.execute("INSERT INTO ratios VALUES(?,?,?)",(trace,k,v))
        require(db.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"SQLITE_INTEGRITY")
        require(not db.execute("PRAGMA foreign_key_check").fetchall(),"SQLITE_FOREIGN_KEYS")
        return {t:db.execute("SELECT COUNT(*) FROM "+t).fetchone()[0] for t in ("reports","facts","checks","ratios")}
    finally:db.close()

def run(preflight,multi,statement,out):
    saved=json.loads(n.read_fixed(preflight/"normalization-preflight.json"))
    manifest=json.loads(n.read_fixed(multi/"multisheet-pilot.json"))
    original=json.loads(n.read_fixed(statement/"statement-pilot.json"))
    require(saved.get("schema_version")=="capital.codal.normalization-preflight.1" and saved.get("status")=="LEXICAL_EVIDENCE_ONLY" and saved.get("total_cells")==2542,"PREFLIGHT_REQUIRED")
    require(manifest.get("schema_version")=="capital.codal.multisheet.1" and manifest.get("status")=="PILOT_ONLY" and len(manifest["sheets"])==9,"MULTISHEET_REQUIRED")
    require(original.get("schema_version")=="capital.codal.statement-pilot.1" and original.get("status")=="PILOT_ONLY","STATEMENT_REQUIRED")
    rebuilt=[]
    for e in manifest["sheets"]:
        require(e["tracing_no"] in {i[0] for i in ISSUERS.values()} and e["sheet_id"] in ("0","1","9","13","14","15"),"SOURCE_ID")
        name="sheet-"+e["tracing_no"]+"-"+e["sheet_id"]+".html"
        rebuilt.append(n.inspect_sheet(n.read_fixed(multi/name),e))
    require(rebuilt==saved["sheets"],"PREFLIGHT_REBUILD_MISMATCH")
    report={"schema_version":"capital.codal.accounting-pilot.1","version":VERSION,
            "generated_at":dt.datetime.now(dt.timezone.utc).isoformat(),"status":"RESEARCH_ONLY","decision":"NO_TRADE",
            "trade_actions_available":False,"ranking_eligible":False,"external_requests":0,"issuers":[]}
    for symbol,(trace,issuer,industry,scope) in ISSUERS.items():
        group=[x for x in rebuilt if x["symbol"]==symbol]
        orig=[a for a in original["samples"] if a.get("symbol")==symbol and a.get("status")=="HTML_STRUCTURE_EXTRACTED"]
        require(len(orig)==1 and orig[0]["candidate"]["tracing_no"]==trace,"ORIGINAL_TRACE")
        c=orig[0]["candidate"]
        require(c["scope"]==scope and c["fiscal_end"]=="2026-09-22" and label(c["company_name"])==label(issuer),"ORIGINAL_IDENTITY")
        require(len(group)==3 and {x["kind"] for x in group}=={"INCOME","BALANCE","CASH_FLOW"},"GROUP_INCOMPLETE")
        published=dt.datetime.fromisoformat(c["published_at"])
        now=dt.datetime.now(dt.timezone.utc)
        require(published.tzinfo is not None and published<=now and published.astimezone(s.TEHRAN).date()>=s.cutoff(now),"PUBLICATION_OUTSIDE_SCOPE")
        try:r=analyze_issuer(symbol,group,c["published_at"])
        except d.Stop as ex:r={"symbol":symbol,"tracing_no":trace,"status":"REJECTED","reason":str(ex),"ranking_eligible":False}
        report["issuers"].append(r)
    report["sqlite_counts"]=write_db(out/"fundamental-research.sqlite3",report)
    d.write_new(out/"accounting-pilot.json",report)
    for r in report["issuers"]:
        print(json.dumps({k:v for k,v in r.items() if k not in ("facts","cash_bridge_evidence")},ensure_ascii=False))
        for a in r.get("cash_bridge_evidence",[]):
            row=a["cash_bridge_row"]
            print("CASH_BRIDGE:",r["symbol"],row["label"],json.dumps([{"address":x["address"],"value":x["value"]} for x in row["values"][:3]],ensure_ascii=False))
    print("SQLITE_INTEGRITY: PASS",report["sqlite_counts"])
    print("CODAL_ACCOUNTING_PILOT: RESEARCH_ONLY; NO_TRADE")
    return 0 if all(r["status"]=="INTERNAL_CHECKS_PASS" for r in report["issuers"]) else 2
def main():
    p=argparse.ArgumentParser()
    for arg in ("preflight","multi","statement","output-dir"):p.add_argument("--"+arg,type=Path,required=True)
    a=p.parse_args()
    require(a.output_dir.is_dir() and not a.output_dir.is_symlink() and not any(a.output_dir.iterdir()),"NEW_OUTPUT_DIRECTORY_REQUIRED")
    return run(a.preflight,a.multi,a.statement,a.output_dir)
if __name__=="__main__":raise SystemExit(main())
