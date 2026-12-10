#!/usr/bin/env python3
"""Offline source evidence audit; never promotes provisional flows or raw chart candidates."""
import argparse
from collections import Counter,defaultdict
from contextlib import closing
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import engine as e
import market_context as m

MAX_FILE=25*1024*1024
MAX_BYTES=128*1024*1024
MAX_DIRS=256
MAX_SAMPLES=10000
FLOW_STATUS="PROVISIONAL_SYMBOL_OBSERVATION"
CHART_PATH="/apigateway/api/v1/charts/history"

def require(ok,reason):
    if not ok:raise ValueError(reason)
def read_json(path,limit):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o077 and 0<st.st_size<=limit,"PRIVATE_SOURCE_FILE_REQUIRED")
        raw=f.read(limit+1)
        require(len(raw)<=limit,"SOURCE_FILE_BUDGET")
    return json.loads(raw),hashlib.sha256(raw).hexdigest(),len(raw)
def directory(path):
    st=path.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o022 and path.resolve()==path.absolute(),"PRIVATE_SOURCE_DIRECTORY_REQUIRED")
def flow_review(row,symbol,now):
    isin,observed,day,status,raw=row
    t=m.stamp(observed)
    if t is None or t>now or m.iso_day(day) is None or day>t.astimezone(e.TEHRAN).date().isoformat():
        return None,"TIMESTAMP_REVIEW"
    if status!=FLOW_STATUS:return None,"STATUS_REVIEW"
    try:p=json.loads(raw)
    except (ValueError,TypeError,RecursionError):return None,"PAYLOAD_REVIEW"
    if not isinstance(p,dict):return None,"PAYLOAD_REVIEW"
    if p.get("isin")!=isin or p.get("trade_date")!=day or p.get("symbol")!=symbol or p.get("status")!=FLOW_STATUS:
        return None,"SYMBOL_OR_DATE_MISMATCH"
    identity=p.get("identity_evidence")
    if not isinstance(identity,dict) or identity.get("selected_symbol")!=symbol or identity.get("expected_isin")!=isin or identity.get("fullinfo_response_isin")!=isin or identity.get("component_changed") is not True or identity.get("component_stable") is not True or p.get("identity_validation")!="CORRELATED_UI_AND_FULLINFO":
        return None,"CORRELATION_EVIDENCE_MISSING"
    if p.get("flow_timestamp_verified") is not False:return None,"UNEXPECTED_TIMESTAMP_FLAG"
    values=[p.get(k) for k in m.FIELDS]
    # Reuse numeric, source precision, and ratio checks without promoting stored status.
    value,reason=m.flow_value((isin,observed,day,"MOFID","VALID",*values,raw),now)
    if value is None:return None,reason
    return {"isin":isin,"symbol":symbol,"observed_at":observed,"trade_date":day,
        "metrics":{k:value[k] for k in m.FIELDS},"status":"CORRELATED_PROVISIONAL_ONLY",
        "component_identity_verified":False,"flow_timestamp_verified":False,"session_final_verified":False,
        "ranking_eligible":False},None
def chart_contract(record):
    if record.get("source")!="chart_history":return None,"OTHER_SOURCE"
    if record.get("path")!=CHART_PATH or record.get("method")!="GET":return None,"ENDPOINT_REVIEW"
    metadata=record.get("request_metadata")
    query=metadata.get("query") if isinstance(metadata,dict) else None
    if not isinstance(query,dict):return None,"QUERY_UNAVAILABLE"
    if query.get("resolution")!="D":return None,"NOT_DAILY"
    adjusted=query.get("adjusted")
    if adjusted not in ("true","false"):return None,"ADJUSTMENT_UNSPECIFIED"
    isin=query.get("symbol")
    if not isinstance(isin,str) or not e.ISIN.fullmatch(isin):return None,"SYMBOL_UNVERIFIED"
    file=record.get("file")
    if not isinstance(file,str) or not re.fullmatch(r"[0-9]{3,}-chart_history\.json",file):return None,"FILE_REVIEW"
    return {"isin":isin,"adjusted_requested":adjusted=="true","file":file},None
