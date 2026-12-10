#!/usr/bin/env python3
"""Root-only offline replay of archived fundamentals and allowlisted publication."""
import contextlib
import datetime as dt
import os
from pathlib import Path
import pwd
import shutil
import stat
import sys
import tempfile
import pipeline_common as pc
import final_decision as final
from dashboard.final_snapshot import final_decision_view

AUDIT=Path("/var/lib/portfolio-capital-audit")
def unavailable():
    return {"schema_version":"capital.final-decision-public.1","status":"UNAVAILABLE","decision":"NO_TRADE","forecast_status":"UNKNOWN","trade_actions_available":False}
def public(d):
    s=pc.PUBLIC.lstat()
    pc.require(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022 and pc.PUBLIC.resolve()==pc.PUBLIC,"PUBLIC_DIRECTORY")
    pc.atomic(pc.PUBLIC/"final-decision.json",d,0o644,65536)
def main():
    pc.require(os.geteuid()==0,"ROOT_REQUIRED")
    if sys.argv[1:]==["--invalidate"]:
        public(unavailable());print("FINAL_PUBLICATION_INVALIDATED");return
    pc.require(not sys.argv[1:],"NO_ARGUMENTS")
    uid=pwd.getpwnam("mofid-agent").pw_uid
    pc.directory(pc.ROOTSTATE,0)
    # The only privileged reads are the completed generation and the fixed
    # archived financial evidence. No network or browser access.
    with pc.lock(pc.STATE,uid,False):
        reports,manifest=pc.generation(pc.STATE,uid,dt.datetime.now(dt.timezone.utc))
        with tempfile.TemporaryDirectory(prefix="fundamental-",dir=pc.ROOTSTATE) as folder:
            out=Path(folder)
            sys.path.insert(0,str(Path(__file__).parent/"codal"))
            import fundamental_quality as f
            with open(os.devnull,"w") as sink,contextlib.redirect_stdout(sink):
                f.run(AUDIT,AUDIT/"codal-financial-evidence-y2R35q/results",
                    AUDIT/"codal-accounting-extension-3hQiZ9/results",
                    AUDIT/"codal-template-batch-MclqDG/results",out)
            reports["fundamental"],_=pc.read(out/"fundamental-quality.json",0,16*1024*1024)
            now=dt.datetime.now(dt.timezone.utc)
            decision,private=final.integrate(reports,now)
            sanitized=final_decision_view(decision,now)
            pc.require(sanitized["status"]=="RESEARCH_ONLY","FINAL_PUBLICATION_STALE")
            pc.atomic(pc.ROOTSTATE/"private-status.json",private)
            pc.atomic(pc.ROOTSTATE/"research-status.json",{"generation":manifest["generation"],"fundamental_basis":"FIXED_SIX_ARCHIVED_REPORTS_OFFLINE_REPLAY_NOT_NEW_DISCLOSURES","generated_at":now.isoformat(),"source_hashes":{k:v for k,v in manifest["hashes"].items() if k!="portfolio"}})
            public(sanitized)
            print("FINAL_PIPELINE_PUBLICATION: PASS",sanitized["universe"],len(sanitized["blocking_reasons"]),flush=True)
if __name__=="__main__":main()
