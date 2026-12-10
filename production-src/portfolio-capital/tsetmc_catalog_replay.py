#!/usr/bin/env python3
"""Replay actual archived MarketWatch response with anchor-checked schema aliases."""
import argparse
from collections import Counter
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tsetmc_catalog_pilot as c
import tsetmc_daily_pilot as t

SOURCE=Path("/var/lib/portfolio-capital-audit/tsetmc-catalog-pilot-l4tutA/results")
PIN="11d2fe93d8528d643c367a7878239823bf959419e1e4e7278faaba86c4844cc1"
UNIVERSE_PIN="41c8c19d84cc8e34badd064ee26b163f7b11f1835809a268a647a1cdff781dee"
def require(ok,reason):
    if not ok:raise ValueError(reason)
def private_dir(p):
    s=p.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o077 and p.resolve()==p,"PRIVATE_DIRECTORY")
def read(p):
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        require(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o077 and 0<s.st_size<=c.MAX_BODY,"ARCHIVE_FILE")
        raw=f.read(c.MAX_BODY+1)
    require(len(raw)<=c.MAX_BODY,"ARCHIVE_LIMIT")
    return json.loads(raw),hashlib.sha256(raw).hexdigest(),len(raw)
def normalize(obj):
    require(isinstance(obj,dict) and isinstance(obj.get("marketwatch"),list),"MARKETWATCH_SCHEMA")
    rows=obj["marketwatch"]
    require(0<len(rows)<=c.MAX_ROWS and all(isinstance(r,dict) for r in rows),"MARKETWATCH_ROWS")
    anchor=[r for r in rows if c.code(r.get("insCode"))==t.CODE]
    require(len(anchor)==1,"CONTROL_CODE_NOT_UNIQUE")
    a=anchor[0]
    # Restrict alias discovery to named public fields from the actual response.
    sf=[k for k in ("lva","lvc","lVal18AFC") if c.symbol(a.get(k))==t.SYMBOL]
    ids=[k for k in ("insID","id","instrumentID") if a.get(k)==t.ISIN]
    require(len(sf)==1,"CONTROL_SYMBOL_ALIAS_NOT_UNIQUE")
    require(len(ids)<=1,"CONTROL_ISIN_ALIAS_AMBIGUOUS")
    sk=sf[0];ik=ids[0] if ids else None
    out=[]
    for r in rows:
        out.append({"insCode":r.get("insCode"),"lVal18AFC":r.get(sk),
                    "instrumentID":r.get(ik) if ik else None})
    return {"marketwatch":out},{"symbol_field":sk,"isin_field":ik,"anchor_ins_code":t.CODE,
        "anchor_symbol_match":True,"anchor_isin_match":ik is not None}
def run(out):
    client=c.Client(out)
    result={"schema_version":"capital.tsetmc-catalog-replay.1","status":"SOURCE_REVIEW_REQUIRED","provider":"TSETMC","decision":"NO_TRADE",
        "raw_basis_verified":False,"ranking_eligible":False,"database_writes":0,"daily_raw_imports":0,
        "new_marketwatch_requests":0,"request_budget":2,"sample_checks":[],"mapping_rows":[]}
    try:
        private_dir(SOURCE.parent);private_dir(SOURCE)
        m,mh,_=read(SOURCE/"tsetmc-catalog-pilot.json")
        raw,h,n=read(SOURCE/"marketwatch.json")
        require(h==PIN,"MARKETWATCH_DIGEST")
        req=m.get("requests",[])
        require(m.get("schema_version")=="capital.tsetmc-catalog-pilot.1" and m.get("status")=="CATALOG_CANDIDATES_ONLY" and m.get("ranking_eligible") is False
            and m.get("database_writes")==0 and len(req)==1 and req[0].get("name")=="marketwatch" and req[0].get("endpoint")==c.WATCH
            and req[0].get("sha256")==h and req[0].get("bytes")==n and req[0].get("http")==200 and req[0].get("status")=="CAPTURED","ARCHIVE_MANIFEST")
        result["archive"]={"manifest_sha256":mh,"marketwatch_sha256":h,"bytes":n}
        universe=c.load_universe(c.DB)
        uh=hashlib.sha256(json.dumps(universe,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
        result["universe_count"]=len(universe);result["universe_sha256"]=uh
        require(uh==UNIVERSE_PIN==m.get("universe_sha256"),"UNIVERSE_CHANGED_REVIEW")
        normalized,aliases=normalize(raw);result["alias_evidence"]=aliases
        rows,meta=c.map_universe(universe,normalized)
        result["marketwatch"]=meta;result["mapping_rows"]=rows
        result["candidate_counts"]=dict(Counter(r["status"] for r in rows))
        result["candidate_total"]=sum(r["ins_code"] is not None for r in rows)
        require(result["candidate_total"]>0,"ZERO_MAPPING_CANDIDATES")
        fmli=[r for r in rows if r["isin"]==t.ISIN]
        require(len(fmli)==1 and fmli[0]["ins_code"]==t.CODE,"CONTROL_MAPPING_CONFLICT")
        for idx,name in enumerate(c.SAMPLES,1):
            choices=[r for r in rows if c.symbol(r["symbol"])==name and r["ins_code"] is not None]
            require(len(choices)==1,"SAMPLE_CANDIDATE_MISSING")
            row=choices[0]
            info=client.get("sample-"+str(idx),"Instrument/GetInstrumentInfo/"+row["ins_code"])
            verdict=c.confirm(info,row)
            result["sample_checks"].append({"symbol":name,"isin":row["isin"],"ins_code":row["ins_code"],"status":verdict})
            require(verdict=="EXACT_INFO_IDENTITY_MATCH","SAMPLE_IDENTITY_REVIEW")
        require(len(client.requests)==2,"SAMPLE_CHECK_COUNT")
        result["status"]="CATALOG_MAPPING_CANDIDATES_ONLY"
    except Exception as exc:
        result["review_reason"]=str(exc) if type(exc) is ValueError and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc)) else type(exc).__name__
    result["requests"]=client.requests
    result["generated_at"]=dt.datetime.now(dt.timezone.utc).isoformat()
    result["limitations"]=["Field alias meaning checked against a single previously verified instrument; not general schema proof.",
        "All mapping rows remain candidates, even when two additional sample identities match.",
        "Archived marketwatch and current universe must match the pinned evidence; no new bulk fetch.",
        "No daily data import or automated trading."]
    c.write_new(out/"tsetmc-catalog-replay.json",json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode())
    print("TSETMC_CATALOG_REPLAY:",json.dumps({k:v for k,v in result.items() if k!="mapping_rows"},ensure_ascii=False,indent=2),flush=True)
    return 0 if result["status"]=="CATALOG_MAPPING_CANDIDATES_ONLY" else 2
def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output",type=Path,required=True);a=parser.parse_args()
    require(os.geteuid()==0 and a.output.name=="results","ROOT_OUTPUT")
    private_dir(a.output);require(not any(a.output.iterdir()),"OUTPUT_NOT_EMPTY")
    raise SystemExit(run(a.output))
if __name__=="__main__":main()
