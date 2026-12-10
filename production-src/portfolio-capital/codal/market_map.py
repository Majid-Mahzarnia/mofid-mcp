#!/usr/bin/env python3
"""Market-wide issuer candidate inventory and offline collection queue.
No official ISIN inference, network calls, trading signals, or scheduled work.
"""
import argparse
from collections import Counter,defaultdict
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import unicodedata
import discovery as d
import normalization_preflight as n

VERSION="0.1.1-market-map"
FUNDS={"COMMODITY_FUND","EQUITY_FUND","FIXED_INCOME_FUND","FUND_OF_FUNDS","MIXED_FUND","REAL_ESTATE_FUND","SECTOR_FUND"}
PILOT={"وبملت","شپنا","فملی","فولاد"}
def norm(x):
    if not isinstance(x,str):return ""
    return "".join(c for c in unicodedata.normalize("NFKC",x).replace("ي","ی").replace("ك","ک").replace("ى","ی")
        if not c.isspace() and unicodedata.category(c)!="Cf")
def require(ok,reason):
    if not ok:raise d.Stop(reason)
def public_text(x):
    return x if isinstance(x,str) and len(x)<=500 else None
def export(path,out):
    rows=d.market_universe(path)
    require(len({r[0] for r in rows})==len(rows),"DUPLICATE_MARKET_ISIN")
    data={"schema_version":"capital.codal.market-universe.1","generated_at":dt.datetime.now(dt.timezone.utc).isoformat(),
        "rows":[{"isin":r[0],"symbol":public_text(r[1]),"company":public_text(r[2]),"asset_group":public_text(r[3]),
                 "sector_source":r[4] if type(r[4]) in (int,str) else None} for r in rows]}
    d.write_new(out,data)
    print("PUBLIC_MARKET_EXPORT:",len(rows))
def candidate_catalog(companies,industries):
    require(isinstance(companies,list) and 1<=len(companies)<=20000,"COMPANIES_SCHEMA")
    require(isinstance(industries,list) and 1<=len(industries)<=1000,"INDUSTRIES_SCHEMA")
    groups=defaultdict(list)
    for x in industries:
        require(isinstance(x,dict) and type(x.get("Id")) is int and public_text(x.get("Name")) and norm(x["Name"]),"INDUSTRY_SCHEMA")
        groups[x["Id"]].append(x["Name"])
    index=defaultdict(list);ids=Counter();invalid=Counter()
    for x in companies:
        require(isinstance(x,dict),"COMPANY_RECORD_SCHEMA")
        symbol=public_text(x.get("sy"));name=public_text(x.get("n"));ident=x.get("i")
        if type(ident) not in (int,str) or not re.fullmatch(r"[0-9]{1,20}",str(ident)):
            invalid["INVALID_ID"]+=1;ident=None
        else:ident=str(ident);ids[ident]+=1
        if not norm(symbol):
            invalid["MISSING_SYMBOL"]+=1;continue
        row={"catalog_id_source":ident,"symbol_source":symbol,"name_source":name,
             "industry_id_source":x.get("IG") if type(x.get("IG")) is int else None,
             "RT_source":d.safe_scalar(x.get("RT")),"st_source":d.safe_scalar(x.get("st")),"t_source":d.safe_scalar(x.get("t"))}
        labels=groups.get(row["industry_id_source"],[])
        row["industry_name_source"]=labels[0] if len(labels)==1 else None
        row["industry_candidates_source"]=labels
        row["industry_status"]="UNIQUE_CATALOG_ID" if len(labels)==1 else "AMBIGUOUS_INDUSTRY_ID" if labels else "UNMAPPED_INDUSTRY_ID"
        index[norm(symbol)].append(row)
    return index,ids,groups,dict(invalid)
