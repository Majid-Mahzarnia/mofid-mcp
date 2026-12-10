#!/usr/bin/env python3
"""Serialize price and flow collection in one existing crash-latched timer."""
from contextlib import closing
import json
import os
import time
import tsetmc_bootstrap as b
import tsetmc_collector as w
import tsetmc_flow_queue as f
import tsetmc_catalog_refresh as r

def plan(price_used,flow_pending):
    w.require(type(price_used) is int and 0<=price_used<=w.MAX_REQUESTS,"COMBINED_PRICE_BUDGET")
    return bool(flow_pending) and w.MAX_REQUESTS-price_used>=2
def execute(root):
    b.enabled(root)
    with w.locked(root):
        if b.exists(root/b.HOLD):
            print("COMBINED_STOP: DURABLE_HOLD_PRESENT",flush=True);return 2
        b.hold(root,"COMBINED_RUN_IN_PROGRESS_OR_INTERRUPTED")
        try:
            w.require((root/"queue.db").is_file() and not (root/"queue.db").is_symlink(),"QUEUE_MISSING")
            with closing(w.connect(root/"queue.db")) as db:
                meta=w.gate(db);before=b.counts(db);seq=r.proof(root,db,meta)
            flow_before=f.ledger(root)
            if r.due(meta,seq) and (before["pending"] or flow_before["pending"]):
                with closing(w.connect(root/"queue.db")) as db:
                    w.require(r.refresh(root,db,meta,seq)==1,"REFRESH_REQUEST_BUDGET")
                (root/b.HOLD).unlink();b.fsync_dir(root)
                print("COMBINED_CATALOG_REFRESH: PASS; REQUESTS=1; NO_PRICE_OR_FLOW_REQUESTS",flush=True)
                return 0
            after=before
            if before["pending"]:
                # Also covers back-to-back manual starts after flow capture.
                time.sleep(5)
                w.require(w.work(root,False)==0,"PRICE_WORKER_SOURCE_REVIEW")
                with closing(w.connect(root/"queue.db")) as db:
                    w.gate(db);after=b.counts(db)
                w.require(b.progress(before,after),"NO_VALID_PRICE_PROGRESS")
            price_used=after["requests"]-before["requests"]
            flow_state=f.ledger(root)
            flow_used=0
            if plan(price_used,flow_state["pending"]):
                # Full cooldown after last price response, not only request start.
                time.sleep(5)
                flow_used=f.collect(root,flow_state)
                after_flow=f.ledger(root)
                w.require(flow_used==2 and after_flow["network_requests"]-flow_state["network_requests"]==2
                    and len(after_flow["pending"])==len(flow_state["pending"])-1,"FLOW_PROGRESS")
                flow_state=after_flow
                time.sleep(5)
            w.require(price_used+flow_used<=w.MAX_REQUESTS,"COMBINED_REQUEST_BUDGET")
            print("COMBINED_PROGRESS:",json.dumps({"price":after,"flow":{**flow_state,"pending":len(flow_state["pending"])},
                "requests_this_run":price_used+flow_used,"request_budget":w.MAX_REQUESTS,"decision":"NO_TRADE","ranking_eligible":False}),flush=True)
            if not after["pending"] and not flow_state["pending"]:
                b.finish_hold(root,"INITIAL_PRICE_AND_FLOW_QUEUES_EXHAUSTED")
                print("COMBINED_COMPLETE: NO_PENDING_MAPPED_SYMBOLS",flush=True)
            else:
                w.require(price_used+flow_used>0,"COMBINED_NO_PROGRESS")
                (root/b.HOLD).unlink();b.fsync_dir(root)
            return 0
        except Exception as exc:
            why=w.reason(exc)
            try:b.finish_hold(root,why)
            except Exception:pass
            print("COMBINED_STOP:",why,flush=True)
            return 2
if __name__=="__main__":
    try:
        w.require(os.geteuid()==0,"ROOT_REQUIRED")
        raise SystemExit(execute(w.ROOT))
    except Exception as exc:
        print("COMBINED_STOP:",w.reason(exc),flush=True);raise SystemExit(2)
