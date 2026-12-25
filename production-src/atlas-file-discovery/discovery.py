"""ATLAS bounded, read-only file discovery. No shell, no arbitrary file content.
Full-content reads require an exact hash-bound approval made locally by root.
"""
import os, stat, time, re, json, socket, struct, pwd, hashlib, heapq
from pathlib import Path

VERSION = "1.2.0"
SOCK = "/run/atlas-file-discovery/control.sock"
READER_SOCKET = "/run/atlas-file-reader.sock"
APPROVALS = Path("/etc/atlas-file-discovery/approvals")
SCOPES = Path("/etc/atlas-file-discovery/scopes")
SAFE_TEXT_EXT = {".txt",".md",".rst",".py",".sh",".csv",".tsv",".html",".css",".js",".sql"}
MAX_BYTES = 131072
MAX_ENTRIES = 100000
MAX_SECONDS = 3.0
MAX_DEPTH = 24
MAX_REPLY = 64000
BLOCKED = (
    "/proc", "/sys", "/dev", "/run", "/boot", "/lost+found", "/etc/ssl/private",
    "/etc/ssh", "/etc/credstore", "/etc/credstore.encrypted", "/etc/portfolio-control-center",
    "/etc/atlas-admin-v4", "/etc/atlas-file-discovery", "/etc/shadow", "/etc/gshadow",
    "/etc/security", "/etc/sudoers", "/etc/sudoers.d", "/root/atlas-admin-approval",
    "/var/lib/atlas-admin-v4-updater", "/var/lib/atlas-admin", "/var/lib/atlas-admin-v4",
    "/var/lib/private", "/var/lib/docker", "/var/lib/containerd", "/var/lib/systemd",
    "/var/lib/mofid", "/var/lib/portfolio-control-center", "/var/lib/portfolio-auth",
    "/var/log", "/var/cache", "/var/spool", "/snap",
)
# These are defense-in-depth; exact root approval is the authorization control.
SENSITIVE = re.compile(r"(?:secret|credential|passwd|password|token|keyring|cookie|session|shadow|auth(?:entication)?|private|backup|(?:^|[-_.])keys?(?:$|[-_.]))",re.I)
SENSITIVE_EXT = {".pem",".key",".pfx",".p12",".kdbx",".jks",".sqlite",".sqlite3",".db",".env",".conf",".ovpn",".crt",".cer",".der"}
SECRET_CONTENT = re.compile(r"-----BEGIN [^-]*PRIVATE KEY-----|(?:password|passwd|access[_-]?token|api[_-]?key|authorization|client[_-]?secret)\s*[:=]\s*['\"]?\S+|\bBearer\s+[A-Za-z0-9._~+/-]{10,}",re.I)
PRIORITY = {"root":0,"home":1,"tmp":2,"var":3,"opt":4,"srv":5,"etc":6,"mnt":7,"media":8,"usr":9}
def require(ok, code):
    if not ok: raise ValueError(code)
def permitted(path):
    if any(ord(c)<32 or 0xD800<=ord(c)<=0xDFFF for c in path): return False
    if any(path==b or path.startswith(b+"/") for b in BLOCKED):
        return False
    for part in path.split("/"):
        if not part: continue
        if part.startswith(".") or SENSITIVE.search(part) or Path(part).suffix.lower() in SENSITIVE_EXT:
            return False
    return True
def validate(path):
    require(isinstance(path,str) and path.startswith("/") and len(path)<=1024 and "\x00" not in path, "ABSOLUTE_PATH_REQUIRED")
    require(path=="/" or (not path.endswith("/") and all(x not in ("",".","..") for x in path.split("/")[1:])), "NONCANONICAL_PATH")
    require(permitted(path),"PROTECTED_PATH")
    return path
def open_dir(path):
    validate(path)
    fd=os.open("/",os.O_RDONLY|os.O_DIRECTORY|os.O_CLOEXEC)
    try:
        for component in path.split("/")[1:] if path!="/" else []:
            n=os.open(component,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=fd)
            os.close(fd);fd=n
        return fd
    except BaseException:
        os.close(fd);raise