def map_rows(rows,companies,industries):
    require(isinstance(rows,list) and 1<=len(rows)<=10000,"MARKET_SCHEMA")
    require(all(isinstance(x,dict) and isinstance(x.get("isin"),str) and d.ISIN.fullmatch(x["isin"]) for x in rows),"MARKET_ISIN")
    require(len({x["isin"] for x in rows})==len(rows),"DUPLICATE_MARKET_ISIN")
    index,ids,groups,invalid=candidate_catalog(companies,industries)
    primary=Counter(norm(x.get("symbol")) for x in rows if x.get("asset_group")=="EQUITY" and x["isin"].endswith("1"))
    result=[];queue=[]
    for x in sorted(rows,key=lambda a:a["isin"]):
        isin=x["isin"];symbol=norm(x.get("symbol"));name=norm(x.get("company"));group=x.get("asset_group")
        options=index.get(symbol,[]) if symbol else []
        identity=("PRIMARY_EQUITY_CANDIDATE" if isin.endswith("1") else "EQUITY_IDENTITY_REVIEW") if group=="EQUITY" else "FUND_RESEARCH" if group in FUNDS else "OTHER_ASSET_IDENTITY_REVIEW"
        chosen=None;state="NO_CATALOG_MATCH"
        if not symbol:state="MISSING_MARKET_SYMBOL"
        elif len(options)>1:state="AMBIGUOUS_CATALOG_SYMBOL"
        elif len(options)==1:
            c=options[0]
            if not c["catalog_id_source"] or ids[c["catalog_id_source"]]!=1:state="CATALOG_ID_REVIEW"
            elif not name or not norm(c["name_source"]):state="SYMBOL_ONLY_NAME_MISSING"
            elif name!=norm(c["name_source"]):state="SYMBOL_ONLY_NAME_MISMATCH"
            else:state="EXACT_SYMBOL_AND_NAME_CANDIDATE";chosen=c
        # The catalogue has no verified ISIN field. Matching names is evidence, not proof.
        if identity=="PRIMARY_EQUITY_CANDIDATE" and primary[symbol]!=1:
            state="AMBIGUOUS_MARKET_PRIMARY";chosen=None
        ready=bool(chosen and identity=="PRIMARY_EQUITY_CANDIDATE" and chosen["industry_name_source"])
        route="METADATA_DISCOVERY_PENDING" if ready else "FUND_MODEL_REQUIRED" if identity=="FUND_RESEARCH" else "INDUSTRY_REVIEW" if chosen and identity=="PRIMARY_EQUITY_CANDIDATE" else "IDENTITY_REVIEW"
        item={**x,"identity":identity,"match_status":state,"catalog_candidate_count":len(options),
              "catalog_candidates":options[:20],"catalog_candidates_truncated":len(options)>20,
              "candidate":chosen,"collection_route":route,"official_isin_mapping_verified":False,
              "ranking_eligible":False}
        result.append(item)
        if ready:queue.append({"isin":isin,"symbol":x["symbol"],"catalog_id_source":chosen["catalog_id_source"],
            "status":"PENDING_METADATA","priority":0 if symbol in PILOT else 1,
            "next_page":1,"complete_six_month_coverage":False,"request_count":0,"last_error":None})
    queue.sort(key=lambda a:(a["priority"],a["isin"]))
    return result,queue,{"catalog_rows":len(companies),"industry_rows":len(industries),"industry_distinct_ids":len(groups),"industry_duplicate_ids":{str(k):v for k,v in sorted(groups.items()) if len(v)>1},
        "catalog_unmapped_industry_ids":dict(Counter(str(x.get("IG")) for x in companies if type(x.get("IG")) is not int or x["IG"] not in groups)),
        "catalog_ambiguous_industry_ids":dict(Counter(str(x.get("IG")) for x in companies if type(x.get("IG")) is int and len(groups.get(x["IG"],[]))>1)),
        "primary_industry_status_counts":dict(Counter(x["candidate"]["industry_status"] for x in result if x["identity"]=="PRIMARY_EQUITY_CANDIDATE" and x["candidate"])),
        "catalog_invalid":invalid,
        "catalog_duplicate_ids":sum(v>1 for v in ids.values()),"identity_counts":dict(Counter(x["identity"] for x in result)),
        "match_counts":dict(Counter(x["match_status"] for x in result)),
        "route_counts":dict(Counter(x["collection_route"] for x in result)),
        "primary_match_counts":dict(Counter(x["match_status"] for x in result if x["identity"]=="PRIMARY_EQUITY_CANDIDATE"))}
