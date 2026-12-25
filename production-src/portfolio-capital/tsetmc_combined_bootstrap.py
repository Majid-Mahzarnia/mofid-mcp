#!/usr/bin/env python3
"""Serialize price and flow collection in one existing crash-latched timer."""
from contextlib import closing
import json
import os
import time
import collector_run as telemetry
import tsetmc_bootstrap as b
import tsetmc_collector as w
import tsetmc_flow_queue as f
import tsetmc_catalog_refresh as r

def plan(price_used,flow_pending):
    w.require(type(price_used) is int and 0<=price_used<=w.MAX_REQUESTS,"COMBINED_PRICE_BUDGET")
    return bool(flow_pending) and w.MAX_REQUESTS-price_used>=2
def counts(db):
    result=b.counts(db)
    excluded=w.catalog_excluded(db)
    result["deferred"]=sum(x[0] in excluded for x in db.execute(
        "SELECT isin FROM queue WHERE status IN ('IDENTITY_READY','PENDING_IDENTITY')"))
    return result

def outstanding(price,flow):
    return bool(price["pending"] or price["deferred"] or flow["pending"] or flow["deferred"])


def network_circuit_breaker(db):
    # Compatibility for older recovery utilities; the scheduler uses timed cooldown.
    return network_cooldown(db)

def network_cooldown(db):
    recent=db.execute("SELECT isin,status,http,reason,started_at FROM requests ORDER BY id DESC LIMIT 3").fetchall()
    if len(recent)!=3 or len({x[0] for x in recent})!=3:return False
    if not all(x[1]=="BLOCKED_SOURCE" and x[2] in w.RECOVERABLE_HTTP and x[3]=="HTTP_STOP_"+str(x[2]) for x in recent):return False
    age=(w.now()-w.ts(recent[0][4])).total_seconds()
    w.require(age>=0,"CLOCK_ROLLBACK")
    return age<1800

def flow_cooldown(root):
    path=root/f.ABANDONED_DIR
    if not os.path.lexists(path):return False
    now=w.now();recent=0
    for folder in path.iterdir():
        hold,_,_=w.r.read(folder/"bootstrap-hold.json")
        age=(now-w.ts(hold["recorded_at"])).total_seconds()
        w.require(age>=0,"FLOW_COOLDOWN_TIMESTAMP")
        if age<1800:recent+=1
    return recent>=3

def _execute(root):
    import tsetmc_incremental as inc
    b.enabled(root)
    with w.locked(root):
        if b.exists(root/b.HOLD):
            print("COMBINED_STOP: DURABLE_HOLD_PRESENT",flush=True);return 2
        b.hold(root,"COMBINED_RUN_IN_PROGRESS_OR_INTERRUPTED")
        try:
            w.require((root/"queue.db").is_file() and not (root/"queue.db").is_symlink(),"QUEUE_MISSING")
            with closing(w.connect(root/"queue.db")) as db:
                meta=w.gate(db,refresh_only=True);before=counts(db);seq=r.proof(root,db,meta)
                cooldown=network_cooldown(db)
            flow_before=f.ledger(root)
            # Renew the catalog even after the initial queues are exhausted.
            if r.due(meta,seq):
                with closing(w.connect(root/"queue.db")) as db:
                    w.require(r.refresh(root,db,meta,seq)==1,"REFRESH_REQUEST_BUDGET")
                telemetry.progress()
                (root/b.HOLD).unlink();b.fsync_dir(root)
                print("COMBINED_CATALOG_CYCLE: PASS; REQUESTS=1; FRESHNESS_NOT_ASSUMED",flush=True)
                return 0
            if (w.now()-w.ts(meta["catalog_at"])).total_seconds()>w.AGE:
                (root/b.HOLD).unlink();b.fsync_dir(root)
                print("COMBINED_WAIT_CATALOG_COOLDOWN: NO_PRICE_OR_FLOW_REQUESTS",flush=True);return 0
            if cooldown:
                (root/b.HOLD).unlink();b.fsync_dir(root)
                print("COMBINED_WAIT_NETWORK_COOLDOWN",flush=True);return 0
            after=before
            if before["pending"]:
                time.sleep(5)
                rc=w.work(root,False)
                if rc!=0:
                    with closing(w.connect(root/"queue.db")) as db:
                        failures=[dict(x) for x in db.execute("SELECT isin,symbol,status,reason FROM queue WHERE status LIKE 'BLOCKED%'")]
                        requests=[dict(x) for x in db.execute("SELECT id,isin,purpose,status,reason FROM requests WHERE status!='CAPTURED'")]
                    print("PRICE_WORKER_FAILURE_DETAIL:",json.dumps({"return_code":rc,"symbols":failures,"requests":requests},ensure_ascii=False),flush=True)
                    w.require(False,"PRICE_WORKER_SOURCE_REVIEW")
                with closing(w.connect(root/"queue.db")) as db:
                    w.gate(db);after=counts(db);cooldown=network_cooldown(db)
                w.require(b.progress(before,after),"NO_VALID_PRICE_PROGRESS")
                telemetry.progress()
            price_used=after["requests"]-before["requests"]
            flow_state=f.ledger(root);flow_used=0;incremental_used=0
            if not cooldown and not flow_cooldown(root) and plan(price_used,flow_state["pending"]):
                time.sleep(5)
                flow_used=f.collect(root,flow_state)
                after_flow=f.ledger(root)
                w.require(flow_used==2 and (after_flow["network_requests"]+after_flow["reserved_failed_requests"]-flow_state["network_requests"]-flow_state["reserved_failed_requests"])==2 and len(after_flow["pending"])==len(flow_state["pending"])-1,"FLOW_PROGRESS")
                telemetry.progress()
                flow_state=after_flow;time.sleep(5)
            # The original bootstrap evidence stays immutable. Deferred catalog
            # symbols do not prevent refreshing the other eligible instruments.
            if not cooldown and price_used==flow_used==0 and not after["pending"] and not flow_state["pending"]:
                with closing(w.connect(root/"queue.db")) as db:
                    w.gate(db)
                    incremental_used=inc.step(root,db,w.catalog_excluded(db))
            w.require(price_used+flow_used+incremental_used<=w.MAX_REQUESTS,"COMBINED_REQUEST_BUDGET")
            print("COMBINED_PROGRESS:",json.dumps({"price":after,"flow":{**flow_state,"pending":len(flow_state["pending"])},"requests_this_run":price_used+flow_used+incremental_used,"incremental_requests":incremental_used,"request_budget":w.MAX_REQUESTS,"decision":"NO_TRADE","ranking_eligible":False}),flush=True)
            (root/b.HOLD).unlink();b.fsync_dir(root)
            return 0
        except Exception as exc:
            why=w.reason(exc)
            try:b.finish_hold(root,why)
            except Exception:pass
            print("COMBINED_STOP:",why,flush=True)
            return 2
def execute(root):
    return telemetry.invoke(root,"TSETMC",lambda:_execute(root))

if __name__=="__main__":
    try:
        w.require(os.geteuid()==0,"ROOT_REQUIRED")
        raise SystemExit(execute(w.ROOT))
    except Exception as exc:
        print("COMBINED_STOP:",w.reason(exc),flush=True);raise SystemExit(2)
