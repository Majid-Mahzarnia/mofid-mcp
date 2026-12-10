#!/usr/bin/env python3
"""Observe the existing chart UI, without guessing adjustment API semantics."""
import argparse
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from contextlib import closing
from urllib.parse import urlsplit,parse_qsl

HOME=Path("/home/mofid-agent")
BASE="https://tg.mofidonline.com"
API="https://mofidonline.com"
CHART="/apigateway/api/v1/charts/history"
TARGET="IRO1MSMI0001"
MAX_CHART_REQUESTS=4
def require(ok,reason):
    if not ok:raise ValueError(reason)
def trusted(url,host="tg.mofidonline.com"):
    try:
        p=urlsplit(url)
        return p.scheme=="https" and p.hostname==host and p.port in (None,443) and p.username is None and p.password is None
    except ValueError:return False
def metadata(url):
    require(trusted(url,"mofidonline.com"),"UNTRUSTED_API_ORIGIN")
    p=urlsplit(url);require(p.path==CHART and len(p.query)<=2048,"CHART_PATH")
    pairs=parse_qsl(p.query,keep_blank_values=True,max_num_fields=32)
    result={};seen=set()
    rules={"symbol":r"[A-Z0-9]{12}","resolution":r"[A-Za-z0-9]{1,8}","adjusted":r"true|false",
        "from":r"[0-9]{1,16}","to":r"[0-9]{1,16}","countback":r"[0-9]{1,6}"}
    for k,v in pairs:
        if k not in rules:continue
        require(k not in seen and re.fullmatch(rules[k],v),"AMBIGUOUS_CHART_QUERY")
        seen.add(k);result[k]=v
    return result
