"""Bounded local ATLAS administration sidecar; no arbitrary command interface."""
import socket,struct,pwd,os,json,threading,queue,platform,shutil,time,stat,re
from core import *
import workspace, update_protocol

SOCK="/run/atlas-admin-v4/control.sock"
LOCK=threading.RLock()
Q=queue.Queue(maxsize=32)
def bounded_cmd(args,d):
    r=command(args)
    return {k:v for k,v in r.items() if k!="output"}|text_page(r["output"],d.get("offset",0),d.get("limit",3000))
def inventory(d):
    sel=d.get("section","system")
    if sel=="system":
        mem=dict(x.split(":",1) for x in Path("/proc/meminfo").read_text().splitlines() if ":" in x)
        disk=shutil.disk_usage("/")
        return {"kernel":platform.release(),"machine":platform.machine(),"hostname":socket.gethostname(),"os":platform.freedesktop_os_release().get("PRETTY_NAME"),"cpu_count":os.cpu_count(),"load":os.getloadavg(),"disk":dict(zip(("total","used","free"),disk)),"memory":{k:mem[k].strip() for k in ("MemTotal","MemAvailable","SwapTotal","SwapFree")},"uptime":float(Path("/proc/uptime").read_text().split()[0])}
    if sel=="services": return page(sorted(OBSERVE),d.get("offset",0),d.get("limit",30))
    if sel=="packages": return bounded_cmd(["/usr/bin/dpkg-query","-W","-f=${Package}\t${Version}\n"],d)
    if sel=="updates": return bounded_cmd(["/usr/bin/apt","list","--upgradable"],d)
    if sel=="package_policy":
        name=d.get("package"); need(isinstance(name,str) and re.fullmatch(r"[a-z0-9][a-z0-9+.-]{0,80}",name),"PACKAGE_NAME")
        r=command(["/usr/bin/apt-cache","policy",name])
        vals={}
        for line in r["output"].splitlines():
            stripped=line.strip()
            for field in ("Installed","Candidate"):
                if stripped.startswith(field+":"):
                    vals[field.lower()]=stripped.partition(":")[2].strip()
        return {"status":r["status"],"package":name,"exit_code":r["exit_code"],**vals}
    if sel=="processes":
        # Deliberately omit command line, environment, arguments.
        return bounded_cmd(["/usr/bin/ps","-eo","pid,ppid,user,comm,%cpu,%mem,rss,stat","--sort=-%cpu"],d)
    if sel=="projects": return {"workspace":str(WORK),"legacy_source":"/var/lib/portfolio-capital-audit/tsetmc-collector-v1/code","legacy_scope":"8 allowlisted files; existing v3 API"}
    raise ValueError("SECTION_SCOPE")
def network(d):
    what=d.get("section","interfaces")
    args={
        "interfaces":["/usr/sbin/ip","-brief","address"],
        "routing":["/usr/sbin/ip","route","show"],
        "routing6":["/usr/sbin/ip","-6","route","show"],
        "listeners":["/usr/bin/ss","-lntu"],
        "connections":["/usr/bin/ss","-ntu"],
        "dns":["/usr/bin/resolvectl","status"],
    }
    need(what in args,"SECTION_SCOPE")
    # Output is only network metadata, never firewall configuration or packet payload.
    return bounded_cmd(args[what],d)
def services(d):
    op=d.get("op","status")
    svc=d.get("service"); kind=d.get("kind","service")
    if op=="status": return read_unit(svc,kind)
    need(op in ("start","stop","restart","reload","reset-failed"),"OPERATION_SCOPE")
    u=unit_name(svc,kind,True)
    # This is the same existing operational allowlist. No enable/disable or unit edits.
    deps=command(["/usr/bin/systemctl","show",u,"--no-pager","-p","Conflicts","-p","PropagatesStopTo","-p","ConsistsOf","-p","BoundBy"])
    need(deps["exit_code"]==0,"DEPENDENCY_UNKNOWN")
    protected={"portfolio-mcp.service","portfolio-tunnel.service","ssh.service","sshd.service","atlas-admin.service","atlas-admin-v4.service","atlas-admin-v4-updater.service","portfolio-control-center.service","portfolio-control-gateway.service","portfolio-control-broker.service","portfolio-auth-bridge.service"}
    for line in deps["output"].splitlines():
        need(not protected.intersection(line.partition("=")[2].split()),"PROTECTED_DEPENDENCY")
    r=command(["/usr/bin/systemctl","--no-ask-password","--no-block",op,u])
    return {"unit":u,"operation":op,"exit_code":r["exit_code"],"status":"QUEUED" if r["exit_code"]==0 else "ERROR"}
