#!/usr/bin/env python3
"""Persistent per-symbol historical flow evidence ledger; shared bootstrap lock required."""
from contextlib import closing
import datetime as dt
import json
import os
from pathlib import Path
import re
import shutil
import stat
import time
import tsetmc_collector as w
import tsetmc_flow_pilot as f
import tsetmc_evidence_audit as a
import tsetmc_multi_flow_pilot as m

MAX_ARCHIVE=6*1024**3
MIN_FREE=1024**3
MAX_NETWORK_REQUESTS=1200
FLOW_DIR="flow-v1"
SCHEMA="capital.tsetmc-flow-receipt.1"
BASE=w.ROOT.parent.parent
FM=BASE/"tsetmc-flow-pilot-DyOxZE/results"
MULTI=BASE/"tsetmc-multi-flow-hXqaxO/results"
SEEDS={
 "IRO1MSMI0001":(FM,121,"021a516b96c90d2ebda935edc9ccda3c172feb9ce8aaa4291749aba7d4f273db","a908adaaaa392438dbb2c9936fc151311ce0cf6602f22bc42b946a13fb17bda6","2026-12-10T22:19:02.861471+00:00","2026-12-10T22:19:07.861686+00:00"),
 "IRO1FOLD0001":(MULTI/"IRO1FOLD0001",88,"a114d64cff91ae667ed33914ace7c3f9478151c7e8d31489f45970126a41d1e5","26e1b935b4be55e8c65409de75b1e6c3b9bd2be9542579b9c10189649c626776","2026-12-10T22:24:25.910034+00:00","2026-12-10T22:24:30.910291+00:00"),
 "IRO1BMLT0001":(MULTI/"IRO1BMLT0001",125,"9ea2c36538691886489fb8bc2d013ab78abe8aeb5d0894c0423f770fd774ac00","2c1ac84912b8a45528cdca77821f9d53787183917dcbc067c71fb2bb323f1dd7","2026-12-10T22:24:36.107985+00:00","2026-12-10T22:24:41.108327+00:00")}
def require(ok,why):w.require(ok,why)
def encoded(obj):return w.encoded(obj)
def ep(code,name,latest):
    require(w.c.code(code)==code and name in ("flow-history","flow-day"),"FLOW_ENDPOINT")
    require(dt.date.fromisoformat(latest).isoformat()==latest,"FLOW_DAY")
    return "ClientType/GetClientTypeHistory/"+code+("/"+latest.replace("-","") if name=="flow-day" else "")
def price_source(root,i):
    require(w.c.isin(i)==i,"FLOW_ISIN")
    with closing(a.ro(root/"queue.db")) as db:
        row=db.execute("SELECT * FROM queue WHERE isin=?",(i,)).fetchone()
        require(row is not None and row["status"]=="DAILY_CANDIDATES_ONLY","FLOW_PRICE_NOT_COMPLETE")
        req=list(db.execute("SELECT * FROM requests WHERE isin=? ORDER BY id",(i,)))
        stored=list(db.execute("SELECT * FROM daily_candidates WHERE isin=? ORDER BY trade_date LIMIT ?",(i,a.MAX_ROWS+1)))
        require(len(stored)<=a.MAX_ROWS,"FLOW_PRICE_LIMIT")
        db.rollback()
    rows,traded,events=a.replay(root,row,req,stored,[0])
    pin=next(x["sha256"] for x in req if x["purpose"]=="daily")
    return row,rows,traded,pin