def chart_rows(chart,today):
    require(isinstance(chart,dict) and chart.get("s")=="ok","CHART_STATUS")
    keys=("t","o","h","l","c","v")
    require(all(isinstance(chart.get(k),list) for k in keys),"CHART_FIELDS")
    lengths={len(chart[k]) for k in keys}
    require(len(lengths)==1 and 0<next(iter(lengths))<=2000,"CHART_LENGTH")
    rows=list(zip(*(chart[k] for k in keys)))
    require(all(type(row[0]) is int and row[0]>0 for row in rows) and all(a[0]<b[0] for a,b in zip(rows,rows[1:])),"TIMESTAMP_ORDER")
    return e.validated_rows(rows,today)
def capture_audit(root,universe,now):
    counts=Counter();candidates=[];used=0
    if not root.exists():return {"status":"ARCHIVE_NOT_FOUND","counts":{},"candidates":[]}
    directory(root)
    dirs=sorted(p for p in root.iterdir() if re.fullmatch(r"[0-9]{8}-[0-9]{6}",p.name))
    require(len(dirs)<=MAX_DIRS,"ARCHIVE_DIRECTORY_BUDGET")
    for folder in dirs:
        directory(folder)
        manifest=folder/"manifest.json"
        if not manifest.exists():counts["MANIFEST_MISSING"]+=1;continue
        data,sha,size=read_json(manifest,min(MAX_FILE,MAX_BYTES-used))
        used+=size
        require(isinstance(data,dict),"MANIFEST_OBJECT")
        if data.get("provider")!="MOFID" or data.get("mode")!="READ_ONLY_MARKET_COLLECTION" or data.get("run_id")!=folder.name:
            counts["MANIFEST_CONTRACT_REVIEW"]+=1;continue
        sources=data.get("sources")
        require(isinstance(sources,list) and len(sources)<=1000,"MANIFEST_SOURCE_BUDGET")
        for record in sources:
            require(isinstance(record,dict),"SOURCE_RECORD")
            c,reason=chart_contract(record)
            if c is None:
                if reason!="OTHER_SOURCE":counts[reason]+=1
                continue
            counts["ADJUSTED_REQUEST" if c["adjusted_requested"] else "RAW_REQUEST"]+=1
            if c["adjusted_requested"]:continue
            if c["isin"] not in universe:counts["RAW_OUTSIDE_PRIMARY_UNIVERSE"]+=1;continue
            stamp=m.stamp(record.get("captured_at"))
            if stamp is None or stamp>now:counts["CAPTURE_TIMESTAMP_REVIEW"]+=1;continue
            try:
                chart,digest,size=read_json(folder/c["file"],min(MAX_FILE,MAX_BYTES-used))
                used+=size
                require(record.get("bytes")==size,"MANIFEST_SIZE_MISMATCH")
                rows=chart_rows(chart,now.astimezone(e.TEHRAN).date())
                cutoff=e.months_before(now.astimezone(e.TEHRAN).date(),6).isoformat()
                current=[r for r in rows if r[0]>=cutoff]
                candidates.append({"isin":c["isin"],"run_id":folder.name,"file":c["file"],"manifest_sha256":sha,
                    "file_sha256":digest,"captured_at":record["captured_at"],"completed_rows":len(rows),
                    "in_window_rows":len(current),"first_date":rows[0][0] if rows else None,"last_date":rows[-1][0] if rows else None,
                    "status":"RAW_REQUEST_RESPONSE_CANDIDATE_ONLY","raw_basis_verified":False,"ranking_eligible":False})
                counts["STRUCTURALLY_VALID_RAW_CANDIDATE"]+=1
            except (ValueError,TypeError,OverflowError,OSError,AttributeError) as ex:
                counts["RAW_RESPONSE_REVIEW"]+=1
    return {"status":"ARCHIVE_INSPECTED","directories":len(dirs),"bytes_read":used,"counts":dict(counts),"candidates":candidates}