def validate_target():
    db=HOME/"database/market.db"
    with closing(sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as c:
        c.execute("PRAGMA query_only=ON")
        rows=c.execute("SELECT symbol,asset_group FROM market_universe WHERE isin=?",(TARGET,)).fetchall()
    require(len(rows)==1 and rows[0][1]=="EQUITY" and rows[0][0].replace("ي","ی").replace("ك","ک").strip()=="فملی","TARGET_IDENTITY")
def lock():
    p=HOME/"refresh/worker.lock"
    fd=os.open(p,os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        s=os.fstat(fd);require(stat.S_ISREG(s.st_mode) and s.st_uid==os.geteuid(),"UNSAFE_WORKER_LOCK")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return fd
    except BaseException:os.close(fd);raise
# Only matching adjustment/timeframe phrases from visible chart controls.
CONTROLS=r"""
() => {
 const pattern=/تعدیل(?:\s*نشده|\s*شده|\s*قیمت)?|بدون\s*تعدیل|با\s*تعدیل|افزایش\s*سرمایه|سود\s*نقدی|روزانه|adjust(?:ed|ment|ments)?|unadjusted|dividend(?:s)?|split(?:s)?|daily|^1D$|^D$/i;
 const nodes=[...document.querySelectorAll('button,a,[role="button"],[role="menuitem"],[role="option"],[role="tab"],select,option,[title],[aria-label]')];
 const out=[];
 for(const e of nodes.slice(0,10000)){
  if(!e.getClientRects().length)continue;
  for(const a of [e.getAttribute('aria-label'),e.getAttribute('title'),e.innerText]){
   const v=(a||'').trim();
   if(v.length>0&&v.length<=80&&pattern.test(v)&&!out.some(x=>x.label===v)){
    out.push({label:v,tag:e.tagName,disabled:e.disabled===true,pressed:e.getAttribute('aria-pressed')==='true'});
   }
   if(out.length>=40)return out;
  }
 }
 return out;
}
"""
def observe():
    from playwright.sync_api import sync_playwright
    records=[];errors=[];count=0;blocked=0;stop=False;controls=[];pages=[];observed_requests=0
    with sync_playwright() as pw:
        profile=HOME/"snap/chromium/common/mofid-auth"
        require(profile.is_dir() and not profile.is_symlink() and profile.stat().st_uid==os.geteuid(),"PROFILE_REQUIRED")
        ctx=pw.chromium.launch_persistent_context(user_data_dir=str(profile),executable_path="/snap/bin/chromium",
            headless=True,chromium_sandbox=True,ignore_https_errors=False,accept_downloads=False,
            viewport={"width":1920,"height":1080},timeout=30000)
        try:
            page=ctx.pages[0] if ctx.pages else ctx.new_page()
            def route(r):
                nonlocal count,blocked,stop
                if stop or count>=MAX_CHART_REQUESTS:
                    blocked+=1;r.abort();return
                try:
                    require(r.request.method=="GET","UNEXPECTED_METHOD")
                    metadata(r.request.url)
                except (ValueError,TypeError):
                    stop=True;blocked+=1;r.abort();return
                count+=1;r.continue_()
            def request(r):
                nonlocal observed_requests,stop
                if trusted(r.url,"mofidonline.com") and urlsplit(r.url).path==CHART:
                    observed_requests+=1
                    if observed_requests>MAX_CHART_REQUESTS:stop=True
            def response(r):
                nonlocal stop
                if not (trusted(r.url) or trusted(r.url,"mofidonline.com")):return
                if r.status in (401,403,429):
                    stop=True
                    if r.status not in errors:errors.append(r.status)
                if not trusted(r.url,"mofidonline.com") or urlsplit(r.url).path!=CHART:return
                if len(records)>=MAX_CHART_REQUESTS:stop=True;return
                try:
                    q=metadata(r.url)
                    records.append({"method":r.request.method,"http":r.status,"query":q,
                        "target_match":q.get("symbol")==TARGET})
                except (ValueError,TypeError):stop=True
            ctx.route(re.compile(r"^https://mofidonline\.com(?::443)?/apigateway/api/v1/charts/history(?:\?.*)?$"),route)
            ctx.on("request",request)
            ctx.on("response",response)
            # Same warm-up sequence as the existing market scanner; the
            # primary-equity target is verified against the read-only database.
            for path in ("/","/market","/trading-chart/"+TARGET):
                if stop:break
                r=page.goto(BASE+path,wait_until="domcontentloaded",timeout=30000)
                require(r is not None and r.ok and trusted(page.url),"NAVIGATION_REVIEW")
                require(urlsplit(page.url).path.rstrip("/")==path.rstrip("/"),"PAGE_PATH_CHANGED")
                for _ in range(8):
                    if stop:break
                    page.wait_for_timeout(1000)
                counts=page.evaluate("() => ({canvas:document.querySelectorAll('canvas').length,iframe:document.querySelectorAll('iframe').length,buttons:document.querySelectorAll('button').length,password_inputs:document.querySelectorAll('input[type=password]').length})")
                pages.append({"path":path,"http":r.status,"frames":len(page.frames),"structure":counts,"chart_responses":len(records)})
                print("UI_PAGE_OBSERVED:",path,"HTTP",r.status,"CHART_RESPONSES",len(records),flush=True)
                if counts["password_inputs"]>0:stop=True
                if not trusted(page.url) or urlsplit(page.url).path.rstrip("/")!=path.rstrip("/"):stop=True
            if not stop:
                for i,frame in enumerate(page.frames[:16]):
                    if not trusted(frame.url):continue
                    try:
                        for item in frame.evaluate(CONTROLS):
                            if len(controls)>=80:break
                            # Do not publish arbitrary page text, only short
                            # adjustment/timeframe-related control labels.
                            if isinstance(item,dict) and isinstance(item.get("label"),str) and len(item["label"])<=80:
                                controls.append({"frame":i,"label":item["label"],"tag":item["tag"],"disabled":item["disabled"],"pressed":item["pressed"]})
                    except Exception:continue
            if not stop:require(trusted(page.url) and urlsplit(page.url).path.rstrip("/")=="/trading-chart/"+TARGET,"CHART_ORIGIN_CHANGED")
        finally:ctx.close()
    return {"schema_version":"capital.raw-chart-discovery.1","generated_at":dt.datetime.now(dt.timezone.utc).isoformat(),
        "status":"SOURCE_REVIEW_REQUIRED" if stop else ("UI_OBSERVED_ONLY" if any(r["http"]==200 and r["target_match"] and r["method"]=="GET" for r in records) else "NO_CHART_EVIDENCE"),"isin":TARGET,"chart_requests_allowed":count,
        "api_origin":API,"ui_origin":BASE,"observed_chart_request_events":observed_requests,"pages":pages,
        "chart_requests_blocked":blocked,"chart_request_budget":MAX_CHART_REQUESTS,"stop_http_statuses":errors,
        "chart_responses":records,"adjustment_and_timeframe_controls":controls,
        "raw_basis_verified":False,"daily_raw_imports":0,"database_writes":0,"ranking_eligible":False,"decision":"NO_TRADE",
        "limitations":["Scanner-equivalent navigation; no control clicked or API request fabricated.","Request parameter alone does not establish price basis."]}
def main():
    p=argparse.ArgumentParser();p.add_argument("--output",type=Path,required=True);a=p.parse_args()
    require(Path.home()==HOME and os.geteuid()!=0,"SERVICE_IDENTITY_REQUIRED")
    s=a.output.parent.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid==os.geteuid() and not s.st_mode&0o077 and a.output.name=="raw-chart-discovery.json","PRIVATE_OUTPUT")
    fd=lock()
    try:
        validate_target();d=observe()
        raw=json.dumps(d,ensure_ascii=False,allow_nan=False,indent=2).encode()
        require(len(raw)<=65536,"REPORT_SIZE")
        out=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(out,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
        print("RAW_CHART_DISCOVERY:",raw.decode(),flush=True)
        if d["status"]!="UI_OBSERVED_ONLY":raise SystemExit(2)
    finally:os.close(fd)
if __name__=="__main__":
    try:main()
    except Exception as exc:
        # Never print exception details containing browser URLs or session data.
        print("RAW_CHART_DISCOVERY_STOP:",type(exc).__name__,flush=True)
        raise SystemExit(2)
