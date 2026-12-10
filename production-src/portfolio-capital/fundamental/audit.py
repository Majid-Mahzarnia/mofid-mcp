#!/usr/bin/env python3
"""Independent fundamental evidence inventory and descriptive peer research.

No external requests, account data, scoring, orders, financial statement
inference or alteration of existing database / capital engine.
"""
import argparse
import calendar
from collections import Counter,defaultdict
from contextlib import closing
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import statistics
import tempfile
from zoneinfo import ZoneInfo

VERSION="0.1.0-research"
TEHRAN=ZoneInfo("Asia/Tehran")
DB=Path("/home/mofid-agent/database/market.db")
ISIN=re.compile(r"[A-Z0-9]{12}\Z")
KEY=re.compile(r"[A-Za-z][A-Za-z0-9_]{0,79}\Z")
FIELDS=("eps","pe","gpe","dpsValue","floatPercent","averageVolume30","averageVolume90","averageVolume360")
FUNDS={"COMMODITY_FUND","EQUITY_FUND","FIXED_INCOME_FUND","FUND_OF_FUNDS","MIXED_FUND","REAL_ESTATE_FUND","SECTOR_FUND"}
REQUIRED_STATEMENTS=("income_statement","balance_sheet","cash_flow_statement","fiscal_period_alignment","published_at","auditor_status","restatement_history")
INDUSTRY_REQUIREMENTS={
    "BANKING":["net_interest_income","net_interest_margin","capital_adequacy","nonperforming_loan_ratio","loan_loss_provisions"],
    "INSURANCE":["combined_ratio","claims_ratio","solvency_ratio","investment_income"],
    "INVESTMENT_HOLDING":["verified_nav","portfolio_composition","holding_discount","debt"],
    "MANUFACTURING":["revenue","gross_margin","operating_margin","cash_conversion","capacity_utilization","unit_cost"],
    "REFINING_PETROCHEMICAL":["feedstock_cost","product_prices","sales_volume","export_fx","margin"],
    "MINING_METALS":["production_volume","unit_cost","commodity_price","export_fx","margin"],
    "GENERAL_EQUITY":["revenue_growth","operating_margin","roe","roa","debt","operating_cash_flow","free_cash_flow","earnings_quality"],
}
MAX_UNIVERSE=10000
MAX_CACHE_BYTES=262144
MAX_TOTAL_CACHE_BYTES=128*1024*1024
MAX_HISTORY_ROWS=500000
MIN_PEERS=10 # descriptive coverage floor, not validation or buy threshold

def num(x):return type(x) in (int,float) and math.isfinite(x)
def val(x):return float(x) if num(x) else None
def ratio(a,b,scale=1):
    if not num(a) or not num(b) or b==0:return None
    r=a/b*scale
    return round(r,6) if num(r) else None
def months_before(d,n):
    y,m=divmod(d.year*12+d.month-1-n,12)
    return d.replace(year=y,month=m+1,day=min(d.day,calendar.monthrange(y,m+1)[1]))
def stamp(value):
    try:
        x=dt.datetime.fromisoformat(value)
        return x if x.tzinfo is not None else None
    except (TypeError,ValueError,AttributeError):return None
def classify(isin,group):
    if group=="EQUITY":return "PRIMARY_EQUITY_CANDIDATE" if isin.endswith("1") else "EQUITY_IDENTITY_REVIEW"
    if group in FUNDS:return "FUND_RESEARCH"
    return "OTHER_ASSET_IDENTITY_REVIEW"
def fund_requirements(group):
    if group=="FIXED_INCOME_FUND":return ["yield_to_maturity","duration","credit_quality","distribution_policy","verified_nav"]
    if group=="COMMODITY_FUND":return ["verified_nav","premium_discount","underlying_exposure","tracking_error","fees"]
    return ["verified_nav","premium_discount","holdings","tracking_error","fees"]

def parse_cache(isin,fetched,raw,now):
    if raw is None:return "NO_FINANCIAL_DATA",None,None
    if not isinstance(raw,str) or len(raw.encode("utf-8"))>MAX_CACHE_BYTES:return "INVALID_PAYLOAD",None,None
    try:
        p=json.loads(raw);d=p.get("data")
        if p.get("isSuccess") is not True or not isinstance(d,dict) or d.get("symbolIsin")!=isin:
            return "INVALID_PAYLOAD",None,None
    except (TypeError,ValueError,AttributeError,RecursionError):return "INVALID_PAYLOAD",None,None
    age=now.timestamp()-fetched if num(fetched) else None
    return ("FRESH_CACHE" if num(age) and 0<=age<86400 else "STALE_OR_INVALID_CACHE_TIME"),d,age