def run(db_path,archive,now):
    with closing(sqlite3.connect(db_path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        universe=dict(db.execute("SELECT isin,symbol FROM market_universe WHERE asset_group='EQUITY' AND substr(isin,-1)='1' ORDER BY isin LIMIT 10001"))
        require(0<len(universe)<=10000 and all(e.ISIN.fullmatch(x) for x in universe),"UNIVERSE")
        counts=dict(db.execute("SELECT c.adjusted,COUNT(*) FROM daily_candles c JOIN market_universe u ON c.isin=u.isin WHERE u.asset_group='EQUITY' AND substr(u.isin,-1)='1' GROUP BY c.adjusted"))
        rows=db.execute("""SELECT f.isin,f.observed_at,f.trade_date,f.status,
            CASE WHEN length(CAST(f.payload_json AS BLOB))<=65536 THEN f.payload_json ELSE NULL END
            FROM money_flow_symbol_samples f JOIN market_universe u ON f.isin=u.isin
            WHERE u.asset_group='EQUITY' AND substr(u.isin,-1)='1'
            ORDER BY f.isin,f.observed_at LIMIT ?""",(MAX_SAMPLES+1,)).fetchall()
        require(len(rows)<=MAX_SAMPLES,"FLOW_SAMPLE_BUDGET")
        db.rollback()
    cutoff=e.months_before(now.astimezone(e.TEHRAN).date(),6).isoformat()
    statuses=Counter();valid=[];dates=Counter()
    for row in rows:
        value,reason=flow_review(row,universe[row[0]],now)
        if value is None:statuses[reason]+=1;continue
        if value["trade_date"]<cutoff:statuses["OUTSIDE_WINDOW"]+=1;continue
        statuses[value["status"]]+=1;valid.append(value);dates[value["trade_date"]]+=1
    archive_result=capture_audit(archive,universe,now)
    return {"schema_version":"capital.source-readiness.1","generated_at":now.isoformat(),
        "status":"RESEARCH_ONLY","decision":"NO_TRADE","ranking_eligible":False,"trade_actions_available":False,
        "universe":len(universe),"candles_by_adjusted":{str(k):v for k,v in counts.items()},
        "provisional_primary_samples":len(rows),"sample_review_counts":dict(statuses),
        "correlated_provisional_symbols":len({x["isin"] for x in valid}),"provisional_trade_date_counts":dict(sorted(dates.items())),
        "verified_flow_promotions":0,"raw_candle_imports":0,"public_requests":0,
        "archive":archive_result,"provisional_evidence":valid,
        "limitations":["Request parameter false is not independent proof of unadjusted response prices.",
            "Captured UI change and FullInfo identity correlation do not verify identity or timestamp of money-flow component.",
            "No database writes, browser interaction, or source validation promotions."]}
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--db",type=Path,default=Path("/home/mofid-agent/database/market.db"))
    p.add_argument("--archive",type=Path,default=Path("/home/mofid-agent/market/raw"))
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    require(args.output.name=="source-readiness.json" and not args.output.exists() and not args.output.is_symlink(),"NEW_OUTPUT")
    report=run(args.db,args.archive,dt.datetime.now(dt.timezone.utc))
    raw=json.dumps(report,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    require(len(raw)<=32*1024*1024,"OUTPUT_BUDGET")
    fd=os.open(args.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    print("SOURCE_READINESS:",json.dumps({k:v for k,v in report.items() if k not in ("provisional_evidence","limitations")},ensure_ascii=False),flush=True)
    print("SOURCE_READINESS_AUDIT: PASS; NO_PROMOTION; NO_TRADE",flush=True)
if __name__=="__main__":main()
