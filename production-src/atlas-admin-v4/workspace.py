"""Restricted transactional workspace, not a path to system/application credentials."""
import os, time, stat, difflib
from core import *

def state_of(p):
    try:
        b,mode=safe_regular(p)
        return b,mode
    except FileNotFoundError: return None,None
def sha_or_missing(b): return None if b is None else digest(b)
def transaction(rel,expected,after,mode=0o600):
    p=workspace_path(rel)
    before,old_mode=state_of(p)
    need(sha_or_missing(before)==expected,"BASELINE_CHANGED")
    if after is not None:
        need(len(after)<=MAX_TEXT,"FILE_TOO_LARGE")
        text=text_data(after)
        if p.suffix==".py": compile(text,rel,"exec")
        if p.suffix==".json": json.loads(text)
    need(mode in (0o600,0o640,0o644),"MODE_SCOPE")
    need(len(list(BACKUPS.iterdir()))<500,"BACKUP_LIMIT")
    rid=new_id(); folder=BACKUPS/rid; folder.mkdir(mode=0o700)
    rec={"id":rid,"path":rel,"before":sha_or_missing(before),"after":sha_or_missing(after),"before_mode":old_mode,"after_mode":mode,"status":"PREPARED","created":time.time()}
    if before is not None: atomic(folder/"before",before)
    if after is not None: atomic(folder/"after",after)
    save(folder/"record.json",rec); fsync_dir(BACKUPS)
    return rec
def prepare_move(rel,destination,expected):
    p=workspace_path(rel); dst=workspace_path(destination)
    need(p!=dst,"SAME_PATH")
    b,m=safe_regular(p); text_data(b)
    need(digest(b)==expected,"BASELINE_CHANGED")
    need(not dst.exists() and not dst.is_symlink(),"DESTINATION_EXISTS")
    rec=transaction(rel,expected,b,m)
    rec.update(kind="move",destination=destination)
    save(BACKUPS/rec["id"]/"record.json",rec)
    return rec
def move_apply(folder,rec,rollback):
    a=workspace_path(rec["path"]); b=workspace_path(rec["destination"])
    src,dst=(b,a) if rollback else (a,b)
    need(rec["status"]==("APPLIED" if rollback else "PREPARED"),"INVALID_STATE")
    raw,mode=safe_regular(src)
    need(digest(raw)==rec["before"] and mode==rec["before_mode"],"CURRENT_CHANGED")
    need(not dst.exists() and not dst.is_symlink(),"DESTINATION_EXISTS")
    verified(folder,"before",rec)
    rec["status"]="ROLLING_BACK" if rollback else "APPLYING"; save(folder/"record.json",rec)
    os.rename(src,dst); fsync_dir(src.parent); fsync_dir(dst.parent)
    data,new_mode=safe_regular(dst)
    need(digest(data)==rec["before"] and new_mode==mode,"WRITE_VERIFY")
    rec["status"]="ROLLED_BACK" if rollback else "APPLIED"; save(folder/"record.json",rec)
    return rec
def verified(folder,which,rec):
    h=rec[which]
    if h is None: return None
    b,_=safe_regular(folder/which)
    need(digest(b)==h,"BACKUP_INTEGRITY")
    return b
def apply(rid,rollback=False):
    folder=BACKUPS/valid_id(rid); safe_dir(folder)
    rec=load(folder/"record.json")
    if rec.get("kind")=="move": return move_apply(folder,rec,rollback)
    p=workspace_path(rec["path"]); before,mode=state_of(p)
    source,target=("after","before") if rollback else ("before","after")
    need(rec["status"]==("APPLIED" if rollback else "PREPARED"),"INVALID_STATE")
    need(sha_or_missing(before)==rec[source] and mode==rec[source+"_mode"] if before is not None else rec[source] is None,"CURRENT_CHANGED")
    data=verified(folder,target,rec)
    rec["status"]="ROLLING_BACK" if rollback else "APPLYING"; save(folder/"record.json",rec)
    if data is None: p.unlink(); fsync_dir(p.parent)
    else: atomic(p,data,rec[target+"_mode"])
    actual,actual_mode=state_of(p); need(sha_or_missing(actual)==rec[target] and (actual is None or actual_mode==rec[target+"_mode"]),"WRITE_VERIFY")
    rec["status"]="ROLLED_BACK" if rollback else "APPLIED"; save(folder/"record.json",rec)
    return rec
