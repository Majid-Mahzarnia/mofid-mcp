#!/usr/bin/env python3
"""Build a separate candidate on top of the existing pinned capital UI build."""
import argparse
import hashlib
import importlib.util
import os
from pathlib import Path
import re
HERE=Path(__file__).resolve().parent
BASE_BUILDER=HERE.parent.parent/"dashboard"/"build.py"
def once(s,a,b):
    if s.count(a)!=1:raise ValueError("BASE_ANCHOR_MISMATCH: "+a[:80])
    return s.replace(a,b)
def build(base):
    spec=importlib.util.spec_from_file_location("capital_base_builder",BASE_BUILDER)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    src=mod.build(base).decode()
    pattern=re.compile(r"^cat > ([a-z.]+) <<'CC_EMBED_(\d+)_END'\n([\s\S]*?)^CC_EMBED_\2_END$",re.M)
    found=[]
    def change(m):
        name,n,body=m.groups()
        if name=="server.py":
            body=once(body,"def db():",(HERE/"server_fragment.py").read_text()+"\ndef db():")
            body=once(body,"   if path=='/api/live-scanner':","   if path=='/api/codal-progress':\n    if not rate('codal-progress:'+u['name'],30,60):return self.fail(429,'Research request limit')\n    return self.send(200,codal_progress())\n   if path=='/api/live-scanner':")
            found.append(name)
        elif name=="app.js":
            anchor="function overviewVisual(root,d){"
            body=once(body,anchor,(HERE/"app_fragment.js").read_text()+"\n"+anchor)
            anchor="capTop(capitalSlot,{status:'LOADING'});"
            body=once(body,anchor,anchor+"let codalSlot=add(root,'div');codalSlot.dataset.codalProgress='1';codalProgressContent(codalSlot,{status:'LOADING'});")
            anchor="if(view==='overview')pollCapital();"
            if body.count(anchor)!=2:raise ValueError("CAPITAL_POLL_ANCHOR")
            body=body.replace(anchor,"if(view==='overview'){pollCapital();pollCodalProgress();}")
            found.append(name)
        return "cat > "+name+" <<'CC_EMBED_"+n+"_END'\n"+body+"CC_EMBED_"+n+"_END"
    output=pattern.sub(change,src)
    if sorted(found)!=["app.js","server.py"]:raise ValueError("MISSING_EMBEDDED_SOURCES")
    output=once(output," assert req('GET','/api/capital-dashboard')[0]==401"," assert req('GET','/api/capital-dashboard')[0]==401\n assert req('GET','/api/codal-progress')[0]==401")
    anchor=" assert req('GET','/api/overview',cookie=cookie)[0]==200"
    output=once(output,anchor,anchor+"\n status,progress,_=req('GET','/api/codal-progress',cookie=cookie);assert status==200 and progress.get('schema_version')=='capital.codal.progress.1' and progress.get('status') not in ('STALE','UNAVAILABLE') and progress.get('decision')=='NO_TRADE' and progress.get('queue_total',0)>0;print('ATLAS_CODAL_PROGRESS_HTTPS_RBAC: PASS',progress['queue_total'])")
    return output.encode()
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--base",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.base.resolve()==a.output.resolve() or a.output.exists() or a.output.is_symlink():p.error("Use a new independent output file")
    data=build(a.base.read_bytes())
    fd=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o700)
    with os.fdopen(fd,"wb") as f:f.write(data)
    print("CODAL_DASHBOARD_BUILD: PASS",hashlib.sha256(data).hexdigest())
if __name__=="__main__":main()
