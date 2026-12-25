"""Owner-only local authorization. Never callable from MCP."""
import os,sys,json,time,tempfile
from pathlib import Path
from discovery import APPROVALS,SCOPES,approval_name,read_exact,validate,grantable
def save(dest,rec):
    fd,tmp=tempfile.mkstemp(prefix=".approve-",dir=dest.parent)
    try:
        with os.fdopen(fd,"w") as f:
            os.fchmod(f.fileno(),0o600);json.dump(rec,f);f.flush();os.fsync(f.fileno())
        os.replace(tmp,dest)
        fd=os.open(dest.parent,os.O_DIRECTORY);os.fsync(fd);os.close(fd)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def main():
    if os.geteuid()!=0:raise SystemExit("ROOT_REQUIRED")
    if len(sys.argv)!=3 or sys.argv[1] not in ("approve","revoke","grant-dir","revoke-dir"):
        raise SystemExit("Usage: approval-launch.py approve|revoke|grant-dir|revoke-dir /absolute/path")
    cmd,path=sys.argv[1:]
    validate(path)
    if cmd in ("grant-dir","revoke-dir"):
        dest=SCOPES/approval_name(path)
        if cmd=="revoke-dir":
            dest.unlink(missing_ok=True);print("DIRECTORY GRANT REVOKED");return
        st=grantable(path)
        print("Directory:",path)
        print("Standing read access extends to future non-sensitive supported source/text files in this directory.")
        print("Use only a dedicated root-controlled, non-sensitive folder. Do not place credentials there.")
        if input("Type GRANT to authorize this directory: ")!="GRANT":raise SystemExit("CANCELED")
        save(dest,{"path":path,"type":"directory-read","dev":st.st_dev,"ino":st.st_ino,"created":time.time()})
        print("DIRECTORY GRANT ACTIVE");return
    dest=APPROVALS/approval_name(path)
    if cmd=="revoke":dest.unlink(missing_ok=True);print("REVOKED");return
    _text,sha,st=read_exact(path)
    if input("Confirm this exact file is non-sensitive and may be read by MCP. Type APPROVE: ")!="APPROVE":raise SystemExit("CANCELED")
    save(dest,{"path":path,"sha256":sha,"dev":st.st_dev,"ino":st.st_ino,"expires":time.time()+86400})
    print("EXACT FILE READ APPROVED for 24 hours")
if __name__=="__main__":main()