def recover():
    for folder in BACKUPS.iterdir():
        if not ID.fullmatch(folder.name): continue
        try:
            rec=load(folder/"record.json")
            if rec["status"] not in ("APPLYING","ROLLING_BACK"): continue
            actual,mode=state_of(workspace_path(rec["path"]))
            a=sha_or_missing(actual)
            if rec.get("kind")=="move":
                other,other_mode=state_of(workspace_path(rec["destination"]))
                if a is None and sha_or_missing(other)==rec["before"] and other_mode==rec["before_mode"]: rec["status"]="APPLIED"
                elif a==rec["before"] and mode==rec["before_mode"] and other is None: rec["status"]="ROLLED_BACK" if rec["status"]=="ROLLING_BACK" else "PREPARED"
                else: rec["status"]="CONFLICT"
            elif a==rec["after"] and (actual is None or mode==rec["after_mode"]): rec["status"]="APPLIED"
            elif a==rec["before"] and (actual is None or mode==rec["before_mode"]): rec["status"]="ROLLED_BACK" if rec["status"]=="ROLLING_BACK" else "PREPARED"
            else: rec["status"]="CONFLICT"
            save(folder/"record.json",rec)
        except Exception: audit("RECOVERY_ERROR",id=folder.name)
def inventory(rel,offset,limit):
    p=workspace_path(rel,True); safe_dir(p)
    rows=[]
    for c in sorted(p.iterdir()):
        try:
            part_path(c.name)
            st=c.lstat()
            if stat.S_ISDIR(st.st_mode): safe_dir(c); rows.append({"name":c.name,"type":"directory"})
            elif stat.S_ISREG(st.st_mode):
                b,m=safe_regular(c); rows.append({"name":c.name,"type":"file","sha256":digest(b),"bytes":len(b),"mode":oct(m)})
        except (ValueError,OSError): continue
    return page(rows,offset,limit)
def handle(d):
    op=d["op"]; rel=d.get("path","")
    if op=="list": return inventory(rel,d.get("offset",0),d.get("limit",30))
    if op=="mkdir":
        p=workspace_path(rel); p.mkdir(mode=0o700); fsync_dir(p.parent); return {"status":"CREATED"}
    if op=="read":
        p=workspace_path(rel); b,m=safe_regular(p)
        return {"sha256":digest(b),"mode":oct(m),**text_page(text_data(b),d.get("offset",0),d.get("limit",3000))}
    if op=="move_prepare": return prepare_move(rel,d.get("destination"),d.get("expected_sha256"))
    if op=="backup":
        p=workspace_path(rel); b,m=safe_regular(p); text_data(b)
        rec=transaction(rel,digest(b),b,m)
        rec["status"]="BACKUP"; save(BACKUPS/rec["id"]/"record.json",rec)
        return rec
    if op=="restore_prepare":
        f=BACKUPS/valid_id(d.get("id")); rec=load(f/"record.json")
        b=verified(f,"before",rec); need(b is not None,"NO_ORIGINAL")
        return transaction(rec["path"],d.get("expected_sha256"),b,rec["before_mode"])
    if op=="prepare":
        need(isinstance(d.get("content"),str),"CONTENT_REQUIRED")
        rec=transaction(rel,d.get("expected_sha256"),d["content"].encode(),d.get("mode",0o600))
        return rec
    if op=="patch":
        p=workspace_path(rel); b,m=safe_regular(p); s=text_data(b)
        old,new=d.get("old"),d.get("new")
        need(isinstance(old,str) and isinstance(new,str) and old and s.count(old)==1,"EXACT_MATCH_REQUIRED")
        updated=s.replace(old,new,1)
        rec=transaction(rel,d.get("expected_sha256"),updated.encode(),m)
        rec["diff"]="".join(difflib.unified_diff(s.splitlines(True),updated.splitlines(True)))[:3000]
        return rec
    if op in ("apply","rollback"): return apply(d.get("id"),op=="rollback")
    if op=="backups":
        rows=[]
        for f in sorted(BACKUPS.iterdir()):
            if ID.fullmatch(f.name) and (f/"record.json").exists(): rows.append(load(f/"record.json"))
        return page(rows,d.get("offset",0),d.get("limit",30))
    if op=="integrity":
        f=BACKUPS/valid_id(d.get("id")); rec=load(f/"record.json")
        for w in ("before","after"): verified(f,w,rec)
        return {"status":"OK","record":rec}
    if op=="search":
        needle=d.get("query",""); need(isinstance(needle,str) and 1<=len(needle)<=150,"INVALID_QUERY")
        p=workspace_path(rel,True); safe_dir(p); rows=[]; seen=0
        for root,dirs,files in os.walk(p,followlinks=False):
            dirs[:]=[x for x in dirs if PART.fullmatch(x) and not SECRET_NAME.search(x)]
            for name in files:
                seen+=1
                if seen>1000: break
                fp=Path(root)/name
                try:
                    rr=str(fp.relative_to(WORK)); workspace_path(rr)
                    b,_=safe_regular(fp); s=text_data(b)
                    if needle in rr or needle in s: rows.append({"path":rr,"matches":s.count(needle)})
                except (ValueError,OSError,UnicodeError): continue
            if seen>1000: break
        return {**page(rows,d.get("offset",0),d.get("limit",30)),"scanned":min(seen,1000),"scan_truncated":seen>1000}
    raise ValueError("OPERATION_SCOPE")