def evaluate(price,objects,requests,seed):
    row,rows,traded,pin=price
    i=row["isin"];code=row["ins_code"];latest=max(traded)
    require(len(objects)==len(requests)==2,"FLOW_REQUEST_INVENTORY")
    for name,r in zip(("flow-history","flow-day"),requests):
        require(r["name"]==name and r["endpoint"]==ep(code,name,latest) and r["status"]=="CAPTURED" and r["http"]==200
                and re.fullmatch(r"[a-f0-9]{64}",r["sha256"]) and type(r["bytes"]) is int and 0<r["bytes"]<=f.MAX_BODY,"FLOW_REQUEST_CONTRACT")
    first,last=[w.ts(r["started_at"]) for r in requests]
    require(5<=(last-first).total_seconds() and last<=w.now(),"FLOW_CAPTURE_TIMES")
    today=first.astimezone(w.t.TEHRAN).date()
    require(last.astimezone(w.t.TEHRAN).date()==today,"FLOW_CAPTURE_DATE_CHANGED")
    flows,n=f.history(objects[0],today,min(rows),max(rows),code)
    require(latest in flows and f.record(objects[1].get("clientType"),today,code)==flows[latest],"FLOW_SINGLE_REPLAY")
    result=m.compare(rows,traded,flows)
    complete=(result["comparison_counts"]=={"EXACT_AGGREGATE_MATCH":len(traded)}
        and not result["flow_only_dates"] and not result["flow_on_no_trade_dates"])
    return {"schema_version":SCHEMA,"status":"FLOW_CANDIDATES_ONLY" if complete else "FLOW_AGGREGATE_REVIEW",
        "isin":i,"symbol":row["symbol"],"ins_code":code,"price_daily_sha256":pin,"latest_traded_date":latest,
        "captured_at":last.isoformat(),"generated_at":w.stamp(),"seeded_from_pilot":seed,"source_rows":n,
        "window_flow_rows":len(flows),"requests":requests,"single_day_replay":True,**result,
        "ranking_eligible":False,"flow_finality_verified":False,"value_unit_verified":False,
        "production_database_writes":0,"money_flow_imports":0,"decision":"NO_TRADE"}
def finish(folder,receipt):
    f.write_new(folder/"receipt.json",encoded(receipt))
    print("FLOW_LEDGER:",json.dumps({k:v for k,v in receipt.items() if k not in ("daily_comparisons","requests","windows")},ensure_ascii=False),flush=True)
