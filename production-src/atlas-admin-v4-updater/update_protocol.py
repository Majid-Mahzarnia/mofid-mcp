"""Owner-signed update staging. Only the independent updater activates code."""
import base64, json, os, re, time
from core import *
PUBLIC = Path("/etc/atlas-admin-v4/owner-public.pem")
VERSION = Path("/opt/atlas-admin-v4/version")
TARGETS = {
    "broker.py": Path("/opt/atlas-admin-v4/broker.py"),
    "workspace.py": Path("/opt/atlas-admin-v4/workspace.py"),
    "core.py": Path("/opt/atlas-admin-v4/core.py"),
    "update_protocol.py": Path("/opt/atlas-admin-v4/update_protocol.py"),
    "admin_v4.py": Path("/opt/portfolio-mcp/admin_v4.py"),
}
VERSION_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.]+)?\Z")
SHA = re.compile(r"[a-f0-9]{64}\Z")
def valid_manifest(m):
    need(type(m) is dict and set(m)=={"id","from_version","to_version","created","expires","files"},"MANIFEST_FIELDS")
    valid_id(m["id"])
    need(isinstance(m["from_version"],str) and VERSION_RE.fullmatch(m["from_version"]),"VERSION")
    need(isinstance(m["to_version"],str) and VERSION_RE.fullmatch(m["to_version"]) and m["to_version"]!=m["from_version"],"VERSION")
    need(type(m["created"]) is int and type(m["expires"]) is int and 0<m["expires"]-m["created"]<=86400 and m["created"]<=time.time()+60 and time.time()<=m["expires"],"EXPIRED")
    need(type(m["files"]) is dict and 1<=len(m["files"])<=len(TARGETS),"FILES")
    for name,row in m["files"].items():
        need(name in TARGETS and type(row) is dict and set(row)=={"before","after","bytes"},"TARGET_DENIED")
        need(isinstance(row["before"],str) and SHA.fullmatch(row["before"]) and isinstance(row["after"],str) and SHA.fullmatch(row["after"]),"HASH")
        need(type(row["bytes"]) is int and 0<row["bytes"]<=MAX_TEXT,"SIZE")
    return m
def record(f): return load(f/"record.json")
def update_status(f):
    r=record(f); return r
def handle(d):
    op=d["op"]
    if op=="baseline":
        return {"version":VERSION.read_text().strip(),"files":{n:digest(safe_regular(p)[0]) for n,p in TARGETS.items()},"owner_key_fingerprint":digest(PUBLIC.read_bytes())}
    if op=="begin":
        need(len(list(UPDATES.iterdir()))<100,"UPDATE_LIMIT")
        m=valid_manifest(d["manifest"])
        need(m["from_version"]==VERSION.read_text().strip(),"VERSION_CONFLICT")
        f=UPDATES/m["id"]; f.mkdir(mode=0o700)
        atomic(f/"manifest.json",canonical(m))
        save(f/"record.json",{"id":m["id"],"state":"STAGING","manifest":m,"received":{n:0 for n in m["files"]}})
        return record(f)
    f=UPDATES/valid_id(d.get("id")); safe_dir(f); r=record(f)
    if op=="status": return r
    if op=="chunk":
        need(r["state"]=="STAGING","STATE")
        n=d["name"]; need(n in r["received"],"FILE_SCOPE")
        offset=d["offset"]; need(type(offset) is int and offset==r["received"][n],"OFFSET")
        data=base64.b64decode(d["data"],validate=True)
        need(0<len(data)<=18000 and offset+len(data)<=r["manifest"]["files"][n]["bytes"],"CHUNK_SIZE")
        p=f/("staged-"+n)
        old=b"" if offset==0 else safe_regular(p)[0]
        need(len(old)==offset,"SIZE_CONFLICT")
        atomic(p,old+data); r["received"][n]+=len(data); save(f/"record.json",r); return r
    if op=="seal":
        need(r["state"]=="STAGING","STATE")
        m=valid_manifest(r["manifest"])
        for n,row in m["files"].items():
            b,_=safe_regular(f/("staged-"+n))
            need(len(b)==row["bytes"] and digest(b)==row["after"],"STAGED_INTEGRITY")
            compile(b,n,"exec")
        r["state"]="AWAITING_OWNER_SIGNATURE"; save(f/"record.json",r)
        return r
    if op=="approve":
        need(r["state"]=="AWAITING_OWNER_SIGNATURE","STATE")
        sig=base64.b64decode(d["signature"],validate=True); need(len(sig)==64,"SIGNATURE_SIZE")
        # Broker can relay but cannot generate the signature.
        atomic(f/"signature",sig)
        r["state"]="PENDING_VERIFICATION"; save(f/"record.json",r)
        return r
    if op=="cancel":
        need(r["state"] in ("STAGING","AWAITING_OWNER_SIGNATURE"),"STATE")
        r["state"]="CANCELED"; save(f/"record.json",r); return r
    raise ValueError("OPERATION_SCOPE")
