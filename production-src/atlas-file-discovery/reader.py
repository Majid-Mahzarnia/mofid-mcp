"""Non-privileged Linux filesystem reader via socket activation.
Do not add capabilities, change file modes, or make this socket public.
"""
import json,os,pwd,re,socket,struct
from discovery import read_exact,validate,require,MAX_REPLY
def read_request(req):
    require(type(req) is dict and set(req)=={"action","path","offset","limit"} and req["action"]=="read","ACTION_DENIED")
    path=validate(req["path"])
    offset,limit=req["offset"],req["limit"]
    require(type(offset) is int and 0<=offset<=131072,"OFFSET_SCOPE")
    require(type(limit) is int and 1<=limit<=3000,"LIMIT_SCOPE")
    text,sha,_=read_exact(path)
    require(offset<=len(text),"OFFSET_SCOPE")
    end=min(len(text),offset+limit)
    return {"status":"OK","path":path,"authorization":"linux-account","sha256":sha,"offset":offset,"next_offset":end,"total_chars":len(text),"eof":end==len(text),"content":text[offset:end]}
def safe_read(req):
    try:return read_request(req)
    except PermissionError:return {"status":"ERROR","reason":"LINUX_ACCESS_DENIED"}
    except FileNotFoundError:return {"status":"ERROR","reason":"FILE_NOT_FOUND_OR_INACCESSIBLE"}
    except OSError:return {"status":"ERROR","reason":"FILE_UNAVAILABLE"}
    except UnicodeError:return {"status":"ERROR","reason":"NON_UTF8_FILE"}
    except ValueError as e:
        reason=str(e) if re.fullmatch(r"[A-Z_]{1,60}",str(e)) else "READ_DENIED"
        return {"status":"ERROR","reason":reason}
    except Exception:return {"status":"ERROR","reason":"READ_DENIED"}
def startup_check():
    target=pwd.getpwnam("atlas-file-reader")
    require(os.geteuid()==target.pw_uid and os.geteuid()!=0 and os.getegid()==target.pw_gid and set(os.getgroups())<={target.pw_gid},"UNEXPECTED_PRIVILEGES")
    with open("/proc/self/status") as f:
        p=dict(line.split(":",1) for line in f if ":" in line)
    require(all(int(p[k].strip(),16)==0 for k in ("CapEff","CapPrm","CapAmb","CapBnd")),"CAPABILITIES_PRESENT")
    require(p.get("NoNewPrivs","").strip()=="1","NO_NEW_PRIVILEGES_MISSING")
    require(os.environ.get("LISTEN_PID")==str(os.getpid()) and os.environ.get("LISTEN_FDS")=="1","SOCKET_ACTIVATION_REQUIRED")
def start():
    startup_check()
    with socket.socket(fileno=3) as s:
        require(s.family==socket.AF_UNIX and s.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN)==1,"INVALID_SOCKET")
        while True:
            c,_=s.accept()
            with c:
                try:
                    c.settimeout(8)
                    peer=struct.unpack("3i",c.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]
                    require(peer==0,"PEER_DENIED")
                    raw=c.makefile("rb").readline(16385)
                    require(0<len(raw)<=16384,"REQUEST_TOO_LARGE")
                    result=safe_read(json.loads(raw))
                except Exception:result={"status":"ERROR","reason":"REQUEST_DENIED"}
                print(json.dumps({"action":"read","status":result.get("status"),"reason":result.get("reason")}),flush=True)
                b=json.dumps(result,ensure_ascii=True,separators=(",",":")).encode()
                if len(b)>MAX_REPLY:b=b'{"status":"ERROR","reason":"REPLY_TOO_LARGE"}'
                try:c.sendall(b+b"\n")
                except OSError:pass
if __name__=="__main__":start()
