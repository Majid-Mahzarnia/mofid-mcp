#!/usr/bin/env python3
"""Root-only orchestration of bounded, identical-queue map refresh."""
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import shutil
import stat
import subprocess
import tempfile
import time
import discovery as d
import identity_refresh as r
import identity_promote as p
import identity_migration as migration
import worker as collection_worker

APP=Path("/opt/portfolio-codal-collector")
STATE=Path("/var/lib/portfolio-codal-collector")
AUDIT=Path("/var/lib/portfolio-capital-audit")
CONTROL=Path("/var/lib/portfolio-codal-identity-refresh")
MAP=APP/"market-map.json"
DB=STATE/"persistent-collection.sqlite3"
CT="portfolio-codal-collector.timer"
PT="portfolio-codal-progress.timer"
CS="portfolio-codal-collector.service"
PS="portfolio-codal-progress.service"
DUE=4*86400
def require(ok,reason):
    if not ok:raise d.Stop(reason)
def command(*args):
    subprocess.run(args,check=True)
def output(*args):
    return subprocess.check_output(args,text=True).strip()
def status(mapping,now,review=False):
    if review:return "REVIEW_REQUIRED",None
    stamps=[r.stamp(mapping[k]) for k in ("market_export_at","catalog_discovery_at")]
    age=max((now-v).total_seconds() for v in stamps)
    require(all(v<=now for v in stamps),"CLOCK_REVIEW")
    return ("DUE" if age>=DUE else "NOT_DUE"),int(age)
def record(path,data):
    p.atomic(path,json.dumps(data,ensure_ascii=False,indent=2).encode(),0,0,0o600)
def private_root(path):
    s=path.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o077,"CONTROL_DIRECTORY")
def pair(expected,full=False):
    raw=p.read(MAP,0,16*1024*1024)
    require(hashlib.sha256(raw).hexdigest()==expected,"ACTIVE_MAP_HASH")
    with p.db_open(DB) as db:
        meta=dict(db.execute("SELECT key,value FROM meta"))
        require(meta.get("map_sha256")==expected and meta.get("decision")=="NO_TRADE","STATE_SOURCE_MISMATCH")
        if full:migration.integrity(db)
        blocked=False
        if db.execute(
            "SELECT 1 FROM queue WHERE status LIKE 'BLOCKED%' LIMIT 1"
        ).fetchone():
            try:
                collection_worker.isolated_network_failures(db)
            except Exception:
                blocked=True
    return blocked
def quiesce():
    command("systemctl","stop",CT,PT)
    deadline=time.monotonic()+225
    while time.monotonic()<deadline:
        states=[output("systemctl","show",u,"-p","ActiveState","--value") for u in (CS,PS)]
        if states==["inactive","inactive"]:return
        if "failed" in states:raise d.Stop("SERVICE_FAILED_REVIEW")
        time.sleep(1)
    raise d.Stop("QUIESCE_TIMEOUT")
def transient(name,user,group,write,network,*args):
    common=["systemd-run","--unit="+name,"--wait","--collect","--pipe","-p","Type=oneshot",
        "-p","User="+user,"-p","Group="+group,"-p","UMask=0077","-p","NoNewPrivileges=yes",
        "-p","ProtectSystem=strict","-p","PrivateTmp=yes","-p","PrivateDevices=yes",
        "-p","ProtectKernelTunables=yes","-p","ProtectKernelModules=yes","-p","ProtectControlGroups=yes",
        "-p","RestrictSUIDSGID=yes","-p","CapabilityBoundingSet=","-p","CPUQuota=50%","-p","Nice=15",
        "-p","MemoryMax=384M","-p","LimitFSIZE=32M","-p","TimeoutStartSec=120s",
        "-p","ReadWritePaths="+str(write),"-p","PrivateNetwork="+("no" if network else "yes"),
        "-p","RestrictAddressFamilies="+("AF_INET AF_INET6 AF_UNIX" if network else "AF_UNIX")]
    if network:
        common+=["-p","ProtectHome=yes","-p","ReadOnlyPaths="+str(STATE),"-p",
            "InaccessiblePaths=/var/lib/portfolio-capital-engine /var/lib/portfolio-control-center /etc/portfolio /opt/mofid-agent /run/mofid-browser"]
    else:common+=["-p","ProtectHome=read-only"]
    command(*common,"/usr/bin/python3","-B",*map(str,args))