def write_db(path,rows,queue,metadata):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600);os.close(fd)
    db=sqlite3.connect(path)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript("""CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE universe(isin TEXT PRIMARY KEY,symbol TEXT,asset_group TEXT,identity TEXT,match_status TEXT,collection_route TEXT,evidence_json TEXT NOT NULL);
CREATE TABLE collection_queue(isin TEXT PRIMARY KEY REFERENCES universe(isin),symbol TEXT NOT NULL,catalog_id_source TEXT NOT NULL,status TEXT NOT NULL,priority INTEGER NOT NULL,next_page INTEGER NOT NULL,request_count INTEGER NOT NULL,complete_six_month_coverage INTEGER NOT NULL,last_error TEXT);
CREATE INDEX queue_order ON collection_queue(status,priority,isin);""")
        with db:
            db.executemany("INSERT INTO metadata VALUES(?,?)",[(k,n.dump_key(v)) for k,v in metadata.items()])
            db.executemany("INSERT INTO universe VALUES(?,?,?,?,?,?,?)",[(x["isin"],x["symbol"],x["asset_group"],x["identity"],x["match_status"],x["collection_route"],n.dump_key(x)) for x in rows])
            db.executemany("INSERT INTO collection_queue VALUES(?,?,?,?,?,?,?,?,?)",[(x["isin"],x["symbol"],x["catalog_id_source"],x["status"],x["priority"],x["next_page"],x["request_count"],int(x["complete_six_month_coverage"]),x["last_error"]) for x in queue])
        require(db.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"SQLITE_INTEGRITY")
        require(not db.execute("PRAGMA foreign_key_check").fetchall(),"SQLITE_FOREIGN_KEYS")
        return {"universe":db.execute("SELECT COUNT(*) FROM universe").fetchone()[0],
                "queue":db.execute("SELECT COUNT(*) FROM collection_queue").fetchone()[0]}
    finally:db.close()
def run(source,universe,out):
    blobs={name:n.read_fixed(source/name) for name in ("codal-discovery.json","response-01.json","response-02.json")}
    u=n.read_fixed(universe);manifest=json.loads(blobs["codal-discovery.json"]);market=json.loads(u)
    require(manifest.get("schema_version")=="capital.codal.discovery.1" and manifest.get("status")=="DISCOVERY_ONLY","DISCOVERY_REQUIRED")
    require(market.get("schema_version")=="capital.codal.market-universe.1","MARKET_EXPORT_REQUIRED")
    for endpoint,name in (("v1/companies","response-01.json"),("v1/IndustryGroup","response-02.json")):
        require(sum(x.get("endpoint")==endpoint and x.get("local_response")==name and x.get("status")=="RESPONSE_RECEIVED" for x in manifest["requests"])==1,"CATALOG_MANIFEST_MISMATCH")
    rows,queue,counts=map_rows(market["rows"],json.loads(blobs["response-01.json"]),json.loads(blobs["response-02.json"]))
    metadata={"schema_version":"capital.codal.market-map.1","version":VERSION,
        "generated_at":dt.datetime.now(dt.timezone.utc).isoformat(),"market_export_at":market["generated_at"],
        "catalog_discovery_at":manifest["generated_at"],"local_file_sha256":{k:hashlib.sha256(v).hexdigest() for k,v in blobs.items()}|
            {"market_export":hashlib.sha256(u).hexdigest()},"decision":"NO_TRADE","ranking_eligible":False,
        "official_isin_mapping_verified":False,"external_requests":0,"queue_execution_enabled":False,
        "complete_six_month_coverage":False,"status":"OFFLINE_CANDIDATE_MAP_ONLY"}
    db_counts=write_db(out/"market-collection-research.sqlite3",rows,queue,metadata)
    report={**metadata,**counts,"sqlite_counts":db_counts,"universe":len(rows),"queue_count":len(queue),
       "rows":rows,"queue":queue}
    d.write_new(out/"market-map.json",report)
    summary={k:v for k,v in report.items() if k not in ("rows","queue")}
    summary["pilot_symbols"]=[{k:x[k] for k in ("symbol","isin","company","match_status","collection_route","candidate","catalog_candidate_count")} for x in rows if norm(x["symbol"]) in PILOT and x["identity"]=="PRIMARY_EQUITY_CANDIDATE"]
    summary["primary_review_examples"]=[{"symbol":x["symbol"],"market_company":x["company"],"match_status":x["match_status"],
        "catalog_names":[c["name_source"] for c in x["catalog_candidates"][:3]]} for x in rows if x["identity"]=="PRIMARY_EQUITY_CANDIDATE" and not x["candidate"]][:12]
    print(json.dumps(summary,ensure_ascii=False,allow_nan=False))
    print("SQLITE_INTEGRITY: PASS",db_counts)
    print("CODAL_MARKET_MAP: PASS; OFFLINE; NO_TRADE; QUEUE_NOT_EXECUTED")
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--db",type=Path,default=d.DB)
    p.add_argument("--export-universe",type=Path)
    p.add_argument("--source",type=Path);p.add_argument("--universe",type=Path);p.add_argument("--output-dir",type=Path)
    a=p.parse_args()
    if a.export_universe:
        export(a.db,a.export_universe);return
    require(a.source and a.universe and a.output_dir and a.output_dir.is_dir() and not a.output_dir.is_symlink() and not any(a.output_dir.iterdir()),"NEW_OUTPUT_DIRECTORY_REQUIRED")
    run(a.source,a.universe,a.output_dir)
if __name__=="__main__":main()
