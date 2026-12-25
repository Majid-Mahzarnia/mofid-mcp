"""ATLAS v4 shared primitives. No request-derived shell or paths outside state."""
import os, json, stat, hashlib, re, time, tempfile, subprocess, uuid
from pathlib import Path

STATE = Path("/var/lib/atlas-admin-v4")
WORK = STATE / "workspace"
JOBS = STATE / "jobs"
UPDATES = STATE / "updates"
BACKUPS = STATE / "backups"
AUDIT = STATE / "audit.jsonl"
MAX_TEXT = 256 * 1024
MAX_REPLY = 3000
SERVICES = frozenset({"portfolio-backtest","portfolio-research","portfolio-universe","portfolio-fundamental","portfolio-quality","portfolio-status","portfolio-capital-engine","portfolio-capital-publish","portfolio-codal-collector","portfolio-codal-progress","portfolio-codal-identity-refresh","portfolio-tsetmc-bootstrap","portfolio-tsetmc-progress"})
OBSERVE = SERVICES | {"portfolio-mcp","portfolio-tunnel","atlas-admin","atlas-admin-v4","atlas-admin-v4-updater","portfolio-control-center","portfolio-control-broker","portfolio-control-gateway","portfolio-auth-bridge","portfolio-wal-keeper","mofid-browser","ssh"}
ENV = {"PATH":"/usr/bin:/bin","LANG":"C.UTF-8","LC_ALL":"C.UTF-8","SYSTEMD_PAGER":"cat","SYSTEMD_COLORS":"0","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0","HOME":"/nonexistent","GIT_OPTIONAL_LOCKS":"0"}
ID = re.compile(r"[a-f0-9]{32}\Z")
PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,80}\Z")
SECRET_NAME = re.compile(r"secret|credential|password|passwd|token|keyring|cookie|\.pem$|\.key$|\.env$|\.pfx$|\.p12$|\.kdbx$",re.I)
SECRET_TEXT = re.compile(r"-----BEGIN [^-]*PRIVATE KEY-----|(?:password|passwd|access[_-]?token|api[_-]?key|authorization|client[_-]?secret)\s*[:=]\s*['\"]?[^\s'\"](?!\s)",re.I)

def need(ok, msg):
    if not ok: raise ValueError(msg)
def digest(b): return hashlib.sha256(b).hexdigest()
def canonical(obj): return json.dumps(obj, sort_keys=True, separators=(",",":"), ensure_ascii=True).encode()
def new_id(): return uuid.uuid4().hex
def valid_id(x):
    need(isinstance(x,str) and ID.fullmatch(x), "INVALID_ID")
    return x
def page(items, offset=0, limit=30):
    need(type(offset) is int and 0 <= offset <= len(items),"INVALID_OFFSET")
    need(type(limit) is int and 1 <= limit <= 100,"INVALID_LIMIT")
    end=min(len(items),offset+limit)
    return {"items":items[offset:end],"offset":offset,"next_offset":end,"total":len(items),"eof":end==len(items)}
def part_path(value, allow_empty=False):
    need(isinstance(value,str) and len(value)<=512,"INVALID_PATH")
    if value=="" and allow_empty: return []
    parts=value.split("/")
    need(1<=len(parts)<=12 and all(PART.fullmatch(p) and p not in (".","..") and not SECRET_NAME.search(p) for p in parts),"PATH_DENIED")
    return parts
def safe_dir(path):
    st=path.lstat()
    need(stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o022,"UNTRUSTED_DIR")
def workspace_path(rel, allow_empty=False):
    parts=part_path(rel,allow_empty)
    safe_dir(WORK)
    p=WORK
    for part in parts[:-1]:
        p=p/part
        safe_dir(p)
    return WORK.joinpath(*parts)
def safe_regular(p,max_size=MAX_TEXT):
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and st.st_nlink==1 and not st.st_mode&0o022,"UNTRUSTED_FILE")
        need(st.st_size<=max_size,"FILE_TOO_LARGE")
        b=f.read(max_size+1)
        need(len(b)<=max_size,"FILE_TOO_LARGE")
        return b,stat.S_IMODE(st.st_mode)
def text_data(b):
    s=b.decode("utf-8")
    need(not SECRET_TEXT.search(s),"POTENTIAL_SECRET")
    return s
def fsync_dir(p):
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)
def atomic(p,b,mode=0o600):
    fd,tmp=tempfile.mkstemp(prefix=".atlas-",dir=p.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            os.fchmod(f.fileno(),mode)
            f.write(b); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,p); fsync_dir(p.parent)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
def save(p,d): atomic(p,canonical(d))
def load(p): return json.loads(safe_regular(p,2*1024*1024)[0])
def audit(action, **fields):
    # Only callers' structured, non-secret metadata. No request bodies or raw output.
    rec={"time":time.time(),"action":action,**fields}
    if AUDIT.exists() and AUDIT.stat().st_size>8*1024*1024:
        os.replace(AUDIT,STATE/"audit.previous.jsonl"); fsync_dir(STATE)
    with open(AUDIT,"ab") as f:
        f.write(canonical(rec)+b"\n"); f.flush(); os.fsync(f.fileno())
def command(argv,timeout=15,cwd=None,limit=80000):
    try:
        p=subprocess.run(argv,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=ENV,cwd=cwd,timeout=timeout,check=False)
        return {"exit_code":p.returncode,"status":"OK" if p.returncode==0 else "ERROR","output":p.stdout[:limit].decode("utf-8","replace"),"truncated":len(p.stdout)>limit}
    except subprocess.TimeoutExpired: return {"exit_code":None,"status":"TIMEOUT","output":""}
def text_page(s, offset=0, limit=MAX_REPLY):
    need(type(offset) is int and 0<=offset<=len(s),"INVALID_OFFSET")
    need(type(limit) is int and 1<=limit<=MAX_REPLY,"INVALID_LIMIT")
    end=min(len(s),offset+limit)
    return {"content":s[offset:end],"offset":offset,"next_offset":end,"total_chars":len(s),"eof":end==len(s)}
def unit_name(service,kind="service",write=False):
    need(service in (SERVICES if write else OBSERVE),"SERVICE_SCOPE")
    need(kind in ("service","timer"),"UNIT_SCOPE")
    return service+"."+kind
def read_unit(service,kind="service"):
    u=unit_name(service,kind)
    props=["LoadState","ActiveState","SubState","Result","MainPID","NRestarts","UnitFileState","FragmentPath","User","Group","Requires","Wants","After","Before","Conflicts","TriggeredBy","Triggers"]
    r=command(["/usr/bin/systemctl","show",u,"--no-pager"]+sum([["-p",p] for p in props],[]))
    return {"unit":u,**r}
