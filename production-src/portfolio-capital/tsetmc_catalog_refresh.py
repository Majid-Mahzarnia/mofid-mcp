#!/usr/bin/env python3
"""Revalidate the pinned bootstrap mapping without changing its universe or identities.
Only callable under the combined collector's lock and durable hold.
"""
import json
import os
from pathlib import Path
import re
import shutil
import stat
import time
import tsetmc_collector as w
import tsetmc_bootstrap as b

DIR="catalog-refresh-v1"
SCHEMA="capital.tsetmc-catalog-refresh.1"
INTERVAL=24*3600
MAX_REFRESH=8
INITIAL="2026-12-10T22:05:50.138303+00:00"
KEYS=("catalog_refresh_seq","catalog_refresh_receipt_sha256")
def require(ok,why):w.require(ok,why)
def original(db):
    rows=[{"isin":x[0],"symbol":x[1],"status":x[2],"ins_code":x[3],"verified":False}
        for x in db.execute("SELECT isin,symbol,mapping_status,ins_code FROM queue ORDER BY isin")]
    require(len(rows)==609,"REFRESH_UNIVERSE_COUNT")
    require(w.digest([(x["isin"],x["symbol"]) for x in rows])==w.r.UNIVERSE_PIN,"REFRESH_UNIVERSE_PIN")
    require(sum(x["status"]=="BULK_ID_AND_SYMBOL_CANDIDATE" and w.c.code(x["ins_code"])==x["ins_code"] and x["ins_code"] is not None for x in rows)==600
        and sum(x["status"]=="NOT_FOUND" and x["ins_code"] is None for x in rows)==9,"REFRESH_MAPPING_INVENTORY")
    return rows
def compare(old,obj):
    normalized,aliases=w.r.normalize(obj)
    require(aliases["symbol_field"]=="lva" and aliases["isin_field"]=="insID" and aliases["anchor_isin_match"] is True,"REFRESH_ALIAS")
    new,meta=w.c.map_universe([(x["isin"],x["symbol"]) for x in old],normalized)
    require(len(new)==len(old),"REFRESH_MAPPING_COUNT")
    changed=[];missing_changes=[]
    for a,z in zip(old,new):
        require(a["isin"]==z["isin"] and a["symbol"]==z["symbol"],"REFRESH_ORDER")
        if a==z:continue
        d={"isin":a["isin"],"symbol":a["symbol"],"old_code":a["ins_code"],"new_code":z["ins_code"],"new_status":z["status"]}
        if a["ins_code"] is not None:changed.append(d)
        else:missing_changes.append(d)
    return {"status":"MAPPING_UNCHANGED_FOR_MAPPED_SYMBOLS" if not changed else "MAPPING_CONFLICT_REVIEW",
        "mapped_unchanged":sum(x["ins_code"] is not None for x in old)-len(changed),
        "mapped_changes":changed,"missing_mapping_changes":missing_changes,"marketwatch":meta,"aliases":aliases}
def proof(root,db,meta):
    rows=original(db);require(w.digest(rows)==meta["mapping_sha256"],"REFRESH_MAPPING_DIGEST")
    path=root/DIR
    keys=[k for k in KEYS if k in meta]
    require(len(keys) in (0,2),"REFRESH_META_INCOMPLETE")
    if not keys:
        require(meta["catalog_at"]==INITIAL and not os.path.lexists(path),"REFRESH_INITIAL_PROOF")
        return 0
    seq_text=meta[KEYS[0]]
    require(re.fullmatch(r"[1-8]",seq_text),"REFRESH_SEQUENCE")
    seq=int(seq_text)
    w.r.private_dir(path)
    require({x.name for x in path.iterdir()}=={str(n) for n in range(1,seq+1)},"REFRESH_ARCHIVE_INVENTORY")
    folder=path/str(seq);w.r.private_dir(folder)
    require({x.name for x in folder.iterdir()}=={"attempt.json","marketwatch.json","receipt.json"},"REFRESH_FILES")
    receipt,pin,_=w.r.read(folder/"receipt.json")
    require(pin==meta[KEYS[1]] and receipt["schema_version"]==SCHEMA and receipt["sequence"]==seq
        and receipt["catalog_at"]==meta["catalog_at"] and receipt["mapping_sha256"]==meta["mapping_sha256"]
        and receipt["universe_sha256"]==w.r.UNIVERSE_PIN and receipt["status"]=="MAPPING_UNCHANGED_FOR_MAPPED_SYMBOLS"
        and receipt["ranking_eligible"] is False and receipt["decision"]=="NO_TRADE","REFRESH_RECEIPT")
    attempt,_,_=w.r.read(folder/"attempt.json")
    require(attempt["sequence"]==seq and attempt["previous_catalog_at"]==receipt["previous_catalog_at"] and attempt["automatic_retry"] is False,"REFRESH_ATTEMPT")
    req=receipt["request"]
    require(req["name"]=="marketwatch" and req["endpoint"]==w.c.WATCH and req["status"]=="CAPTURED" and req["http"]==200
        and req["started_at"]==meta["catalog_at"] and w.ts(attempt["started_at"])<=w.ts(req["started_at"]),"REFRESH_REQUEST")
    body,h,n=w.r.read(folder/"marketwatch.json")
    require(h==req["sha256"] and n==req["bytes"],"REFRESH_RAW_DIGEST")
    # Replay rather than trusting a receipt alone. Only the latest refresh
    # determines freshness; prior captures remain immutable.
    require(compare(rows,body)==receipt["comparison"],"REFRESH_REPLAY")
    require(0<(w.ts(meta["catalog_at"])-w.ts(receipt["previous_catalog_at"])).total_seconds()<=w.AGE,"REFRESH_TIME_CHAIN")
    return seq