def logs(d):
    u=unit_name(d.get("service"),d.get("kind","service"))
    minutes=d.get("minutes",60); need(type(minutes) is int and 1<=minutes<=1440,"TIME_SCOPE")
    r=command(["/usr/bin/journalctl","--no-pager","-u",u,"--since",f"{minutes} minutes ago","-n","500","-o","cat"],limit=150000)
    return {"unit":u,"minutes":minutes,"status":r["status"],"counts":{k:len(re.findall(p,r["output"],re.I)) for k,p in {"error":"error|failed|exception|traceback","timeout":"timeout|timed out","network":"connection reset|network unreachable|URLError","warning":"warning|warn","database":"database is locked|sqlite.*error"}.items()},"raw_messages_exposed":False,"truncated":r["truncated"]}
def git(d):
    p=workspace_path(d.get("path")); safe_dir(p)
    op=d.get("op","status")
    prefix=["/usr/bin/git","-c","core.hooksPath=/dev/null","-c","core.fsmonitor=false","-c","commit.gpgsign=false","-c","user.name=ATLAS Workspace","-c","user.email=atlas@localhost","-C",str(p)]
    g=p/".git"
    if op=="init":
        need(not g.exists() and not g.is_symlink(),"REPO_EXISTS")
        return bounded_cmd(prefix+["init","--template=","--initial-branch=main"],d)
    safe_dir(g)
    args={"status":["status","--short"],"log":["log","-20","--format=%h %ad","--date=iso-strict"],"branches":["branch","--list"],"diffstat":["diff","--no-ext-diff","--stat"],"tags":["tag","--list"]}
    if op=="commit":
        message=d.get("message","")
        need(isinstance(message,str) and 1<=len(message)<=120 and not SECRET_TEXT.search(message),"MESSAGE_SCOPE")
        # Index only individually verified, explicit workspace files.
        paths=d.get("paths")
        need(type(paths) is list and 1<=len(paths)<=50,"PATHS_SCOPE")
        for rel in paths:
            part_path(rel)
            resolved=workspace_path(str((p/rel).relative_to(WORK)))
            text_data(safe_regular(resolved)[0])
        r=command(prefix+["add","--"]+paths)
        need(r["exit_code"]==0,"GIT_ADD_FAILED")
        return bounded_cmd(prefix+["commit","--only","-m",message,"--"]+paths,d)
    if op in ("branch_create","tag_create"):
        name=d.get("name")
        need(isinstance(name,str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,40}",name) and ".." not in name,"REF_SCOPE")
        return bounded_cmd(prefix+["branch" if op=="branch_create" else "tag",name],d)
    need(op in args,"GIT_SCOPE")
    return bounded_cmd(prefix+args[op],d)
RECOVERY_STATE=Path("/var/lib/atlas-collector-recovery/status.json")
RECOVERY_SCOPE="20261219-tsetmc-502-codal-21"
RECOVERY_SCHEMA="atlas.collector-recovery.1"
RECOVERY_UNITS={"run":"atlas-collector-recovery.service","rollback":"atlas-collector-recovery-rollback.service"}
def collector_recovery(d):
    # Fixed protocol: never accept a command, script, path, ISIN, SQL, or unit from a request.
    need(set(d)=={"op","operation"} and d["op"]=="collector_recovery","RECOVERY_FIELDS")
    operation=d["operation"];need(operation in ("status","run","rollback"),"RECOVERY_OPERATION")
    safe_dir(RECOVERY_STATE.parent)
    raw,_=safe_regular(RECOVERY_STATE,16384);r=json.loads(raw)
    need(type(r) is dict and r.get("schema")==RECOVERY_SCHEMA and r.get("scope")==RECOVERY_SCOPE,"RECOVERY_STATE")
    state=r.get("state")
    need(state in ("READY","RUNNING","COMPLETED","PARTIAL","FAILED","INTERRUPTED","ROLLBACK_RUNNING","ROLLED_BACK","ROLLBACK_PARTIAL","ROLLBACK_FAILED","ROLLBACK_INTERRUPTED"),"RECOVERY_STATE")
    need(type(r.get("expires")) is int,"RECOVERY_STATE")
    result={"scope":RECOVERY_SCOPE,"state":state,"expires":r["expires"],"one_shot":True,"shell":False}
    for key in ("started","finished"):
        if type(r.get(key)) is int:result[key]=r[key]
    if isinstance(r.get("backup_id"),str) and ID.fullmatch(r["backup_id"]):
        result["backup_id"]=r["backup_id"]
    for key in ("results","rollback_results","errors"):
        if type(r.get(key)) is dict:
            result[key]={n:v for n,v in r[key].items() if n in ("TSETMC","CODAL") and isinstance(v,str) and re.fullmatch(r"[A-Za-z_]{1,60}",v)}
    if operation=="status":
        if state=="READY" and time.time()>r["expires"]:result["state"]="EXPIRED"
        return result
    if operation=="run":need(state=="READY" and time.time()<=r["expires"],"RECOVERY_NOT_AUTHORIZED")
    else:need(state in ("COMPLETED","PARTIAL"),"RECOVERY_ROLLBACK_NOT_ALLOWED")
    child=command(["/usr/bin/systemctl","--no-ask-password","--no-block","start",RECOVERY_UNITS[operation]])
    return {"status":"QUEUED" if child["exit_code"]==0 else "ERROR","operation":operation,"scope":RECOVERY_SCOPE,"exit_code":child["exit_code"]}
def run_action(action,d):
    if action=="inventory": return inventory(d)
    if action=="network": return network(d)
    if action=="service": return services(d)
    if action=="log": return logs(d)
    if action=="workspace": return workspace.handle(d)
    if action=="git": return git(d)
    if action=="update": return update_protocol.handle(d)
    if action=="capabilities":
        return {"version":update_protocol.VERSION.read_text().strip(),"legacy_preserved":True,"workspace":str(WORK),"service_scope":sorted(SERVICES),"shell":False,"credential_access":False,"package_mutation":False,"network_mutation":False,"independent_owner_signature":True,"update_targets":sorted(update_protocol.TARGETS),"jobs":["inventory","network","log"],"collector_recovery":{"via":"admin_v4_job","op":"collector_recovery","operations":["status","run","rollback"],"scope":RECOVERY_SCOPE,"one_shot":True,"independent_owner_installation":True},"raw_logs":False,"git_local_write":True,"git_remote":False}
    if action=="audit":
        need(AUDIT.exists(),"NO_AUDIT")
        # Read last bounded chunk, only metadata written by this service.
        with AUDIT.open("rb") as f:
            f.seek(max(0,AUDIT.stat().st_size-64000)); raw=f.read()
        rows=[]
        for line in raw.splitlines():
            try: rows.append(json.loads(line))
            except ValueError: pass
        rows.reverse()
        return page(rows,d.get("offset",0),d.get("limit",20))
    if action=="job":
        op=d["op"]
        if op=="collector_recovery":return collector_recovery(d)
        if op=="submit":
            need(d.get("action") in ("inventory","network","log"),"JOB_SCOPE")
            need(type(d.get("params")) is dict,"PARAMS")
            need(len(list(JOBS.iterdir()))<500 and not Q.full(),"JOB_LIMIT")
            rid=new_id(); r={"id":rid,"state":"QUEUED","action":d["action"],"params":d["params"],"created":time.time()}
            save(JOBS/(rid+".json"),r); Q.put_nowait(rid); return {"id":rid,"state":"QUEUED"}
        rid=valid_id(d.get("id")); p=JOBS/(rid+".json"); r=load(p)
        if op=="cancel":
            need(r["state"]=="QUEUED","NOT_CANCELABLE")
            r["state"]="CANCELED"; save(p,r)
        else: need(op=="status","JOB_OPERATION")
        return {k:v for k,v in r.items() if k!="params"}
    raise ValueError("ACTION_SCOPE")
def worker():
    while True:
        rid=Q.get(); p=JOBS/(rid+".json")
        try:
            with LOCK:
                r=load(p)
                if r["state"]!="QUEUED": continue
                r["state"]="RUNNING"; save(p,r)
            try:
                result=run_action(r["action"],r["params"])
                r["state"]="FAILED" if result.get("status") in ("ERROR","TIMEOUT") else "COMPLETED"; r["result"]=result
            except Exception as e: r["state"]="FAILED"; r["error_type"]=type(e).__name__
            with LOCK: save(p,r); audit("JOB",id=rid,status=r["state"])
        finally: Q.task_done()
def start():
    account=pwd.getpwnam("portfolio-mcp")
    workspace.recover()
    for p in JOBS.glob("*.json"):
        try:
            r=load(p)
            if r["state"] in ("RUNNING","QUEUED"):
                r["state"]="INTERRUPTED"; save(p,r)
        except Exception: audit("JOB_RECOVERY_ERROR")
    threading.Thread(target=worker,daemon=True).start()
    try: os.unlink(SOCK)
    except FileNotFoundError: pass
    with socket.socket(socket.AF_UNIX) as s:
        s.bind(SOCK); os.chown(SOCK,0,account.pw_gid); os.chmod(SOCK,0o660); s.listen(16)
        while True:
            c,_=s.accept()
            with c:
                rid=new_id(); action="INVALID"
                try:
                    c.settimeout(8)
                    peer=struct.unpack("3i",c.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]
                    need(peer==account.pw_uid,"PEER_DENIED")
                    raw=c.makefile("rb").readline(384001); need(0<len(raw)<=384000,"REQUEST_SIZE")
                    req=json.loads(raw); need(type(req) is dict and type(req.get("params")) is dict,"REQUEST_FORMAT")
                    action=req.get("action"); need(action in ("capabilities","inventory","network","service","workspace","git","log","update","audit","job"),"ACTION_SCOPE")
                    with LOCK: result=run_action(action,req["params"])
                    result={"status":"OK",**result,"request_id":rid}
                    meta={"id":rid,"status":str(result.get("status","OK"))[:40]}
                    if action=="service" and req["params"].get("service") in OBSERVE:
                        meta["target"]=req["params"]["service"]
                    if action=="job" and req["params"].get("op")=="collector_recovery":
                        meta["target"]="collector_recovery"
                        if req["params"].get("operation") in ("status","run","rollback"):meta["operation"]=req["params"]["operation"]
                    if type(result.get("exit_code")) is int: meta["exit_code"]=result["exit_code"]
                    if isinstance(result.get("id"),str) and ID.fullmatch(result["id"]): meta["object_id"]=result["id"]
                    audit(action,**meta)
                except Exception as e:
                    # No uncaught supplied path or parameter or exception text in audit.
                    result={"status":"ERROR","error_type":type(e).__name__,"request_id":rid}
                    if type(e) is ValueError and re.fullmatch(r"[A-Z_]{1,60}",str(e)): result["reason"]=str(e)
                    audit("REJECTED",id=rid,error_type=type(e).__name__)
                try:
                    b=canonical(result)
                    if len(b)>110000: b=canonical({"status":"ERROR","reason":"REPLY_TOO_LARGE","request_id":rid})
                    c.sendall(b+b"\n")
                except OSError: pass
if __name__=="__main__": start()
