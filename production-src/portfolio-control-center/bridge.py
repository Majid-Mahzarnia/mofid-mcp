"""Private OTP adapter: retains existing AuthIPCHandler UID contract."""
import json, os, pwd, grp, socket, struct
from pathlib import Path
P='/run/portfolio-auth-bridge/bridge.sock'
uid=pwd.getpwnam('portfolio-ui').pw_uid
with socket.socket(socket.AF_UNIX) as server:
    if os.path.exists(P): os.unlink(P)
    server.bind(P);os.chmod(P,0o660);server.listen(8)
    while True:
        c,_=server.accept()
        with c:
            try:
                c.settimeout(8)
                if struct.unpack('3i',c.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]!=uid: raise PermissionError()
                raw=c.makefile('rb').readline(2049)
                if not raw or len(raw)>2048: raise ValueError()
                d=json.loads(raw); a=d.get('action')
                if a=='status': d={'action':'status'}
                elif a=='submit':
                    if not isinstance(d.get('token'),str) or not 1<=len(d['token'])<=128 or not isinstance(d.get('otp'),str) or not d['otp'].isascii() or not d['otp'].isdigit() or not 4<=len(d['otp'])<=8: raise ValueError()
                    d={k:d[k] for k in ('action','token','otp')}
                else: raise ValueError()
                with socket.socket(socket.AF_UNIX) as upstream:
                    upstream.settimeout(5);upstream.connect('/run/mofid-auth/auth.sock');upstream.sendall(json.dumps(d).encode()+b'\n');raw=upstream.makefile('rb').readline(8193)
                if not raw or len(raw)>8192:raise ValueError()
                r=json.loads(raw);out={'status':str(r.get('status','UNKNOWN'))[:80]}
                if a=='status' and out['status']=='OTP_REQUIRED' and isinstance(r.get('form_token'),str):out['form_token']=r['form_token']
            except Exception as exc: out={'status':'AUTH_IPC_UNAVAILABLE','error_type':type(exc).__name__}
            try:c.sendall(json.dumps(out).encode()+b'\n')
            except OSError:pass
