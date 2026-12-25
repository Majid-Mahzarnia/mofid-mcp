import contextlib, fcntl, hashlib, json, os, pwd, re, shutil, sqlite3, stat, subprocess, sys, tempfile, time, uuid
from pathlib import Path

TROOT=Path("/var/lib/portfolio-capital-audit/tsetmc-collector-v1/state")
TCODE=TROOT.parent/"code"
CROOT=Path("/var/lib/portfolio-codal-collector")
CCODE=Path("/opt/portfolio-codal-collector")
TI="IRO1NORI0001"
CI="IRO1AZAB0001"
RUN_ID=21
STATE=Path("/var/lib/atlas-collector-recovery")
STAGING=Path("/var/lib/atlas-collector-recovery-staging")
POLICY=Path("/etc/atlas-collector-recovery/authorization.json")
SCOPE="20261219-tsetmc-502-codal-21"
SCHEMA="atlas.collector-recovery.1"
RESUME=STATE/"resume.json"
STATUS=STATE/"status.json"
TIMER_ALLOW=frozenset({"portfolio-tsetmc-bootstrap.timer","portfolio-codal-collector.timer","portfolio-codal-identity-refresh.timer"})

T_SERVICE="portfolio-tsetmc-bootstrap.service"
T_TIMER="portfolio-tsetmc-bootstrap.timer"
C_SERVICE="portfolio-codal-collector.service"
C_TIMER="portfolio-codal-collector.timer"
I_SERVICE="portfolio-codal-identity-refresh.service"
I_TIMER="portfolio-codal-identity-refresh.timer"
T_PINS={
 "tsetmc_combined_bootstrap.py":"e39f4f872bd6b2379e2d4fb5d3f37b81ff00df544b8d7896d2b7acd00f63011d",
 "tsetmc_flow_queue.py":"fac02e04a0adf53ef9b912b7638e92825f8e960f7f328415558f46866f8c0b36",
 "tsetmc_progress.py":"b1e2b644d4b2612abf48698649a72071fcdb6d38dccc75503b1f7638e9d24522",
 "tsetmc_collector.py":"13fc93a14637586c81ad5c22a173623c6810a3281bddbdffcfc2ec366541bdad",
 "tsetmc_bootstrap.py":"dd57b926b1c82e7245fdc39d8f022a01b80bcad98bab5f256aabea7074c29867",
 "tsetmc_evidence_audit.py":"a4c82856f78270141b990ac493b1f52258ae3be6112603d9fdd5742ca46a74ab",
 "tsetmc_catalog_refresh.py":"c762aab01d3cbfc98a9d9a5482470be59f4e56a5d8f387202ebe9b355ca38157",
 "tsetmc_quarantine_recovery.py":"b010995dc952f279cfe44dd4e0cc3da77cb0beda915663bd94e996227f62fb24",
}
C_PINS={"worker.py":"0399a43ad20914f1584c00be057f8ce8d3028155ecb8adef4152409e3cf11751",
        "discovery.py":"d81bcd66aae260bffa3bab51da77d67667080ea733af819b3c3d56d03426dcec"}
def must(ok,reason):
    if not ok: raise RuntimeError(reason)