def execute(check_only=False):
    require(os.geteuid()==0,"ROOT_REQUIRED")
    private_root(CONTROL)
    lock=os.open(CONTROL/"auto.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise d.Stop("AUTO_REFRESH_BUSY") from None
        marker=CONTROL/"review-required.json"
        if os.path.lexists(marker):
            print("IDENTITY_AUTO: REVIEW_REQUIRED; NO AUTOMATIC RETRY",flush=True)
            return 2
        mapping,old_hash,_=r.identity(MAP)
        now=dt.datetime.now(dt.timezone.utc)
        state,age=status(mapping,now)
        print("IDENTITY_AUTO:",state,"AGE_SECONDS:",age,flush=True)
        if pair(old_hash):
            print("IDENTITY_AUTO: BLOCKED_QUEUE_REVIEW",flush=True)
            return 2
        if check_only or state=="NOT_DUE":return 0
        for timer in (CT,PT):
            command("systemctl","is-active","--quiet",timer)
            command("systemctl","is-enabled","--quiet",timer)
        require(AUDIT.lstat().st_uid==0 and stat.S_ISDIR(AUDIT.lstat().st_mode) and not AUDIT.stat().st_mode&0o022,"AUDIT_DIRECTORY")
        require(sum(1 for _ in AUDIT.glob("codal-identity-auto-*"))<365,"AUDIT_RETENTION_REVIEW")
        require(shutil.disk_usage(AUDIT).free>=1024*1024*1024,"DISK_RESERVE")
        run=Path(tempfile.mkdtemp(prefix="codal-identity-auto-",dir=AUDIT));run.chmod(0o755)
        print("IDENTITY_AUTO_DIR:",run,flush=True)
        user=pwd.getpwnam("portfolio-codal");market=pwd.getpwnam("mofid-agent")
        export=run/"export";results=run/"results";backup=run/"backup"
        for path,uid,gid in ((export,market.pw_uid,market.pw_gid),(results,user.pw_uid,user.pw_gid),(backup,0,0)):
            path.mkdir(mode=0o700);os.chown(path,uid,gid)
        attempt={"status":"IN_PROGRESS","generated_at":now.isoformat(),"old_hash":old_hash,"run":str(run),"decision":"NO_TRADE"}
        record(marker,attempt)
        # Persist the review marker before any source request or timer change.
        stopped=False
        promoted=False
        try:
            stopped=True
            quiesce()
            require(not pair(old_hash,True),"BLOCKED_QUEUE_REVIEW")
            transient("capital-auto-export-"+str(os.getpid()),"mofid-agent","mofid-agent",export,False,
                APP/"market_map.py","--export-universe",export/"universe.json")
            raw=p.read(export/"universe.json",market.pw_uid,4*1024*1024,True)
            universe=run/"universe.json";p.atomic(universe,raw,0,0,0o644)
            transient("capital-auto-catalog-"+str(os.getpid()),"portfolio-codal","portfolio-codal",results,True,
                APP/"identity_refresh.py","--old-map",MAP,"--universe",universe,"--output-dir",results,
                "--collector-lock",STATE/"worker.lock")
            candidate=results/"candidate/market-map.json"
            report=r.compare(MAP,candidate)
            require(report["previous_map_sha256"]==old_hash,"ACTIVE_MAP_CHANGED")
            require(report["status"]=="UNCHANGED_QUEUE_CANDIDATE","IDENTITY_DIFF_REVIEW")
            new_hash=report["candidate_map_sha256"]
            p.promote(MAP,candidate,DB,backup,old_hash,new_hash,user.pw_uid,user.pw_gid,dt.datetime.now(dt.timezone.utc))
            promoted=True
            require(not pair(new_hash,True),"POST_PROMOTION_BLOCKED")
            command("systemctl","start",PS)
            mapping=json.loads(p.read(MAP,0,16*1024*1024))
            public=json.loads(p.read(Path("/var/lib/portfolio-codal-public/latest.json"),user.pw_uid,16384))
            require(public.get("identity_map_status")=="FRESH" and public.get("decision")=="NO_TRADE"
                and public.get("status") not in ("UNAVAILABLE","MAP_STALE","BLOCKED_REVIEW")
                and all(public.get(k)==mapping[k] for k in ("market_export_at","catalog_discovery_at")),"PUBLISHER_ACCEPTANCE")
            command("systemctl","start",CT,PT)
            for timer in (CT,PT):command("systemctl","is-active","--quiet",timer)
            record(CONTROL/"last-success.json",{**attempt,"status":"PROMOTED","new_hash":new_hash})
            marker.unlink();p.syncdir(CONTROL)
            print("IDENTITY_AUTO: PROMOTED; NO_TRADE",flush=True)
            return 0
        except BaseException as ex:
            restored=False
            if stopped and not promoted:
                try:
                    pair(old_hash,True)
                    audit=backup/"promotion.json"
                    require(not audit.exists() or json.loads(audit.read_text())["status"]=="ROLLED_BACK","PROMOTION_STATE_REVIEW")
                    command("systemctl","start",CT,PT);restored=True
                except Exception:pass
            record(marker,{**attempt,"status":"REVIEW_REQUIRED","error_type":type(ex).__name__,"reason":str(ex)[:160] if isinstance(ex,d.Stop) else None,"old_timers_restored":restored})
            print("IDENTITY_AUTO: REVIEW_REQUIRED; NO AUTOMATIC RETRY; TIMERS_RESTORED:",restored,flush=True)
            return 2
    finally:os.close(lock)
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--check-only",action="store_true")
    args=parser.parse_args()
    return execute(args.check_only)
if __name__=="__main__":raise SystemExit(main())
