#!/usr/bin/env python3
"""Two-symbol historical flow evidence pilot, serialized by caller's price collector lock."""
import argparse
from collections import Counter
from contextlib import closing
import datetime as dt
import json
import os
from pathlib import Path
import time
import tsetmc_flow_pilot as f
import tsetmc_evidence_audit as a
import tsetmc_collector as w

TARGETS=("IRO1FOLD0001","IRO1BMLT0001")
MAX_REQUESTS=4
def source(root):
    w.r.private_dir(root);w.r.private_dir(root/"evidence")
    samples=[]
    with closing(a.ro(root/"queue.db")) as db:
        for i in TARGETS:
            row=db.execute("SELECT * FROM queue WHERE isin=?",(i,)).fetchone()
            w.require(row is not None and row["status"]=="DAILY_CANDIDATES_ONLY","PRICE_NOT_CAPTURED")
            requests=list(db.execute("SELECT * FROM requests WHERE isin=? ORDER BY id",(i,)))
            stored=list(db.execute("SELECT * FROM daily_candidates WHERE isin=? ORDER BY trade_date LIMIT ?",(i,a.MAX_ROWS+1)))
            w.require(len(stored)<=a.MAX_ROWS,"CANDIDATE_ROW_LIMIT")
            samples.append((row,requests,stored))
        db.rollback()
    return [(row,*a.replay(root,row,requests,stored,budget)) for budget in ([0],) for row,requests,stored in samples]
def compare(rows,traded,flows):
    items={d:f.comparison({"qTotTran5J":r[8],"qTotCap":r[10]},flows.get(d)) for d,r in sorted(traded.items())}
    return {"traded_days":len(traded),"comparison_counts":dict(Counter(v["status"] for v in items.values())),
        "flow_only_dates":sorted(set(flows)-set(rows)),
        "flow_on_no_trade_dates":sorted(k for k in flows if k in rows and rows[k][1]=="NO_TRADES" and any(flows[k][x] for x in f.FIELDS)),
        "windows":f.windows(sorted(traded),items),"daily_comparisons":[{"date":k,**v} for k,v in items.items()]}
def run(out):
    clients=[]
    report={"schema_version":"capital.tsetmc-multi-flow-pilot.1","status":"SOURCE_REVIEW_REQUIRED",
        "decision":"NO_TRADE","ranking_eligible":False,"flow_finality_verified":False,
        "production_database_writes":0,"money_flow_imports":0,"request_budget":MAX_REQUESTS,"symbols":[]}
    try:
        samples=source(w.ROOT)
        for row,rows,traded,events in samples:
            i=row["isin"];code=row["ins_code"];today=w.now().astimezone(w.t.TEHRAN).date()
            latest=max(traded);folder=out/i;folder.mkdir(mode=0o700)
            client=f.Client(folder,code);clients.append((i,client))
            obj=client.get("flow-history")
            flows,n=f.history(obj,today,min(rows),max(rows),code)
            w.require(latest in flows,"LATEST_FLOW_MISSING")
            one=client.get("flow-day",latest)
            w.require(f.record(one.get("clientType"),today,code)==flows[latest],"FLOW_SINGLE_DAY_MISMATCH")
            data=compare(rows,traded,flows)
            w.require(w.now().astimezone(w.t.TEHRAN).date()==today,"SESSION_DATE_CHANGED")
            d={"isin":i,"symbol":row["symbol"],"ins_code":code,"source_rows":n,"window_flow_rows":len(flows),
                "price_archive_replay":True,"single_day_replay":True,"latest_traded_date":latest,
                "flow_finality_verified":False,"ranking_eligible":False,**data}
            report["symbols"].append(d)
            print("FLOW_SYMBOL:",json.dumps({k:v for k,v in d.items() if k!="daily_comparisons"},ensure_ascii=False),flush=True)
            # A different Client instance has its own local rate timer. Wait
            # after this pair before the next symbol's first GET.
            if len(clients)<len(samples):time.sleep(5)
        w.require(len(report["symbols"])==2 and all(len(c.requests)==2 for _,c in clients),"REQUEST_INVENTORY")
        report["status"]="MULTI_SYMBOL_FLOW_CANDIDATES_ONLY"
    except Exception as exc:
        report["review_reason"]=w.reason(exc)
    report["requests"]=[{"isin":i,**r} for i,c in clients for r in c.requests]
    report["generated_at"]=w.stamp()
    report["limitations"]=["Same-provider aggregate and endpoint reconciliation, not proof of finality.",
        "Values remain in source units. Missing/mismatched rows have no derived metrics.",
        "The caller holds the price collector lock and durable hold. No automatic retry or promotion."]
    f.write_new(out/"multi-flow-pilot.json",w.encoded(report))
    print("MULTI_FLOW:",json.dumps({k:v for k,v in report.items() if k!="symbols"},ensure_ascii=False,indent=2),flush=True)
    return 0 if report["status"]=="MULTI_SYMBOL_FLOW_CANDIDATES_ONLY" else 2
def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output",type=Path,required=True);a=parser.parse_args()
    w.require(os.geteuid()==0 and a.output.name=="results","OUTPUT_SCOPE")
    f.private_dir(a.output);w.require(not any(a.output.iterdir()),"OUTPUT_NOT_EMPTY")
    raise SystemExit(run(a.output))
if __name__=="__main__":main()