def audit_symbol(u,cache,history,now):
    isin,symbol,group,sector=u
    identity=classify(isin,group)
    fetched,raw=cache if cache is not None else (None,None)
    status,d,age=parse_cache(isin,fetched,raw,now)
    item={"isin":isin,"symbol":symbol,"asset_group":group,"sector_code":sector if type(sector) is int else None,
          "identity":identity,"identity_inferred":True,"cache_status":status,"cache_age_seconds":round(age,3) if num(age) else None,
          "full_financial_statement_analysis":False,"point_in_time_verified":False,"fundamental_score":None,
          "industry_profile":"UNMAPPED_OFFICIAL_SECTOR_REQUIRED" if identity=="PRIMARY_EQUITY_CANDIDATE" else "ASSET_SPECIFIC_MODEL_REQUIRED",
          "decision":"NO_TRADE","actionable":False,"metrics":{},"warnings":[]}
    if identity=="FUND_RESEARCH":item["required_asset_fields"]=fund_requirements(group)
    elif identity=="PRIMARY_EQUITY_CANDIDATE":item["required_statement_fields"]=list(REQUIRED_STATEMENTS)
    if d is None:
        item["status"]=status
        return item,d
    m={k:val(d.get(k)) for k in FIELDS}
    fiscal=d.get("fiscalYear")
    m["fiscal_year_source_label"]=fiscal if isinstance(fiscal,str) and re.fullmatch(r"[0-9/\- ]{1,32}",fiscal) else None
    # Source ratios only: no independently verified IRR/share unit or fiscal reconciliation.
    eps,pe,gpe,dps=[m[k] for k in ("eps","pe","gpe","dpsValue")]
    positive=eps is not None and eps>0 and pe is not None and pe>0
    if identity=="PRIMARY_EQUITY_CANDIDATE":
        m["earnings_yield_percent_indicative"]=ratio(100,pe) if positive else None
        m["source_group_pe_discount_percent"]=round((1-pe/gpe)*100,6) if positive and gpe is not None and gpe>0 and num((1-pe/gpe)*100) else None
        m["implied_price_source_units"]=round(eps*pe,6) if positive and num(eps*pe) else None
        m["indicative_dps_eps_percent"]=ratio(dps,eps,100) if positive and dps is not None and dps>=0 else None
        # History is a series of provider snapshots, not fiscal-year earnings.
        values=[x[1] for x in history if num(x[1])]
        m["eps_snapshot_observations"]=len(values)
        m["distinct_observed_eps_values"]=len(set(values))
        m["first_observed_eps"]=values[0] if values else None
        m["last_observed_eps"]=values[-1] if values else None
        m["observed_eps_change_percent"]=ratio(values[-1]-values[0],values[0],100) if len(values)>=2 and values[0]>0 else None
        m["eps_observations_are_not_fiscal_growth"]=True
        if not positive:item["warnings"].append("POSITIVE_EPS_AND_PE_REQUIRED_FOR_RATIO_RESEARCH")
        if m["indicative_dps_eps_percent"] is not None and m["indicative_dps_eps_percent"]>100:item["warnings"].append("DPS_EPS_PERIOD_ALIGNMENT_REQUIRED")
        item["warnings"].extend(["FISCAL_PERIOD_AND_PRICE_BASIS_UNVERIFIED","NO_AUDITED_STATEMENTS","NO_EARNINGS_QUALITY_VALIDATION"])
        item["status"]="FRESH_RATIO_RESEARCH_ONLY" if status=="FRESH_CACHE" and positive else "RATIO_DATA_NOT_READY"
    else:
        item["status"]="ASSET_SPECIFIC_MODEL_REQUIRED"
        # Provider EPS/P/E fields are not an appropriate fund model.
        m={}
    item["metrics"]=m
    return item,d