def sha(path):
    with open(path,"rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def fsync_dir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
def private_file(path,uid=0):
    st=path.lstat()
    must(stat.S_ISREG(st.st_mode) and st.st_uid==uid and st.st_nlink==1 and not st.st_mode&0o077,"UNSAFE_FILE:"+str(path))
def private_dir(path,uid=0):
    st=path.lstat()
    must(stat.S_ISDIR(st.st_mode) and st.st_uid==uid and not st.st_mode&0o077 and path.resolve()==path,"UNSAFE_DIR:"+str(path))
def write_new(path,raw):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:
        f.write(raw);f.flush();os.fsync(f.fileno())
    fsync_dir(path.parent)
def write_json(path,obj):write_new(path,json.dumps(obj,ensure_ascii=False,sort_keys=True,indent=2).encode()+b"\n")
def atomic_json(path,obj):
    fd,tmp=tempfile.mkstemp(prefix=".atlas-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as file:
            file.write(json.dumps(obj,sort_keys=True,separators=(",",":")).encode()+b"\n")
            file.flush();os.fsync(file.fileno())
        os.replace(tmp,path);fsync_dir(path.parent)
    finally:
        if os.path.lexists(tmp):os.unlink(tmp)
def read_private_json(path):
    private_file(path)
    must(path.stat().st_size<=16384,"STATE_SIZE")
    return json.loads(path.read_bytes())
def valid_backup(value):
    must(type(value) is str and re.fullmatch(r"[a-f0-9]{32}",value) is not None,"BACKUP_ID")
    p=STATE/"backups"/value
    private_dir(p)
    return p
def state():
    d=read_private_json(STATUS)
    must(type(d) is dict and d.get("schema")==SCHEMA and d.get("scope")==SCOPE,"STATE_CONTRACT")
    return d
def pin_dir(root,pins):
    for parent in (root,*root.parents):
        st=parent.lstat()
        must(parent.resolve()==parent and stat.S_ISDIR(st.st_mode) and st.st_uid==0 and not st.st_mode&0o022,"UNTRUSTED_SOURCE_PARENT")
    for name,pin in pins.items():
        p=root/name;s=p.lstat()
        must(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022 and sha(p)==pin,"SOURCE_PIN_MISMATCH:"+str(p))
def service_state(unit):
    return subprocess.check_output(["/usr/bin/systemctl","show",unit,"-p","ActiveState","--value"],text=True,timeout=10).strip()
def systemctl(*args):subprocess.run(["/usr/bin/systemctl","--no-ask-password",*args],check=True,timeout=20,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def cleanup_timers():
    if not os.path.lexists(RESUME):return
    d=read_private_json(RESUME)
    timers=d.get("timers")
    must(type(timers) is list and len(timers)==len(set(timers)) and set(timers)<=TIMER_ALLOW,"TIMER_SCOPE")
    for timer in timers:
        if service_state(timer)!="active":systemctl("start",timer)
    RESUME.unlink();fsync_dir(STATE)
@contextlib.contextmanager
def paused(timers,services):
    must(set(timers)<=TIMER_ALLOW and not os.path.lexists(RESUME),"TIMER_RESUME_PENDING")
    active=[]
    for timer in timers:
        status=service_state(timer)
        must(status in ("active","inactive","failed"),"TIMER_TRANSITION")
        if status=="active":active.append(timer)
    # Durable record precedes any timer stop; ExecStopPost handles cancellation.
    write_json(RESUME,{"timers":active})
    try:
        for timer in active:systemctl("stop",timer)
        for timer in timers:must(service_state(timer) in ("inactive","failed"),"TIMER_STILL_ACTIVE")
        for service in services:
            must(service_state(service) in ("inactive","failed"),"SERVICE_BUSY")
        yield
    finally:cleanup_timers()
def connect_ro(path):
    return sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=10)
def db_check(db):
    must(db.execute("PRAGMA quick_check").fetchall()==[("ok",)],"SQLITE_INTEGRITY")
    must(not db.execute("PRAGMA foreign_key_check").fetchall(),"SQLITE_FOREIGN_KEYS")
def counts(db):
    return {t:db.execute("SELECT COUNT(*) FROM "+t).fetchone()[0] for t in ("queue","runs","requests","versions","sightings")}
def tmods():
    pin_dir(TCODE,T_PINS)
    # This is existing, pinned project code; no downloaded modules.
    sys.path.insert(0,str(TCODE))
    import tsetmc_collector as w
    import tsetmc_bootstrap as b
    import tsetmc_flow_queue as f
    return w,b,f
def flow_inventory(folder):
    private_dir(folder)
    names={x.name for x in folder.iterdir()}
    must(names in ({"attempt.json"},{"attempt.json","flow-history.json"}),"FLOW_INCIDENT_CHANGED")
    for name in names:private_file(folder/name)
    return names
def history_manifest(f,info):
    return {"schema_version":f.HISTORY_PRESERVATION_SCHEMA,"name":"flow-history.json","status":"FAILED_ATTEMPT_RAW_ONLY",**info}
def copy_history(f,src,dst,info):
    # Copy only the exact root-owned raw capture; no JSON interpretation.
    must(f.abandoned_history_info(src)==info,"FLOW_HISTORY_CHANGED")
    fd=os.open(dst,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as out:
        rfd=os.open(src,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(rfd,"rb") as file:
            st=os.fstat(file.fileno())
            must(stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_nlink==1 and not st.st_mode&0o077 and st.st_size==info["bytes"],"FLOW_HISTORY_CHANGED")
            remain=info["bytes"]
            while remain:
                chunk=file.read(min(remain,1024*1024));must(bool(chunk),"FLOW_HISTORY_TRUNCATED")
                out.write(chunk);remain-=len(chunk)
            must(file.read(1)==b"","FLOW_HISTORY_GREW")
        out.flush();os.fsync(out.fileno())
    fsync_dir(dst.parent)
    must(f.abandoned_history_info(dst)==info and f.abandoned_history_info(src)==info,"FLOW_HISTORY_BACKUP_MISMATCH")
def t_apply(backup):
    w,b,f=tmods()
    must(w.ROOT==TROOT,"TSETMC_ROOT_MISMATCH")
    with w.locked(TROOT):
        private_dir(TROOT)
        hold=TROOT/b.HOLD;folder=TROOT/f.FLOW_DIR/TI
        archive=TROOT/f.ABANDONED_DIR;dest=archive/TI
        names=flow_inventory(folder);private_file(hold)
        history=f.abandoned_history_info(folder/"flow-history.json") if "flow-history.json" in names else None
        must(not os.path.lexists(archive),"FLOW_ARCHIVE_ALREADY_EXISTS")
        attempt_raw=(folder/"attempt.json").read_bytes();hold_raw=hold.read_bytes()
        a=json.loads(attempt_raw);h=json.loads(hold_raw)
        must(a["isin"]==TI and a["request_budget"]==2 and a["automatic_retry"] is False,"FLOW_ATTEMPT_CONTRACT")
        must(h["reason"]=="HTTP_STOP_502" and h["automatic_retry"] is False,"TSETMC_HOLD_CHANGED")
        must(w.ts(a["started_at"])<=w.ts(h["recorded_at"])<=w.now(),"TSETMC_TIME_CONTRACT")
        private_file(TROOT/"queue.db")
        f.price_source(TROOT,TI)
        with contextlib.closing(connect_ro(TROOT/"queue.db")) as db:
            db_check(db)
            must(not db.execute("SELECT 1 FROM requests WHERE status!='CAPTURED' LIMIT 1").fetchone(),"TSETMC_REQUEST_NOT_CAPTURED")
            must(not db.execute("SELECT 1 FROM queue WHERE status='RUNNING' OR status LIKE 'BLOCKED%' LIMIT 1").fetchone(),"TSETMC_QUEUE_NOT_IDLE")
        original_db=sha(TROOT/"queue.db")
        write_new(backup/"tsetmc-attempt.json",attempt_raw)
        write_new(backup/"tsetmc-hold.json",hold_raw)
        if history is not None:copy_history(f,folder/"flow-history.json",backup/"tsetmc-flow-history.json",history)
        write_json(backup/"tsetmc-manifest.json",{"isin":TI,"queue_sha256":original_db,"attempt_sha256":sha(backup/"tsetmc-attempt.json"),"hold_sha256":sha(backup/"tsetmc-hold.json"),"history":history})
        moved=False
        try:
            archive.mkdir(mode=0o700);fsync_dir(TROOT)
            os.rename(folder,dest);moved=True;fsync_dir(folder.parent);fsync_dir(archive)
            write_new(dest/"bootstrap-hold.json",hold_raw)
            if history is not None:
                must(f.abandoned_history_info(dest/"flow-history.json")==history,"FLOW_HISTORY_CHANGED")
                write_json(dest/"history-preservation.json",history_manifest(f,history))
            state=f.ledger(TROOT)
            must(state["reserved_failed_requests"]==2 and TI in state["pending"],"FLOW_RECOVERY_POSTCHECK")
            must(sha(TROOT/"queue.db")==original_db,"TSETMC_DB_CHANGED")
            must(hold.read_bytes()==hold_raw,"TSETMC_HOLD_CHANGED")
            hold.unlink();fsync_dir(TROOT)
            print("TSETMC_RECOVERY: PASS; RESERVED_FAILED_REQUESTS=2; NO_TRADE",flush=True)
            print(json.dumps({**state,"pending":len(state["pending"])},ensure_ascii=False),flush=True)
        except BaseException:
            if not os.path.lexists(hold):write_new(hold,hold_raw)
            if moved:
                p=dest/"bootstrap-hold.json"
                if p.exists():
                    must(p.read_bytes()==hold_raw,"ARCHIVED_HOLD_CHANGED")
                    p.unlink();fsync_dir(dest)
                manifest=dest/"history-preservation.json"
                if manifest.exists():
                    must(history is not None and read_private_json(manifest)==history_manifest(f,history),"ARCHIVED_HISTORY_MANIFEST_CHANGED")
                    manifest.unlink();fsync_dir(dest)
                if history is not None:must(f.abandoned_history_info(dest/"flow-history.json")==history,"ARCHIVED_HISTORY_CHANGED")
                os.rename(dest,folder);fsync_dir(folder.parent);fsync_dir(archive)
            if archive.is_dir() and not list(archive.iterdir()):archive.rmdir();fsync_dir(TROOT)
            raise
def t_rollback(backup):
    w,b,f=tmods()
    with w.locked(TROOT):
        hold=TROOT/b.HOLD;folder=TROOT/f.FLOW_DIR/TI;archive=TROOT/f.ABANDONED_DIR;dest=archive/TI
        meta=json.loads((backup/"tsetmc-manifest.json").read_bytes())
        must(meta["isin"]==TI and sha(backup/"tsetmc-attempt.json")==meta["attempt_sha256"] and sha(backup/"tsetmc-hold.json")==meta["hold_sha256"],"TSETMC_BACKUP_INVALID")
        must(not os.path.lexists(hold) and not os.path.lexists(folder) and sha(TROOT/"queue.db")==meta["queue_sha256"],"TSETMC_ROLLBACK_REFUSED_NEW_ACTIVITY")
        private_dir(archive);private_dir(dest)
        history=meta.get("history")
        expected={"attempt.json","bootstrap-hold.json"}
        if history is not None:expected|={"flow-history.json","history-preservation.json"}
        must({p.name for p in archive.iterdir()}=={TI} and {p.name for p in dest.iterdir()}==expected,"TSETMC_ARCHIVE_CHANGED")
        if history is not None:
            must(f.abandoned_history_info(dest/"flow-history.json")==history and f.abandoned_history_info(backup/"tsetmc-flow-history.json")==history and read_private_json(dest/"history-preservation.json")==history_manifest(f,history),"ARCHIVED_HISTORY_CHANGED")
        must(sha(dest/"attempt.json")==meta["attempt_sha256"] and sha(dest/"bootstrap-hold.json")==meta["hold_sha256"],"TSETMC_ARCHIVE_CHANGED")
        write_new(hold,(backup/"tsetmc-hold.json").read_bytes())
        (dest/"bootstrap-hold.json").unlink()
        if history is not None:(dest/"history-preservation.json").unlink()
        fsync_dir(dest)
        os.rename(dest,folder);fsync_dir(folder.parent);fsync_dir(archive)
        archive.rmdir();fsync_dir(TROOT)
        print("TSETMC_ROLLBACK: PASS; ORIGINAL HOLD RESTORED",flush=True)
def codal_precheck(db,rollback=False,expected=None):
    db_check(db)
    meta=dict(db.execute("SELECT key,value FROM meta"))
    must(meta.get("version")=="0.1.0-worker" and meta.get("decision")=="NO_TRADE" and meta.get("map_sha256")==sha(CCODE/"market-map.json"),"CODAL_MAP_OR_VERSION_CHANGED")
    must(not db.execute("SELECT 1 FROM runs WHERE status='RUNNING' LIMIT 1").fetchone() and not db.execute("SELECT 1 FROM requests WHERE status='IN_FLIGHT' LIMIT 1").fetchone() and not db.execute("SELECT 1 FROM queue WHERE status='RUNNING' LIMIT 1").fetchone(),"CODAL_IN_FLIGHT")
    r=db.execute("SELECT isin,status,reason,ended_at FROM runs WHERE id=?",(RUN_ID,)).fetchone()
    must(r is not None and r[:3]==(CI,"BLOCKED_SOURCE_REVIEW","NETWORK_URLError") and bool(r[3]),"CODAL_RUN_CHANGED")
    must(db.execute("SELECT MAX(id) FROM runs").fetchone()[0]==RUN_ID,"CODAL_NEW_RUN")
    must(db.execute("SELECT COUNT(*) FROM requests WHERE run_id=? AND status='STOPPED'",(RUN_ID,)).fetchone()[0]==1,"CODAL_STOPPED_REQUEST_CHANGED")
    row=db.execute("SELECT status,attempts,last_error FROM queue WHERE isin=?",(CI,)).fetchone()
    must(row is not None and row[0]==("PENDING" if rollback else "BLOCKED_SOURCE_REVIEW") and row[2]==(None if rollback else "NETWORK_URLError"),"CODAL_QUEUE_CHANGED")
    current=counts(db)
    if rollback:must(current==expected["counts"] and row[1]==expected["attempts"] and meta["map_sha256"]==expected["map_sha256"],"CODAL_ROLLBACK_REFUSED_NEW_ACTIVITY")
    else:
        must(current=={"queue":476,"runs":21,"requests":64,"versions":219,"sightings":466},"CODAL_COUNTS_CHANGED")
        must(db.execute("SELECT isin FROM queue WHERE status LIKE 'BLOCKED%'").fetchall()==[(CI,)],"CODAL_OTHER_BLOCKED")
    return {"counts":current,"attempts":row[1],"isin":CI,"run_id":RUN_ID,"map_sha256":meta["map_sha256"]}
def codal_child(workdir,rollback,expected):
    # The worker account, not root, mutates SQLite and owns any journal files.
    user=pwd.getpwnam("portfolio-codal")
    os.setgroups([]);os.setgid(user.pw_gid);os.setuid(user.pw_uid);os.umask(0o077)
    private_dir(CROOT,user.pw_uid);dbpath=CROOT/"persistent-collection.sqlite3"
    private_file(dbpath,user.pw_uid);private_file(CROOT/"worker.lock",user.pw_uid)
    fd=os.open(CROOT/"worker.lock",os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        db=sqlite3.connect(dbpath,timeout=10)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            before=codal_precheck(db,rollback,expected)
            if not rollback:
                dst=workdir/"codal-before.sqlite3"
                with contextlib.closing(sqlite3.connect(dst)) as out:
                    db.backup(out);db_check(out)
                os.chmod(dst,0o600)
                with open(dst,"rb") as f:os.fsync(f.fileno())
                write_json(workdir/"codal-manifest.json",before)
            db.execute("BEGIN IMMEDIATE")
            must(codal_precheck(db,rollback,expected)==before,"CODAL_PRECONDITION_CHANGED")
            if rollback:
                updated=db.execute("UPDATE queue SET status='BLOCKED_SOURCE_REVIEW',last_error='NETWORK_URLError' WHERE isin=? AND status='PENDING' AND attempts=? AND last_error IS NULL",(CI,before["attempts"])).rowcount
            else:
                updated=db.execute("UPDATE queue SET status='PENDING',last_error=NULL WHERE isin=? AND status='BLOCKED_SOURCE_REVIEW' AND attempts=? AND last_error='NETWORK_URLError'",(CI,before["attempts"])).rowcount
            must(updated==1 and counts(db)==before["counts"],"CODAL_TRANSACTION_INVARIANT")
            db_check(db);db.commit()
            print("CODAL_ROLLBACK: PASS" if rollback else "CODAL_RECOVERY: PASS; ALL HISTORICAL ROW COUNTS PRESERVED; NO_TRADE",flush=True)
        except BaseException:db.rollback();raise
        finally:db.close()
    finally:os.close(fd)
def codal(backup,rollback=False):
    pin_dir(CCODE,C_PINS)
    user=pwd.getpwnam("portfolio-codal")
    expected=json.loads((backup/"codal-manifest.json").read_bytes()) if rollback else None
    workdir=Path(tempfile.mkdtemp(prefix="codal-",dir=STAGING))
    os.chown(workdir,user.pw_uid,user.pw_gid);os.chmod(workdir,0o700)
    sys.stdout.flush()
    pid=os.fork()
    if pid==0:
        try:codal_child(workdir,rollback,expected)
        except BaseException as e:print("CODAL_STOP:",str(e),flush=True);os._exit(1)
        os._exit(0)
    _,status=os.waitpid(pid,0)
    if not rollback:
        # Even on a child error, preserve any completed backup.
        # Never follow service-account-controlled paths when copying into root storage.
        fd=os.open(workdir,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            st=os.fstat(fd)
            must(st.st_uid==user.pw_uid and not st.st_mode&0o077,"CODAL_STAGE_OWNER")
            for name in ("codal-before.sqlite3","codal-manifest.json"):
                try:rfd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
                except FileNotFoundError:continue
                with os.fdopen(rfd,"rb") as file:
                    st=os.fstat(file.fileno())
                    cap=128*1024*1024 if name.endswith(".sqlite3") else 16384
                    must(stat.S_ISREG(st.st_mode) and st.st_uid==user.pw_uid and st.st_nlink==1 and not st.st_mode&0o077 and 0<st.st_size<=cap,"CODAL_STAGE_FILE")
                    blob=file.read(cap+1);must(len(blob)==st.st_size,"CODAL_STAGE_CHANGED")
                    write_new(backup/name,blob)
        finally:os.close(fd)
        must(os.WIFEXITED(status) and os.WEXITSTATUS(status)==0,"CODAL_RECOVERY_FAILED")
        must((backup/"codal-before.sqlite3").is_file() and (backup/"codal-manifest.json").is_file(),"CODAL_BACKUP_MISSING")
    else:must(os.WIFEXITED(status) and os.WEXITSTATUS(status)==0,"CODAL_ROLLBACK_FAILED")
    # Keep persistent staging as a second copy, including on an interrupted copy.
    # No tree supplied by the lower-privileged account is recursively deleted as root.
def policy():
    d=read_private_json(POLICY)
    must(set(d)=={"schema","scope","created","expires","one_shot"} and d["schema"]==SCHEMA and d["scope"]==SCOPE and d["one_shot"] is True,"POLICY_CONTRACT")
    must(type(d["created"]) is int and type(d["expires"]) is int and 0<d["expires"]-d["created"]<=86400,"POLICY_EXPIRY")
    return d
def error_code(e):
    v=str(e).split(":",1)[0]
    return v if re.fullmatch(r"[A-Z_]{1,60}",v) else type(e).__name__
def locked():
    fd=os.open(STATE/"lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    st=os.fstat(fd)
    must(stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_nlink==1 and not st.st_mode&0o077,"LOCK_UNSAFE")
    fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    return fd
def execute(rollback=False):
    private_dir(STATE);private_dir(STATE/"backups");p=policy();d=state()
    if rollback:
        must(d["state"] in ("COMPLETED","PARTIAL"),"ROLLBACK_NOT_ALLOWED")
        backup=valid_backup(d["backup_id"])
        targets={n for n,result in d["results"].items() if result=="PASS"}
        must(targets and targets<={"TSETMC","CODAL"},"ROLLBACK_SCOPE")
        d["state"]="ROLLBACK_RUNNING";d["rollback_results"]={}
    else:
        must(d["state"]=="READY","AUTHORIZATION_ALREADY_CONSUMED")
        must(p["created"]<=time.time()<=p["expires"] and d["expires"]==p["expires"],"AUTHORIZATION_EXPIRED")
        backup_id=uuid.uuid4().hex;backup=STATE/"backups"/backup_id
        backup.mkdir(mode=0o700);fsync_dir(backup.parent)
        d.update(state="RUNNING",started=int(time.time()),backup_id=backup_id,results={},errors={})
        targets={"TSETMC","CODAL"}
    atomic_json(STATUS,d)
    if not rollback:
        try:pin_dir(TCODE,T_PINS);pin_dir(CCODE,C_PINS)
        except Exception as e:
            d.update(state="FAILED",finished=int(time.time()),errors={"TSETMC":error_code(e),"CODAL":error_code(e)},results={"TSETMC":"FAIL","CODAL":"FAIL"})
            atomic_json(STATUS,d);return 1
    key="rollback_results" if rollback else "results"
    for name,timers,services,action in [
      ("TSETMC",[T_TIMER],[T_SERVICE],t_rollback if rollback else t_apply),
      ("CODAL",[C_TIMER,I_TIMER],[C_SERVICE,I_SERVICE],lambda b:codal(b,rollback))]:
        if name not in targets:continue
        try:
            with paused(timers,services):action(backup)
            d[key][name]="PASS"
        except Exception as e:
            d[key][name]="FAIL";d.setdefault("errors",{})[name]=error_code(e)
        atomic_json(STATUS,d)
    passed=sum(x=="PASS" for x in d[key].values())
    if rollback:d["state"]="ROLLED_BACK" if passed==len(targets) else "ROLLBACK_PARTIAL" if passed else "ROLLBACK_FAILED"
    else:d["state"]="COMPLETED" if passed==len(targets) else "PARTIAL" if passed else "FAILED"
    d["finished"]=int(time.time());atomic_json(STATUS,d)
    return 0 if passed==len(targets) else 1
def main():
    must(os.geteuid()==0,"ROOT_REQUIRED");os.umask(0o077)
    must(len(sys.argv)==2 and sys.argv[1] in ("run","rollback","cleanup"),"OPERATION_SCOPE")
    private_dir(STATE)
    fd=locked()
    try:
        if sys.argv[1]=="cleanup":
            try:cleanup_timers()
            finally:
                d=state()
                if d.get("state") in ("RUNNING","ROLLBACK_RUNNING"):
                    d["state"]="INTERRUPTED" if d["state"]=="RUNNING" else "ROLLBACK_INTERRUPTED"
                    d["finished"]=int(time.time());atomic_json(STATUS,d)
            return 0
        return execute(sys.argv[1]=="rollback")
    finally:os.close(fd)
if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception as e:print("RECOVERY_STOP:",error_code(e),flush=True);raise SystemExit(1)