def due(meta,seq):
    age=(w.now()-w.ts(meta["catalog_at"])).total_seconds()
    require(0<=age<=w.AGE,"CATALOG_AGE")
    return seq==0 or age>=INTERVAL
def refresh(root,db,meta,seq):
    require(due(meta,seq) and seq<MAX_REFRESH,"REFRESH_BUDGET")
    require(shutil.disk_usage(root).free>=256*1024**2+w.c.MAX_BODY,"REFRESH_DISK")
    path=root/DIR
    if seq==0:
        path.mkdir(mode=0o700);b.fsync_dir(root)
    w.r.private_dir(path)
    folder=path/str(seq+1);folder.mkdir(mode=0o700);b.fsync_dir(path)
    w.save_new(folder/"attempt.json",w.encoded({"sequence":seq+1,"previous_catalog_at":meta["catalog_at"],"started_at":w.stamp(),"automatic_retry":False}))
    time.sleep(5)
    client=w.c.Client(folder)
    obj=client.get("marketwatch",w.c.WATCH)
    require(len(client.requests)==1,"REFRESH_REQUEST_COUNT")
    req=client.requests[0]
    persisted,pin,n=w.r.read(folder/"marketwatch.json")
    require(persisted==obj and pin==req["sha256"] and n==req["bytes"],"REFRESH_CAPTURE_REPLAY")
    result=compare(original(db),obj)
    age=(w.ts(req["started_at"])-w.ts(meta["catalog_at"])).total_seconds()
    require(0<age<=w.AGE and w.ts(req["started_at"])<=w.now(),"REFRESH_TIME")
    receipt={"schema_version":SCHEMA,"sequence":seq+1,"status":result["status"],"previous_catalog_at":meta["catalog_at"],
        "catalog_at":req["started_at"],"mapping_sha256":meta["mapping_sha256"],"universe_sha256":w.r.UNIVERSE_PIN,
        "request":req,"comparison":result,"generated_at":w.stamp(),"ranking_eligible":False,"decision":"NO_TRADE"}
    rp=w.save_new(folder/"receipt.json",w.encoded(receipt));b.fsync_dir(folder)
    print("CATALOG_REFRESH:",json.dumps({"sequence":seq+1,**result,"requests_this_run":1},ensure_ascii=False),flush=True)
    require(result["status"]=="MAPPING_UNCHANGED_FOR_MAPPED_SYMBOLS","REFRESH_MAPPING_CONFLICT")
    # Commit freshness only after evidence has been persisted and synced.
    with db:
        require(db.execute("UPDATE meta SET value=? WHERE key='catalog_at' AND value=?",(req["started_at"],meta["catalog_at"])).rowcount==1,"REFRESH_META_CHANGED")
        db.executemany("INSERT INTO meta(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            [(KEYS[0],str(seq+1)),(KEYS[1],rp)])
    new_meta=w.gate(db)
    require(proof(root,db,new_meta)==seq+1,"REFRESH_POSTCHECK")
    time.sleep(5)
    return 1
