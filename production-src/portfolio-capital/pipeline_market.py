#!/usr/bin/env python3
"""Compute six reports from one immutable SQLite backup, never write source DB."""
import datetime as dt
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing
import pipeline_common as pc
import downside_research as downside
import market_context as context
import source_readiness as readiness
import entry_geometry as entry
import portfolio_replay as replay
import profit_protection as portfolio

DB=Path("/home/mofid-agent/database/market.db")
ARCHIVE=Path("/home/mofid-agent/market/raw")
PORTFOLIO=Path("/home/mofid-agent/reports/mofid-report.json")
def snapshot(src,dst):
    deadline=time.monotonic()+600
    with closing(sqlite3.connect(src.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as a,closing(sqlite3.connect(dst)) as b:
        a.execute("PRAGMA query_only=ON")
        size=a.execute("PRAGMA page_count").fetchone()[0]*a.execute("PRAGMA page_size").fetchone()[0]
        limit=min(8*1024**3,(shutil.disk_usage(dst.parent).free-1024**3)//3)
        pc.require(0<size<=limit,"DATABASE_SIZE_LIMIT_OR_DISK_RESERVE")
        # No recursive SQLite calls from callback: capture page size first.
        page_size=a.execute("PRAGMA page_size").fetchone()[0]
        def checked(status,remaining,total):
            pc.require(time.monotonic()<deadline and total*page_size<=limit,"BACKUP_LIMIT")
        a.backup(b,pages=256,progress=checked,sleep=.05)
        pc.require(b.execute("PRAGMA quick_check").fetchall()==[("ok",)],"SNAPSHOT_INTEGRITY")
    dst.chmod(0o600)
def main():
    uid=os.geteuid();state=pc.STATE
    with pc.lock(state,uid,True):
        pc.require(shutil.disk_usage(state).free>=2*1024**3,"DISK_RESERVE")
        # Only clean exact generation directories created by this pipeline;
        # retain last committed generation until a new one is complete.
        old=None
        if (state/"current.json").exists():
            pointer,_=pc.read(state/"current.json",uid,4096);old=pointer["generation"]
            import re
            pc.require(isinstance(old,str) and re.fullmatch(r"cycle-[a-zA-Z0-9_]{8}",old),"POINTER")
        import re
        for path in state.iterdir():
            if re.fullmatch(r"cycle-[a-zA-Z0-9_]{8}",path.name) and path.name!=old:
                pc.directory(path,uid);shutil.rmtree(path)
        path=Path(tempfile.mkdtemp(prefix="cycle-",dir=state));db=path/"market.db"
        committed=False
        try:
            snapshot(DB,db)
            now=dt.datetime.now(dt.timezone.utc)
            hashes={}
            for name,fn in (("downside",lambda:downside.run(db,now)),("context",lambda:context.run(db,now)),("readiness",lambda:readiness.run(db,ARCHIVE,now)),("entry",lambda:entry.run(db,now)),("replay",lambda:replay.run(db,now))):
                result=fn()
                pc.require(result.get("decision")=="NO_TRADE","RESEARCH_CONTRACT")
                hashes[name]=pc.atomic(path/(name+".json"),result)
                del result
                print("PIPELINE_STAGE:",name,"PASS",flush=True)
            db.unlink()
            # Portfolio unavailability never prevents market research publication.
            pnow=dt.datetime.now(dt.timezone.utc)
            try:
                raw,_=pc.read(PORTFOLIO,uid,32*1024*1024)
                d,c,e=[pc.read(path/(k+".json"),uid)[0] for k in ("downside","context","entry")]
                pr=portfolio.run(raw,d,c,e,pnow)
            except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):
                pr={"schema_version":"capital.profit-protection.1","generated_at":pnow.isoformat(),
                    "status":"RESEARCH_ONLY","decision":"NO_TRADE","ranking_eligible":False,"trade_actions_available":False,
                    "portfolio_source_age_seconds":0,"portfolio_source_fresh":False,"holding_count":None,"portfolio_review_status":"UNAVAILABLE"}
            hashes["portfolio"]=pc.atomic(path/"portfolio.json",pr)
            manifest={"generation":path.name,"generated_at":now.isoformat(),"hashes":hashes}
            pc.atomic(path/"manifest.json",manifest,cap=4096)
            pc.atomic(state/"current.json",manifest,cap=4096);committed=True
            if old:
                prior=state/old;pc.directory(prior,uid);shutil.rmtree(prior)
            print("MARKET_GENERATION: PASS",path.name,flush=True)
        finally:
            if not committed:shutil.rmtree(path)
if __name__=="__main__":main()
