"""Independent, root-owned updater. Only owner-signed exact target bytes activate.
This directory is never a permitted remote update target."""
import os,subprocess,time,fcntl,json,sys
from pathlib import Path
from core import *
from update_protocol import valid_manifest,TARGETS,PUBLIC,VERSION
from health import discover,check

PRIVATE=Path("/var/lib/atlas-admin-v4-updater")
TX=PRIVATE/"active.json"
HISTORY=PRIVATE/"history"
def run(*args,timeout=60):
    p=subprocess.run(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=timeout,env=ENV)
    need(p.returncode==0,"COMMAND_FAILED")
def verify(f):
    mbytes,_=safe_regular(f/"manifest.json")
    m=valid_manifest(json.loads(mbytes)); need(canonical(m)==mbytes,"CANONICAL_MANIFEST")
    sig,_=safe_regular(f/"signature"); need(len(sig)==64,"SIGNATURE_SIZE")
    # Snapshot all bytes into the updater's private directory, inaccessible to broker.
    stage=PRIVATE/("stage-"+m["id"]); stage.mkdir(mode=0o700)
    atomic(stage/"manifest.json",mbytes); atomic(stage/"signature",sig)
    run("/usr/bin/openssl","pkeyutl","-verify","-pubin","-inkey",str(PUBLIC),"-rawin","-in",str(stage/"manifest.json"),"-sigfile",str(stage/"signature"))
    need(m["from_version"]==VERSION.read_text().strip(),"VERSION_CONFLICT")
    for n,row in m["files"].items():
        old,mode=safe_regular(TARGETS[n]); need(digest(old)==row["before"],"BASELINE_CHANGED")
        new,_=safe_regular(f/("staged-"+n)); need(digest(new)==row["after"] and len(new)==row["bytes"],"PACKAGE_INTEGRITY")
        compile(new,n,"exec")
        atomic(stage/("old-"+n),old); atomic(stage/("new-"+n),new); save(stage/("mode-"+n),{"mode":mode})
    return m,stage
def status(f,s,**extra):
    r=load(f/"record.json"); r.update(state=s,**extra); save(f/"record.json",r)
def restart():
    run("/usr/bin/systemctl","restart","atlas-admin-v4.service")
    run("/usr/bin/systemctl","restart","portfolio-mcp.service")
def rollback(t):
    m=t["manifest"]; stage=PRIVATE/("stage-"+m["id"])
    f=UPDATES/m["id"]
    for n,row in m["files"].items():
        b,_=safe_regular(stage/("old-"+n)); need(digest(b)==row["before"],"ROLLBACK_INTEGRITY")
        mode=load(stage/("mode-"+n))["mode"]
        atomic(TARGETS[n],b,mode)
    atomic(VERSION,m["from_version"].encode()+b"\n",0o644)
    restart(); check(set(t["tools"]),True,60)
    status(f,"ROLLED_BACK",finished=time.time())
    save(HISTORY/(m["id"]+".json"),{**t,"result":"ROLLED_BACK"})
    TX.unlink(); fsync_dir(PRIVATE)
def apply(f):
    m,stage=verify(f)
    _,names=discover()
    t={"manifest":m,"tools":sorted(names),"started":time.time()}
    save(TX,t)
    status(f,"APPLYING")
    for n,row in m["files"].items():
        # Recheck original baseline directly before replacement.
        old,mode=safe_regular(TARGETS[n]); need(digest(old)==row["before"],"BASELINE_CHANGED")
        new,_=safe_regular(stage/("new-"+n)); need(digest(new)==row["after"],"STAGED_INTEGRITY")
        atomic(TARGETS[n],new,mode)
    atomic(VERSION,m["to_version"].encode()+b"\n",0o644)
    restart(); check(set(names),True,60)
    for n,row in m["files"].items(): need(digest(safe_regular(TARGETS[n])[0])==row["after"],"POST_WRITE_CHECK")
    status(f,"APPLIED",finished=time.time()); save(HISTORY/(m["id"]+".json"),{**t,"result":"APPLIED"})
    TX.unlink(); fsync_dir(PRIVATE)
def main():
    with (PRIVATE/"lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if TX.exists():
            rollback(load(TX)); return
        for f in sorted(UPDATES.iterdir()):
            if not ID.fullmatch(f.name): continue
            try:
                safe_dir(f); r=load(f/"record.json")
                if r.get("state")!="PENDING_VERIFICATION": continue
                try: apply(f)
                except Exception as e:
                    if TX.exists(): rollback(load(TX))
                    else: status(f,"REJECTED",error_type=type(e).__name__)
                return
            except FileNotFoundError: continue
if __name__=="__main__": main()