def new_folder(root,i):
    require(w.c.isin(i)==i,"FLOW_FOLDER_ID")
    folder=root/FLOW_DIR/i;folder.mkdir(mode=0o700)
    fd=os.open(folder.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
    return folder
def seed(root):
    w.r.private_dir(root);require(not os.path.lexists(root/FLOW_DIR),"FLOW_LEDGER_EXISTS")
    (root/FLOW_DIR).mkdir(mode=0o700)
    for i,(src,n,h1,h2,t1,t2) in SEEDS.items():
        w.r.private_dir(src)
        price=price_source(root,i)
        require(len(price[2])==n and max(price[2])=="2026-12-09","FLOW_SEED_PRICE_WINDOW")
        folder=new_folder(root,i);objects=[];requests=[]
        for name,pin,stamp in (("flow-history",h1,t1),("flow-day",h2,t2)):
            raw=w.read_raw(src/(name+".json"),pin)
            require(f.write_new(folder/(name+".json"),raw)==pin,"FLOW_SEED_HASH")
            objects.append(json.loads(raw))
            requests.append({"name":name,"endpoint":ep(price[0]["ins_code"],name,max(price[2])),
                "started_at":stamp,"status":"CAPTURED","http":200,"sha256":pin,"bytes":len(raw)})
        receipt=evaluate(price,objects,requests,True)
        require(receipt["status"]=="FLOW_CANDIDATES_ONLY","FLOW_SEED_AGGREGATE")
        finish(folder,receipt)
    state=ledger(root)
    require(state["completed"]==3 and state["review"]==0 and state["network_requests"]==0,"FLOW_SEED_LEDGER")
    print("FLOW_SEEDS: 3; EXACT_MATCHED_DAYS: 334; PUBLIC_REQUESTS: 0",flush=True)
def ledger(root):
    path=root/FLOW_DIR;w.r.private_dir(path)
    with closing(a.ro(root/"queue.db")) as db:
        price={x[0]:(x[1],x[2],x[3]) for x in db.execute("""SELECT q.isin,q.ins_code,q.symbol,r.sha256 FROM queue q JOIN requests r
          ON q.isin=r.isin AND r.purpose='daily' AND r.status='CAPTURED' WHERE q.status='DAILY_CANDIDATES_ONLY'""")}
        db.rollback()
    done=set();total=0;network=0;reviews=0;matched=0
    for folder in sorted(path.iterdir()):
        i=folder.name
        require(i in price and w.c.isin(i)==i,"FLOW_LEDGER_UNKNOWN_SYMBOL")
        w.r.private_dir(folder)
        receipt,_,receipt_bytes=w.r.read(folder/"receipt.json")
        require(receipt["schema_version"]==SCHEMA and receipt["isin"]==i and receipt["ins_code"]==price[i][0]
                and receipt["symbol"]==price[i][1] and receipt["price_daily_sha256"]==price[i][2] and receipt["status"] in ("FLOW_CANDIDATES_ONLY","FLOW_AGGREGATE_REVIEW")
                and receipt["ranking_eligible"] is False and receipt["flow_finality_verified"] is False and receipt["money_flow_imports"]==0
                and receipt["value_unit_verified"] is False and receipt["decision"]=="NO_TRADE" and receipt["single_day_replay"] is True,"FLOW_RECEIPT_CONTRACT")
        seed=receipt["seeded_from_pilot"]
        require(type(seed) is bool and seed==(i in SEEDS),"FLOW_SEED_STATE")
        requests=receipt["requests"];require(len(requests)==2,"FLOW_LEDGER_REQUESTS")
        names={"receipt.json","flow-history.json","flow-day.json"}
        if not seed:names.add("attempt.json")
        require({x.name for x in folder.iterdir()}==names,"FLOW_LEDGER_FILES")
        total+=receipt_bytes
        if not seed:
            attempt,_,n=w.r.read(folder/"attempt.json")
            require(attempt["isin"]==i and attempt["automatic_retry"] is False and attempt["request_budget"]==2,"FLOW_ATTEMPT_CONTRACT")
            total+=n;network+=2
        for j,(name,r) in enumerate(zip(("flow-history","flow-day"),requests)):
            q=folder/(name+".json");s=q.lstat()
            require(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o077 and s.st_size==r["bytes"] and 0<s.st_size<=f.MAX_BODY
                    and r["name"]==name and r["status"]=="CAPTURED" and r["http"]==200 and re.fullmatch(r"[a-f0-9]{64}",r["sha256"])
                    and r["endpoint"]==ep(price[i][0],name,receipt["latest_traded_date"]),"FLOW_LEDGER_CAPTURE")
            if seed:require(r["sha256"]==SEEDS[i][2+j],"FLOW_SEED_PIN")
            total+=s.st_size
        counts=receipt["comparison_counts"]
        require(type(receipt["traded_days"]) is int and 0<receipt["traded_days"]<=10000
                and sum(counts.values())==receipt["traded_days"],"FLOW_LEDGER_COUNTS")
        matched+=counts.get("EXACT_AGGREGATE_MATCH",0)
        reviews+=receipt["status"]=="FLOW_AGGREGATE_REVIEW"
        done.add(i)
    require(set(SEEDS)<=done and total<=MAX_ARCHIVE and network<=MAX_NETWORK_REQUESTS,"FLOW_LEDGER_BUDGET")
    return {"completed":len(done)-reviews,"review":reviews,"matched_days":matched,"network_requests":network,
        "archive_bytes":total,"pending":sorted(set(price)-done)}
def collect(root,state):
    require(state["pending"] and state["network_requests"]+2<=MAX_NETWORK_REQUESTS
            and state["archive_bytes"]+3*f.MAX_BODY<=MAX_ARCHIVE and shutil.disk_usage(root).free>=MIN_FREE+3*f.MAX_BODY,"FLOW_STORAGE_OR_BUDGET")
    i=state["pending"][0];price=price_source(root,i)
    folder=new_folder(root,i)
    f.write_new(folder/"attempt.json",encoded({"isin":i,"started_at":w.stamp(),"request_budget":2,"automatic_retry":False}))
    # The combined bootstrap holds the shared lock and durable hold.
    client=f.Client(folder,price[0]["ins_code"])
    history=client.get("flow-history")
    day=client.get("flow-day",max(price[2]))
    receipt=evaluate(price,[history,day],client.requests,False)
    finish(folder,receipt)
    return 2
if __name__=="__main__":
    import sys
    require(os.geteuid()==0 and sys.argv[1:]==["seed"],"FLOW_SEED_ARGUMENT")
    seed(w.ROOT)