def analyze(db_path,now):
    cutoff=months_before(now.astimezone(TEHRAN).date(),6)
    with closing(sqlite3.connect(db_path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        universe=db.execute("""SELECT u.isin,u.symbol,u.asset_group,i.sector FROM market_universe u
          LEFT JOIN instruments i ON i.isin=u.isin ORDER BY u.isin LIMIT ?""",(MAX_UNIVERSE+1,)).fetchall()
        if not 1<=len(universe)<=MAX_UNIVERSE:raise ValueError("UNIVERSE_BUDGET")
        if any(not isinstance(u[0],str) or not ISIN.fullmatch(u[0]) for u in universe):raise ValueError("INVALID_UNIVERSE_IDENTITY")
        size=db.execute("""SELECT COALESCE(SUM(length(CAST(f.payload_json AS BLOB))),0) FROM financial_cache f
           JOIN market_universe u ON u.isin=f.isin""").fetchone()[0]
        if size>MAX_TOTAL_CACHE_BYTES:raise ValueError("CACHE_BUDGET")
        cache={r[0]:r[1:] for r in db.execute("""SELECT f.isin,f.fetched_epoch,
            CASE WHEN length(CAST(f.payload_json AS BLOB))<=? THEN f.payload_json ELSE '' END
            FROM financial_cache f JOIN market_universe u ON u.isin=f.isin""",(MAX_CACHE_BYTES,))}
        # SQL coarse date restriction followed by exact timezone-aware cutoff;
        # only observations within six months are used.
        histories=defaultdict(list)
        count=0
        for isin,when,eps in db.execute("""SELECT h.isin,h.snapshot_time,h.eps
            FROM financial_history h JOIN market_universe u ON u.isin=h.isin
            WHERE h.snapshot_time>=? ORDER BY h.isin,h.snapshot_time LIMIT ?""",
            ((cutoff-dt.timedelta(days=1)).isoformat(),MAX_HISTORY_ROWS+1)):
            count+=1
            if count>MAX_HISTORY_ROWS:raise ValueError("HISTORY_BUDGET")
            t=stamp(when)
            if t and t<=now and t.astimezone(TEHRAN).date()>=cutoff and num(eps):histories[isin].append((t,eps))
        nav_counts=dict(db.execute("SELECT status,COUNT(*) FROM fund_nav_observations GROUP BY status"))
        db.rollback()
    items={};field_types=defaultdict(Counter);groups=defaultdict(Counter);peers=defaultdict(list)
    fingerprint=hashlib.sha256()
    for u in universe:
        isin=u[0]
        history=sorted(histories.get(isin,[]))
        item,d=audit_symbol(u,cache.get(isin),history,now)
        items[isin]=item
        groups[u[2]][item["status"]]+=1
        if d is not None:
            for k,v in d.items():
                if isinstance(k,str) and KEY.fullmatch(k):
                    field_types[k]["present"]+=1
                    field_types[k]["numeric" if num(v) else "null" if v is None else "string" if isinstance(v,str) else "boolean" if isinstance(v,bool) else "object" if isinstance(v,dict) else "array" if isinstance(v,list) else "other"]+=1
        if item["status"]=="FRESH_RATIO_RESEARCH_ONLY" and type(u[3]) is int and u[3]>0:
            peers[u[3]].append(item)
        fingerprint.update(json.dumps(item,ensure_ascii=False,allow_nan=False,sort_keys=True).encode()+b"\n")
    sector_summary={}
    for sector,rows in sorted(peers.items()):
        pe=[x["metrics"]["pe"] for x in rows]
        median=statistics.median(pe) if len(pe)>=MIN_PEERS else None
        sector_summary[str(sector)]={"fresh_positive_eps_pe_members":len(pe),"median_pe":median,
              "min_peers_for_description":MIN_PEERS,"official_sector_mapping_verified":False,
              "fiscal_period_comparability_verified":False,"ranking_eligible":False}
        for item in rows:
            own=item["metrics"]["pe"]
            item["sector_peer_research"]={"status":"DESCRIPTIVE_ONLY" if median is not None else "INSUFFICIENT_PEERS",
               "peer_count_including_self":len(rows),"sector_median_pe":median,
               "relative_to_median_percent":round((1-own/median)*100,6) if median is not None and num((1-own/median)*100) else None,
               "is_valuation_target":False}
    return {"schema_version":"capital.fundamental.1","model_version":VERSION,"generated_at":now.isoformat(),
       "status":"RESEARCH_ONLY","decision":"NO_TRADE","trade_actions_available":False,"universe":len(items),
       "history_scope":{"maximum_calendar_months":6,"from_date":cutoff.isoformat(),"through_date":now.astimezone(TEHRAN).date().isoformat()},
       "source_fingerprint":fingerprint.hexdigest(),"cache_status_counts":dict(Counter(x["cache_status"] for x in items.values())),
       "status_counts":dict(Counter(x["status"] for x in items.values())),
       "identity_counts":dict(Counter(x["identity"] for x in items.values())),
       "asset_group_status_counts":{k:dict(v) for k,v in sorted(groups.items())},
       "financial_payload_field_inventory":{k:dict(v) for k,v in sorted(field_types.items())},
       "sector_peer_research":sector_summary,"nav_observation_status_counts":nav_counts,
       "nav_values_verified":False,"codal_statements_collected":False,"full_fundamental_analysis":False,
       "industry_requirements_catalog":INDUSTRY_REQUIREMENTS,"official_sector_mapping_verified":False,
       "financial_statement_requirements":list(REQUIRED_STATEMENTS),"symbols":items,
       "limitations":["Provider payload identity and cache age are not audited accounting facts","No verified Codal statements or fiscal publication timeline","Peer medians are descriptive current-universe ratios, not comparable audited earnings or price targets","No NAV values verified","No fundamental score or trading authorization"]}

def write_report(path,data):
    if path.name!="fundamental-audit.json" or path.exists() or path.is_symlink():raise ValueError("NEW_INDEPENDENT_OUTPUT_REQUIRED")
    fd,tmp=tempfile.mkstemp(prefix=".fundamental-",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            os.fchmod(f.fileno(),0o600)
            json.dump(data,f,ensure_ascii=False,allow_nan=False,separators=(",",":"))
            f.flush();os.fsync(f.fileno())
            if f.tell()>32*1024*1024:raise ValueError("REPORT_BUDGET")
        os.link(tmp,path)
    finally:
        os.unlink(tmp)
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--db",type=Path,default=DB)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    d=analyze(a.db,dt.datetime.now(dt.timezone.utc))
    write_report(a.output,d)
    print(json.dumps({k:v for k,v in d.items() if k not in ("symbols","industry_requirements_catalog")},ensure_ascii=False,allow_nan=False))
    print("CAPITAL_FUNDAMENTAL_EVIDENCE_AUDIT: PASS (research only)")
if __name__=="__main__":main()
