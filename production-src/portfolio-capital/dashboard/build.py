#!/usr/bin/env python3
"""Build a candidate self-contained ATLAS installer; original source is unchanged."""
import argparse
import hashlib
from pathlib import Path
import re
import os

HERE=Path(__file__).resolve().parent
BASE_HASH="501e70f1a7a33bd7187b2049369345bc91d7bdbad705609e221287296ac2b667"
def once(s,a,b):
    if s.count(a)!=1:raise ValueError("BASE_ANCHOR_MISMATCH: "+a[:70])
    return s.replace(a,b)
def build(base):
    if hashlib.sha256(base).hexdigest()!=BASE_HASH:raise ValueError("BASE_HASH_MISMATCH")
    src=base.decode()
    pattern=re.compile(r"^cat > ([a-z.]+) <<'CC_EMBED_(\d+)_END'\n([\s\S]*?)^CC_EMBED_\2_END$",re.M)
    found=[]
    def change(m):
        name,n,body=m.groups()
        if name=="server.py":
            body=once(body,"def db():",(HERE/"server_fragment.py").read_text()+"\ndef db():")
            body=once(body,"   if path=='/api/live-scanner':","   if path=='/api/capital-dashboard':\n    if not rate('capital:'+u['name'],30,60):return self.fail(429,'Research request limit')\n    d=capital_dashboard()\n    if q.get('compact',['0'])[0]=='1':d={k:v for k,v in d.items() if k!='rows'}\n    return self.send(200,d)\n   if path=='/api/live-scanner':")
            found.append(name)
        elif name=="app.js":
            body=once(body,"const pages={overview:", "const pages={capital_safety:['حفاظت سرمایه','Capital protection'],capital_established:['فرصت‌های باسابقه','Established opportunities'],capital_emerging:['فرصت‌های نوظهور','Emerging opportunities'],capital_liquidity:['نقدشوندگی و ورود','Liquidity & entry'],capital_validation:['اعتبارسنجی سود ماهانه','Monthly validation'],overview:")
            body=once(body,"['overview','market','search','portfolio','research','fundamental','statistical_ranking','quality','universe']","['overview','market','search','portfolio','research','fundamental','statistical_ranking','quality','universe']],[t('حفاظت سرمایه و سود ماهانه','Capital protection & monthly profit'),['capital_safety','capital_established','capital_emerging','capital_liquidity','capital_validation']")
            body=once(body,"function overviewVisual(root,d){",""+(HERE/"app_fragment.js").read_text()+"\nfunction overviewVisual(root,d){let capitalSlot=add(root,'div');capitalSlot.dataset.capitalTop='1';capTop(capitalSlot,{status:'LOADING'});")
            body=once(body,"if(view==='symbol'){let d=await api('symbol?key='+encodeURIComponent(selectedKey));symbolVisual(root,d)}","if(view.startsWith('capital_')){let d=await api('capital-dashboard');capPage(root,d,view)}\n else if(view==='symbol'){let d=await api('symbol?key='+encodeURIComponent(selectedKey));symbolVisual(root,d)}")
            body=once(body,"c.replaceChildren(root);if(['overview','market'].includes(view))livePoll();","c.replaceChildren(root);if(view==='overview')pollCapital();if(['overview','market'].includes(view))livePoll();")
            body=once(body,"if(['overview','market'].includes(view))pollOverview();","if(['overview','market'].includes(view))pollOverview();if(view==='overview')pollCapital();")
            found.append(name)
        return "cat > "+name+" <<'CC_EMBED_"+n+"_END'\n"+body+"CC_EMBED_"+n+"_END"
    output=pattern.sub(change,src)
    if sorted(found)!=["app.js","server.py"]:raise ValueError("MISSING_EMBEDDED_SOURCES")
    # Require the normal authenticated endpoint and a fresh published market
    # summary during the existing upgrade acceptance/rollback transaction.
    output=once(output," assert req('GET','/api/market-map')[0]==401"," assert req('GET','/api/market-map')[0]==401\n assert req('GET','/api/capital-dashboard')[0]==401")
    output=once(output," assert req('GET','/api/overview',cookie=cookie)[0]==200"," assert req('GET','/api/overview',cookie=cookie)[0]==200\n status,cap,_=req('GET','/api/capital-dashboard?compact=1',cookie=cookie);assert status==200 and cap.get('status')=='RESEARCH_ONLY' and cap.get('decision')=='NO_TRADE' and cap.get('forecast_status')=='UNKNOWN' and cap.get('universe',0)>0 and 'rows' not in cap;print('ATLAS_CAPITAL_DASHBOARD_HTTPS_RBAC: PASS',cap['universe'])")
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
    print("CAPITAL_DASHBOARD_BUILD: PASS",hashlib.sha256(data).hexdigest())
if __name__=="__main__":main()
