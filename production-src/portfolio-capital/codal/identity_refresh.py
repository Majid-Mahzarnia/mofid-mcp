#!/usr/bin/env python3
"""Stage a fresh identity-map candidate. Never change active map, queue or trading state."""
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import discovery as d
import market_map as m
import normalization_preflight as n
import worker as w

def require(ok,reason):
    if not ok:raise d.Stop(reason)
def stamp(value):
    x=dt.datetime.fromisoformat(value)
    require(x.tzinfo is not None,"TIMESTAMP")
    return x
def identity(path):
    queue,digest=w.get_queue(path)
    data=json.loads(n.read_fixed(path))
    require(data.get("official_isin_mapping_verified") is False and data.get("ranking_eligible") is False,"MAP_FLAGS")
    rows={r["isin"]:r for r in data["rows"]}
    signatures={}
    for q in queue:
        row=rows[q["isin"]];c=row["candidate"]
        signatures[q["isin"]]=(q["symbol"],q["catalog_id_source"],q["issuer"],q["priority"],
            c["industry_id_source"],c["industry_name_source"],row["company"],row["asset_group"],
            c["symbol_source"],row.get("sector_source"))
    return data,digest,signatures
def compare(old,new):
    a,old_hash,prior=identity(old)
    b,new_hash,current=identity(new)
    added=sorted(current.keys()-prior.keys())
    removed=sorted(prior.keys()-current.keys())
    changed=sorted(k for k in prior.keys()&current.keys() if prior[k]!=current[k])
    unchanged=len(prior.keys()&current.keys())-len(changed)
    # Even identical membership does not authorize promotion: the state hash must
    # be migrated under a separate audited transaction.
    return {"schema_version":"capital.codal.identity-refresh.1",
        "status":"UNCHANGED_QUEUE_CANDIDATE" if not (added or removed or changed) else "IDENTITY_DIFF_REVIEW",
        "previous_map_sha256":old_hash,"candidate_map_sha256":new_hash,
        "previous_queue":len(prior),"candidate_queue":len(current),"unchanged":unchanged,
        "added":added,"removed":removed,"changed":changed,
        "previous_universe":a["universe"],"candidate_universe":b["universe"],
        "previous_market_export_at":a["market_export_at"],"candidate_market_export_at":b["market_export_at"],
        "previous_catalog_discovery_at":a["catalog_discovery_at"],"candidate_catalog_discovery_at":b["catalog_discovery_at"],
        "official_isin_mapping_verified":False,"decision":"NO_TRADE","ranking_eligible":False,
        "promotion_authorized":False,"active_map_modified":False,"active_queue_modified":False}
def stage(old,universe,out,client):
    require(out.is_dir() and not out.is_symlink() and out.stat().st_uid==os.geteuid()
        and not out.stat().st_mode&0o077 and not any(out.iterdir()),"NEW_PRIVATE_OUTPUT_REQUIRED")
    old_data,old_hash,_=identity(old)
    raw=n.read_fixed(universe);u=json.loads(raw)
    now=dt.datetime.now(dt.timezone.utc)
    require(u.get("schema_version")=="capital.codal.market-universe.1","MARKET_EXPORT_REQUIRED")
    market_stamp=stamp(u["generated_at"])
    require(0<=(now-market_stamp).total_seconds()<=3600,"FRESH_MARKET_EXPORT_REQUIRED")
    require(market_stamp>stamp(old_data["market_export_at"]) and now>stamp(old_data["catalog_discovery_at"]),"SOURCE_NOT_NEWER")
    source=out/"catalog";source.mkdir(mode=0o700)
    result=out/"candidate";result.mkdir(mode=0o700)
    manifest={"schema_version":"capital.codal.discovery.1","status":"DISCOVERY_ONLY","generated_at":now.isoformat(),
        "decision":"NO_TRADE","requests":[]}
    require(client.count==0,"NEW_CLIENT_REQUIRED")
    try:
        for index,endpoint in enumerate(("v1/companies","v1/IndustryGroup"),1):
            payload,digest,size=client.get(endpoint)
            name="response-%02d.json"%index
            require(isinstance(payload,list) and 1<=len(payload)<=(20000 if index==1 else 1000),"CATALOG_SCHEMA")
            d.write_new(source/name,payload)
            manifest["requests"].append({"endpoint":endpoint,"local_response":name,"status":"RESPONSE_RECEIVED","http_body_sha256":digest,"bytes":size})
        require(client.count==2,"REQUEST_BUDGET")
        d.write_new(source/"codal-discovery.json",manifest)
        # Freeze the validated export used to construct the candidate.
        frozen=out/"universe.json";d.write_new(frozen,u)
        m.run(source,frozen,result)
        report=compare(old,result/"market-map.json")
        require(report["previous_map_sha256"]==old_hash,"ACTIVE_MAP_CHANGED")
        report.update(generated_at=dt.datetime.now(dt.timezone.utc).isoformat(),public_requests=client.count)
        d.write_new(out/"refresh-report.json",report)
        print("IDENTITY_REFRESH:",json.dumps(report,ensure_ascii=False),flush=True)
        return 0
    except (d.Stop,OSError,ValueError,TypeError,KeyError) as ex:
        # Keep any source evidence; no retry or promotion.
        print("IDENTITY_REFRESH_STOP:",str(ex) if isinstance(ex,d.Stop) else type(ex).__name__, "REQUESTS:",client.count,flush=True)
        return 2
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--old-map",type=Path,required=True)
    p.add_argument("--universe",type=Path,required=True)
    p.add_argument("--output-dir",type=Path,required=True)
    p.add_argument("--collector-lock",type=Path,required=True)
    a=p.parse_args()
    fd=os.open(a.collector_lock,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        st=os.fstat(fd)
        require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o077,"LOCK_FILE")
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise d.Stop("COLLECTOR_BUSY") from None
        return stage(a.old_map,a.universe,a.output_dir,d.Client())
    finally:os.close(fd)
if __name__=="__main__":raise SystemExit(main())
