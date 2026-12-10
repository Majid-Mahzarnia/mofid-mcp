#!/usr/bin/env python3
"""Compare the unchanged statistical ranking on identical public market inputs."""
import argparse
import datetime as dt
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import tempfile
from contextlib import closing

def load(path,name):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def git_blob(data):
    return hashlib.sha1(("blob "+str(len(data))+"\0").encode()+data).hexdigest()

def compare(before_path,after_path,symbols,rows):
    # Both modules see exactly the same market data, and the same clock.
    class FrozenDateTime(dt.datetime):
        @classmethod
        def now(cls,tz=None):
            value=cls(2026,1,1,0,0,tzinfo=dt.timezone.utc)
            return value.astimezone(tz) if tz else value.replace(tzinfo=None)
    with tempfile.TemporaryDirectory(prefix="atlas-ranking-baseline-") as tmp:
        path=Path(tmp)/"public-market.db"
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE market_universe(isin TEXT PRIMARY KEY, symbol TEXT, company TEXT, asset_group TEXT, price_irr REAL, trade_value_irr REAL)")
            db.executemany("INSERT INTO market_universe VALUES(?,?,?,?,?,?)",rows)
        a=load(before_path,"rank_before");b=load(after_path,"rank_after")
        for m in (a,b):
            m.DATABASE=path.as_uri()+"?mode=ro";m.datetime=FrozenDateTime
        x=a.build_statistical_ranking(symbols)
        y=b.build_statistical_ranking(symbols)
        if x!=y:raise AssertionError("LEGACY_RANKING_OUTPUT_CHANGED")
        canonical=json.dumps(x,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
        return {"status":"PASS","identical_full_output":True,"input_symbols":len(symbols),
            "input_universe_rows":len(rows),"output_candidates":x["eligible_candidates"],
            "output_sha256":hashlib.sha256(canonical).hexdigest(),
            "before_git_blob":git_blob(before_path.read_bytes()),"after_git_blob":git_blob(after_path.read_bytes()),
            "clock_frozen_for_comparison":True}

def live(before,after,db_path,snapshot_path):
    if snapshot_path.stat().st_size>12000000:raise ValueError("SNAPSHOT_SIZE")
    snapshot=json.loads(snapshot_path.read_text())
    age=dt.datetime.now(dt.timezone.utc).timestamp()-snapshot["generated_epoch"]
    if snapshot["version"]!="1.31.0" or snapshot["status"]!="OK" or not 0<=age<=360:
        raise ValueError("SNAPSHOT_NOT_FRESH")
    # The publisher snapshot and the market DB may be asynchronous. This is
    # an identical-input comparison, not a reconstruction of a publisher run.
    with closing(sqlite3.connect(db_path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        rows=db.execute("SELECT isin,symbol,company,asset_group,price_irr,trade_value_irr FROM market_universe ORDER BY isin").fetchall()
    result=compare(before,after,snapshot["symbols"],rows)
    result["snapshot_generated_at"]=snapshot["generated_at"]
    return result

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--before",type=Path,required=True)
    parser.add_argument("--after",type=Path,required=True)
    parser.add_argument("--db",type=Path,default=Path("/home/mofid-agent/database/market.db"))
    parser.add_argument("--snapshot",type=Path,default=Path("/var/lib/portfolio-status/latest.json"))
    a=parser.parse_args()
    result=live(a.before,a.after,a.db,a.snapshot)
    if result["before_git_blob"]!=result["after_git_blob"]:
        raise SystemExit("Legacy source differs; review before integration")
    print("LEGACY_RANKING_IDENTICAL_INPUT: "+json.dumps(result,ensure_ascii=False))
if __name__=="__main__":
    main()