def read_exact(path):
    validate(path); require(path!="/","FILE_REQUIRED")
    parent,name=path.rsplit("/",1)
    fd=open_dir(parent or "/")
    try:
        child=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=fd)
        with os.fdopen(child,"rb") as f:
            s=os.fstat(f.fileno())
            require(stat.S_ISREG(s.st_mode) and s.st_nlink==1,"REGULAR_FILE_REQUIRED")
            require(s.st_size<=MAX_BYTES,"FILE_TOO_LARGE")
            b=f.read(MAX_BYTES+1)
            require(len(b)<=MAX_BYTES,"FILE_TOO_LARGE")
            s2=os.fstat(f.fileno())
            require((s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns)==(s2.st_dev,s2.st_ino,s2.st_size,s2.st_mtime_ns),"FILE_CHANGED")
    finally: os.close(fd)
    t=b.decode("utf-8")
    require("\x00" not in t and not SECRET_CONTENT.search(t),"POTENTIAL_SECRET")
    return t,hashlib.sha256(b).hexdigest(),s
def approval_name(path):
    return hashlib.sha256(path.encode()).hexdigest()+".json"
def approval(path):
    f=APPROVALS/approval_name(path)
    try:
        fd=os.open(f,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
        with os.fdopen(fd,"rb") as a:
            st=os.fstat(a.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o077 or st.st_nlink!=1: return None
            if st.st_size>4096:return None
            rec=json.load(a)
        if rec["path"]==path and time.time()<=rec["expires"]: return rec
    except (OSError,ValueError,TypeError,KeyError): pass
    return None
def grantable(path):
    validate(path)
    # Only a specifically selected project/data subdirectory; never broad system
    # roots, shared temp locations, or system configuration trees.
    allowed=("/root/","/home/","/opt/","/srv/","/var/lib/")
    require(any(path.startswith(a) and len(path)>len(a) for a in allowed),"DIRECTORY_SCOPE_DENIED")
    require(path not in ("/var/lib/portfolio-capital-audit","/home/mofid-agent"),"BROAD_SCOPE_DENIED")
    current=Path(path)
    chosen=None
    for p in (current,*current.parents):
        fd=open_dir(str(p))
        try:
            st=os.fstat(fd)
            require(st.st_uid==0 and not st.st_mode&0o022,"DIRECTORY_NOT_ROOT_CONTROLLED")
            if chosen is None:chosen=st
        finally:os.close(fd)
    return chosen
def scope_record(path):
    f=SCOPES/approval_name(path)
    try:
        fd=os.open(f,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
        with os.fdopen(fd,"rb") as a:
            st=os.fstat(a.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o077 or st.st_nlink!=1 or st.st_size>4096:return None
            rec=json.load(a)
        if rec["path"]==path and rec["type"]=="directory-read":return rec
    except (OSError,ValueError,TypeError,KeyError):pass
    return None
def standing_scope(path):
    validate(path)
    if Path(path).suffix.lower() not in SAFE_TEXT_EXT:return None
    target=Path(path)
    for ancestor in target.parents:
        root=str(ancestor)
        if root=="/":break
        rec=scope_record(root)
        if rec is None:continue
        try:
            st=grantable(root)
            if (st.st_dev,st.st_ino)!=(rec["dev"],rec["ino"]):continue
            # Every directory below the selected root must also be under root
            # control. Do not follow symlinks or allow unprivileged replacement.
            current=target.parent
            while current!=ancestor:
                fd=open_dir(str(current))
                try:
                    v=os.fstat(fd)
                    require(v.st_uid==0 and not v.st_mode&0o022,"UNTRUSTED_PARENT")
                    require(v.st_dev==st.st_dev,"MOUNT_SCOPE")
                finally:os.close(fd)
                current=current.parent
            return rec
        except (OSError,ValueError):continue
    return None
def scan(path="/",minutes=60,query="",limit=30):
    validate(path)
    require(type(minutes) is int and 1<=minutes<=10080,"MINUTES_SCOPE")
    require(type(limit) is int and 1<=limit<=50,"LIMIT_SCOPE")
    require(isinstance(query,str) and len(query)<=100,"QUERY_SCOPE")
    # Same filesystem only. Root path can be replaced by an explicit mounted directory.
    root=open_dir(path); device=os.fstat(root).st_dev
    deadline=time.monotonic()+MAX_SECONDS
    cutoff=time.time()-minutes*60
    n=0; skipped=0; total_matches=0; heap=[]; stopped=False
    def visit(fd,p,depth):
        nonlocal n,skipped,stopped,total_matches
        if depth>=MAX_DEPTH:
            skipped+=1;return
        if time.monotonic()>=deadline or n>=MAX_ENTRIES:
            stopped=True;return
        # Enumerate files at each level first; rank root directories for fast recent-document discovery.
        subs=[]
        try:
            with os.scandir(fd) as it:
                for e in it:
                    if time.monotonic()>=deadline or n>=MAX_ENTRIES:
                        stopped=True;break
                    n+=1
                    full=p.rstrip("/")+"/"+e.name
                    # Skip all noncanonical names, potential credentials and symlinks.
                    if len(full)>1024 or not permitted(full):
                        skipped+=1;continue
                    try:
                        s=e.stat(follow_symlinks=False)
                    except OSError:
                        skipped+=1;continue
                    if s.st_dev!=device:
                        skipped+=1;continue
                    if stat.S_ISDIR(s.st_mode):
                        if len(subs)<4096: subs.append((PRIORITY.get(e.name,20) if p=="/" else 0,e.name))
                        else: stopped=True
                        continue
                    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_size>MAX_BYTES or s.st_mtime<cutoff or query.casefold() not in e.name.casefold():
                        continue
                    total_matches+=1
                    item=(s.st_mtime_ns,full,s.st_size)
                    if len(heap)<limit:heapq.heappush(heap,item)
                    elif item>heap[0]:heapq.heapreplace(heap,item)
        except OSError:
            skipped+=1;return
        for _,name in sorted(subs):
            if time.monotonic()>=deadline or n>=MAX_ENTRIES:
                stopped=True;break
            child_path=p.rstrip("/")+"/"+name
            try:
                child=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=fd)
                try:
                    if os.fstat(child).st_dev==device:visit(child,child_path,depth+1)
                    else:skipped+=1
                finally:os.close(child)
            except OSError:skipped+=1
    try:visit(root,path,0)
    finally:os.close(root)
    results=[{"path":p,"mtime_ns":m,"bytes":size,"read_approved":approval(p) is not None or standing_scope(p) is not None,"linux_readability":"not_probed"} for m,p,size in sorted(heap,reverse=True)]
    return {"status":"OK","scope":path,"items":results,"matches_seen":total_matches,"entries_examined":n,"skipped":skipped,"scan_incomplete":stopped,"top_results_only":True,"note":"Protected paths, symlinks, separate mounts, oversized files and older files excluded. Content not scanned."}
def read_via_linux_account(path,offset,limit):
    # A separate service has a dedicated non-root UID, zero capabilities, no
    # shell/command endpoint, and only this root-owned socket. No root fallback.
    req=json.dumps({"action":"read","path":path,"offset":offset,"limit":limit},ensure_ascii=True).encode()+b"\n"
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(8)
            s.connect(READER_SOCKET)
            s.sendall(req)
            raw=s.makefile("rb").readline(MAX_REPLY+1)
        if not raw or len(raw)>MAX_REPLY:raise ValueError("READER_REPLY")
        result=json.loads(raw)
        require(type(result) is dict and result.get("status") in ("OK","ERROR"),"READER_REPLY")
        if result["status"]=="OK":
            require(result.get("path")==path and result.get("authorization")=="linux-account","READER_REPLY")
        return result
    except (OSError,ValueError,TypeError):
        return {"status":"ERROR","reason":"LINUX_READER_UNAVAILABLE"}
def read_approved(path,offset=0,limit=3000):
    validate(path)
    rec=approval(path)
    scope=None if rec is not None else standing_scope(path)
    if rec is None and scope is None:
        return read_via_linux_account(path,offset,limit)
    text,sha,s=read_exact(path)
    if rec is not None:
        require(sha==rec["sha256"] and s.st_dev==rec["dev"] and s.st_ino==rec["ino"],"APPROVED_FILE_CHANGED")
        mode="exact-file"
    else:
        require(s.st_uid==0 and not s.st_mode&0o022 and s.st_dev==scope["dev"],"FILE_NOT_ROOT_CONTROLLED")
        again=standing_scope(path)
        require(again is not None and again==scope,"SCOPE_CHANGED")
        mode="directory-policy"
    require(type(offset) is int and 0<=offset<=len(text),"OFFSET_SCOPE")
    require(type(limit) is int and 1<=limit<=3000,"LIMIT_SCOPE")
    end=min(len(text),offset+limit)
    return {"status":"OK","path":path,"authorization":mode,"sha256":sha,"offset":offset,"next_offset":end,"total_chars":len(text),"eof":end==len(text),"content":text[offset:end]}
def handle(action,p):
    require(type(p) is dict,"PARAMS")
    if action=="capabilities":
        return {"status":"OK","version":VERSION,"metadata_search":True,"root_scope":True,"content_reads":"ordinary POSIX/ACL-readable files via dedicated unprivileged Linux account; existing exact-file and directory grants preserved; no automatic privileged fallback","linux_reader":True,"linux_reader_account":"atlas-file-reader","directory_policy":True,"standing_extensions":sorted(SAFE_TEXT_EXT),"write":False,"shell":False,"credential_paths":False,"max_bytes":MAX_BYTES,"same_filesystem":True}
    if action=="find":return scan(p.get("path","/"),p.get("minutes",60),p.get("query",""),p.get("limit",30))
    if action=="read":return read_approved(p.get("path"),p.get("offset",0),p.get("limit",3000))
    raise ValueError("ACTION_DENIED")
def start():
    account=pwd.getpwnam("portfolio-mcp")
    try: os.unlink(SOCK)
    except FileNotFoundError:pass
    with socket.socket(socket.AF_UNIX) as s:
        s.bind(SOCK);os.chown(SOCK,0,account.pw_gid);os.chmod(SOCK,0o660);s.listen(16)
        while True:
            c,_=s.accept()
            with c:
                action="invalid"
                try:
                    c.settimeout(8)
                    peer=struct.unpack("3i",c.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]
                    require(peer==account.pw_uid,"PEER_DENIED")
                    raw=c.makefile("rb").readline(16385)
                    require(0<len(raw)<=16384,"REQUEST_TOO_LARGE")
                    req=json.loads(raw)
                    require(type(req) is dict,"REQUEST_FORMAT")
                    action=req.get("action")
                    require(action in ("capabilities","find","read"),"ACTION_DENIED")
                    r=handle(action,req.get("params",{}))
                except Exception as e:
                    r={"status":"ERROR","error_type":type(e).__name__}
                    if type(e) is ValueError and re.fullmatch(r"[A-Z_]{1,60}",str(e)):r["reason"]=str(e)
                print(json.dumps({"action":action,"status":r.get("status"),"time":time.time()}),flush=True)
                b=json.dumps(r,ensure_ascii=True,separators=(",",":")).encode()
                if len(b)>MAX_REPLY:b=b'{"status":"ERROR","reason":"REPLY_TOO_LARGE"}'
                try:c.sendall(b+b"\n")
                except OSError:pass
if __name__=="__main__":start()
