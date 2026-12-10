#!/usr/bin/env python3
"""Bounded UI adjustment observation, followed by paired daily evidence only if observed."""
import argparse
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import time
from contextlib import closing
from zoneinfo import ZoneInfo
import raw_chart_discovery as d

TEHRAN=ZoneInfo("Asia/Tehran")
UI_BUDGET=16
DAILY_BUDGET=2
MAX_BODY=2*1024*1024
ADJ={"تعدیل شده","تعدیل‌شده"}
RAW={"تعدیل نشده","تعدیل‌نشده","بدون تعدیل"}
LABELS=ADJ|RAW
KEYS=("t","o","h","l","c","v")
def require(ok,reason):
    if not ok:raise ValueError(reason)
def save(path,obj):
    data=json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    require(len(data)<=MAX_BODY,"OUTPUT_LIMIT")
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
    return hashlib.sha256(data).hexdigest()
def decode(raw,now):
    require(0<len(raw)<=MAX_BODY,"RESPONSE_LIMIT")
    obj=json.loads(raw)
    require(isinstance(obj,dict) and obj.get("s")=="ok","CHART_STATUS")
    require(all(isinstance(obj.get(k),list) for k in KEYS),"CHART_FIELDS")
    n=len(obj["t"])
    require(0<n<=520 and all(len(obj[k])==n for k in KEYS),"CHART_LENGTH")
    rows={};prev=0;today=now.astimezone(TEHRAN).date()
    for ts,o,h,l,c,v in zip(*(obj[k] for k in KEYS)):
        require(type(ts) is int and prev<ts<=int(now.timestamp()),"TIMESTAMP_ORDER")
        prev=ts
        day=dt.datetime.fromtimestamp(ts,TEHRAN).date()
        require(day<=today,"FUTURE_DAY")
        require(all(type(x) in (float,int) and math.isfinite(x) for x in (o,h,l,c,v)),"NUMERIC")
        require(0<l<=min(o,c)<=max(o,c)<=h and v>=0,"OHLCV")
        require(day.isoformat() not in rows,"DUPLICATE_DAILY_DATE")
        rows[day.isoformat()]=(o,h,l,c,v)
    # Store only the standard candle arrays; no arbitrary response values.
    return {k:obj[k] for k in KEYS},rows
def comparison(a,b,latest):
    days=sorted(set(a)&set(b))
    require(days,"NO_COMMON_DATES")
    price_diff=sum(any(a[k][i]!=b[k][i] for i in range(4)) for k in days)
    vol_diff=sum(a[k][4]!=b[k][4] for k in days)
    r={"common_completed_dates":len(days),"first_common_date":days[0],"last_common_date":days[-1],
       "adjusted_only_dates":len(set(a)-set(b)),"raw_requested_only_dates":len(set(b)-set(a)),
       "different_ohlc_dates":price_diff,"different_volume_dates":vol_diff,"latest_common_adjusted_close":a[days[-1]][3],
       "latest_common_raw_requested_close":b[days[-1]][3],"broker_closing_price_comparison":None}
    if latest and latest[0]==days[-1]:
        r["broker_closing_price_comparison"]={"date":latest[0],"closing_price_irr":latest[1],
            "adjusted_equal":a[days[-1]][3]==latest[1],"raw_requested_equal":b[days[-1]][3]==latest[1],
            "independent_source":False}
    return r
def latest_snapshot(now):
    with closing(sqlite3.connect((d.HOME/"database/market.db").resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        row=db.execute("SELECT last_trade_date,closing_price FROM market_snapshots WHERE isin=? ORDER BY snapshot_time DESC LIMIT 1",(d.TARGET,)).fetchone()
    if row and isinstance(row[0],str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",row[0][:10]) and type(row[1]) in (int,float) and math.isfinite(row[1]) and row[1]>0:return row[0][:10],row[1]
    return None
def control_labels(frame):
    require(d.declared_blob(frame),"BLOB_REVIEW")
    return frame.evaluate("""() => {
      if(self.origin!=='https://tg.mofidonline.com')return [];
      const allowed=new Set(['تعدیل شده','تعدیل‌شده','تعدیل نشده','تعدیل‌نشده','بدون تعدیل']);
      const result=[];
      for(const e of document.querySelectorAll('button,[role=button],[role=menuitem],[role=option]')){
        if(!e.getClientRects().length)continue;
        for(const v of [e.innerText,e.getAttribute('aria-label'),e.getAttribute('title')]){
          if(allowed.has((v||'').trim()))result.push((v||'').trim());
        }
      }
      return [...new Set(result)];
    }""")
def locate(frame,labels):
    require(d.declared_blob(frame),"BLOB_REVIEW")
    controls=frame.locator('button,[role=button],[role=menuitem],[role=option]').all()
    require(len(controls)<=500,"CONTROL_BUDGET")
    found=[]
    for c in controls:
        if c.is_visible() and c.is_enabled():
            match=c.evaluate("(e,labels)=>self.origin==='https://tg.mofidonline.com' && [e.innerText,e.getAttribute('aria-label'),e.getAttribute('title')].some(x=>labels.includes((x||'').trim()))",sorted(labels))
            if match:found.append(c)
    require(len(found)==1,"CONTROL_NOT_UNIQUE")
    return found[0]
def settle(page,seconds,stopped):
    for _ in range(seconds):
        if stopped():break
        page.wait_for_timeout(1000)
def switch(frame,page,source,target,stopped):
    # At most two explicit UI clicks: existing button then exact menu option.
    require(not stopped(),"HTTP_STOP")
    locate(frame,source).click(timeout=5000)
    settle(page,2,stopped)
    labels=set(control_labels(frame))
    if labels&target and labels&source:
        require(not stopped(),"HTTP_STOP")
        locate(frame,target).click(timeout=5000)
        settle(page,2,stopped)
    labels=set(control_labels(frame))
    return labels
def run(out):
    from playwright.sync_api import sync_playwright
    report={"schema_version":"capital.raw-candle-pilot.1","isin":d.TARGET,"status":"SOURCE_REVIEW_REQUIRED",
        "decision":"NO_TRADE","raw_basis_verified":False,"daily_raw_imports":0,"database_writes":0,
        "ranking_eligible":False,"ui_requests_allowed":0,"ui_requests_blocked":0,"daily_requests":0,
        "observed":[],"stop_http_statuses":[],"restore_status":"NOT_NEEDED","paired_daily":None}
    count=0;blocked=0;stopped=False;headers=None;phase="BOOT";frame=None
    def stopped_fn():return stopped
    with sync_playwright() as pw:
        profile=d.HOME/"snap/chromium/common/mofid-auth"
        require(profile.is_dir() and not profile.is_symlink() and profile.stat().st_uid==os.geteuid(),"PROFILE_REQUIRED")
        ctx=pw.chromium.launch_persistent_context(user_data_dir=str(profile),executable_path="/snap/bin/chromium",
            headless=True,chromium_sandbox=True,ignore_https_errors=False,accept_downloads=False,service_workers="block",
            viewport={"width":1920,"height":1080},timeout=30000)
        try:
            page=ctx.pages[0] if ctx.pages else ctx.new_page()
            def route(r):
                nonlocal count,blocked,stopped
                if stopped or count>=UI_BUDGET:
                    blocked+=1;r.abort();return
                try:
                    require(r.request.method=="GET","METHOD")
                    d.metadata(r.request.url)
                except (ValueError,TypeError):
                    stopped=True;blocked+=1;r.abort();return
                count+=1;r.continue_()
            def response(r):
                nonlocal stopped,headers
                if not (d.trusted(r.url) or d.trusted(r.url,"mofidonline.com")):return
                if r.status in (401,403,429):
                    stopped=True
                    if r.status not in report["stop_http_statuses"]:report["stop_http_statuses"].append(r.status)
                if not d.trusted(r.url,"mofidonline.com") or d.urlsplit(r.url).path!=d.CHART:return
                if len(report["observed"])>=UI_BUDGET:return
                try:
                    q=d.metadata(r.url)
                    if r.request.method!="GET":stopped=True;return
                    report["observed"].append({"phase":phase,"http":r.status,"query":q})
                    if r.status==200 and q.get("symbol")==d.TARGET and q.get("adjusted") in ("true","false"):
                        # Only use the existing scanner's header allowlist.
                        # Never store or print these values.
                        headers={k:v for k,v in r.request.all_headers().items() if k.lower() in ("authorization","accept","origin","referer","content-type","x-requested-with")}
                except (TypeError,ValueError):stopped=True
            ctx.route(re.compile(r"^https://mofidonline\.com(?::443)?/apigateway/api/v1/charts/history(?:\?.*)?$"),route)
            ctx.on("response",response)
            try:
                for path in ("/","/market","/trading-chart/"+d.TARGET):
                    require(not stopped,"HTTP_STOP")
                    r=page.goto(d.BASE+path,wait_until="domcontentloaded",timeout=30000)
                    require(r is not None and r.ok and d.trusted(page.url) and d.urlsplit(page.url).path.rstrip("/")==path.rstrip("/"),"NAVIGATION")
                    settle(page,8,stopped_fn)
                    print("PILOT_PAGE:",path,"UI_REQUESTS",count,flush=True)
                require(not stopped,"HTTP_STOP")
                require(any(r["phase"]=="BOOT" and r["http"]==200 and r["query"].get("symbol")==d.TARGET and r["query"].get("adjusted")=="true" for r in report["observed"]),"ADJUSTED_UI_EVIDENCE")
                blobs=[f for f in page.frames if d.declared_blob(f)]
                require(len(blobs)==1,"CHART_BLOB_NOT_UNIQUE")
                frame=blobs[0]
                initial=set(control_labels(frame));report["initial_labels"]=sorted(initial)
                require(initial&ADJ and not initial&RAW,"INITIAL_ADJUSTMENT_NOT_UNIQUE")
                report["restore_status"]="REQUIRED"
                phase="TOGGLE_RAW"
                try:
                    labels=switch(frame,page,ADJ,RAW,stopped_fn)
                    report["after_toggle_labels"]=sorted(labels)
                    settle(page,6,stopped_fn)
                    require(not stopped,"HTTP_STOP")
                    require(any(r["phase"]=="TOGGLE_RAW" and r["http"]==200 and r["query"].get("symbol")==d.TARGET and r["query"].get("adjusted")=="false" for r in report["observed"]),"RAW_UI_RESPONSE_NOT_OBSERVED")
                    require(set(control_labels(frame))&RAW and not set(control_labels(frame))&ADJ,"RAW_UI_LABEL_NOT_CONFIRMED")
                    report["raw_ui_observed"]=True
                    print("RAW_UI_RESPONSE: OBSERVED",flush=True)
                finally:
                    phase="RESTORE"
                    # Restoration is a single UI operation, not a network retry.
                    # If auth/rate limits occur, avoid further requests.
                    try:
                        labels=set(control_labels(frame))
                        if labels&ADJ and not labels&RAW:report["restore_status"]="ORIGINAL_LABEL_PRESENT"
                        elif not stopped and labels&RAW and not labels&ADJ:
                            labels=switch(frame,page,RAW,ADJ,stopped_fn)
                            settle(page,5,stopped_fn)
                            if labels&ADJ and not labels&RAW:report["restore_status"]="ORIGINAL_LABEL_RESTORED"
                        elif not stopped:
                            page.keyboard.press("Escape")
                            if set(control_labels(frame))&ADJ and not set(control_labels(frame))&RAW:report["restore_status"]="ORIGINAL_LABEL_PRESENT"
                    except Exception:pass
                    print("RESTORE_STATUS:",report["restore_status"],flush=True)
                require(not stopped and report["restore_status"] in ("ORIGINAL_LABEL_RESTORED","ORIGINAL_LABEL_PRESENT"),"RESTORE_REVIEW")
                require(headers is not None and report.get("raw_ui_observed") is True,"REQUEST_TEMPLATE")
                # Daily resolution and countback are from the existing scanner's
                # operational contract; adjusted=false was just observed from UI.
                # No mutation of the UI timeframe, no guessed endpoint.
                now=dt.datetime.now(dt.timezone.utc)
                end=int(now.timestamp());start=int((now-dt.timedelta(days=190)).timestamp())
                results={}
                for flag in ("true","false"):
                    require(not stopped,"HTTP_STOP")
                    page.wait_for_timeout(2000)
                    require(not stopped,"HTTP_STOP")
                    params={"symbol":d.TARGET,"resolution":"D","from":str(start),"to":str(end),"adjusted":flag,"countback":"160"}
                    report["daily_requests"]+=1
                    res=ctx.request.get(d.API+d.CHART,params=params,headers=headers,timeout=30000,max_redirects=0,fail_on_status_code=False,max_retries=0)
                    try:
                        if res.status in (401,403,429):
                            stopped=True;report["stop_http_statuses"].append(res.status)
                        require(res.status==200,"DAILY_HTTP_"+str(res.status))
                        require(d.metadata(res.url)==params,"DAILY_RESPONSE_QUERY")
                        # Playwright buffers responses. Reject excessive declared
                        # and actual size before persisting any payload.
                        size=res.headers.get("content-length")
                        if size is not None:require(size.isdecimal() and int(size)<=MAX_BODY,"DECLARED_BODY_LIMIT")
                        raw=res.body()
                        clean,rows=decode(raw,now)
                        cutoff=(now.astimezone(TEHRAN).date()-dt.timedelta(days=190)).isoformat()
                        today=now.astimezone(TEHRAN).date().isoformat()
                        rows={k:v for k,v in rows.items() if cutoff<=k<today}
                        require(rows,"NO_COMPLETED_DAILY_ROWS")
                        name="daily-adjusted.json" if flag=="true" else "daily-raw-requested.json"
                        digest=save(out/name,{"schema_version":"capital.chart-candidate.1","query":params,
                            "captured_at":dt.datetime.now(dt.timezone.utc).isoformat(),"body_sha256":hashlib.sha256(raw).hexdigest(),"candles":clean,
                            "raw_basis_verified":False,"ranking_eligible":False})
                        results[flag]=(rows,digest)
                        print("DAILY_CANDIDATE:",flag,len(rows),flush=True)
                    finally:res.dispose()
                comp=comparison(results["true"][0],results["false"][0],latest_snapshot(now))
                comp["adjusted_file_sha256"]=results["true"][1];comp["raw_requested_file_sha256"]=results["false"][1]
                report["paired_daily"]=comp;report["status"]="PAIRED_DAILY_CANDIDATES_ONLY"
            except Exception as exc:
                # Exceptions may contain credentials, URLs or browser details.
                # Retain only fixed reason codes raised by require().
                reason=str(exc) if type(exc) is ValueError and re.fullmatch(r"[A-Z0-9_]{1,80}",str(exc)) else type(exc).__name__
                report["review_reason"]=reason
        finally:
            headers=None;ctx.close()
    report["ui_requests_allowed"]=count;report["ui_requests_blocked"]=blocked
    report["generated_at"]=dt.datetime.now(dt.timezone.utc).isoformat()
    report["limitations"]=["Same-provider comparison only; no independent raw basis or corporate action proof.",
        "Original adjustment label restoration is checked, not all browser/profile settings.",
        "No database changes, no automatic retry or promotion."]
    return report
def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output",type=Path,required=True);a=parser.parse_args()
    require(Path.home()==d.HOME and os.geteuid()!=0,"SERVICE_IDENTITY")
    out=a.output
    require(out.name=="results" and out.is_dir() and not out.is_symlink() and out.stat().st_uid==os.geteuid() and not out.stat().st_mode&0o077 and not any(out.iterdir()),"PRIVATE_OUTPUT")
    fd=d.lock()
    try:
        d.validate_target()
        report=run(out)
        save(out/"raw-candle-pilot.json",report)
        print("RAW_CANDLE_PILOT:",json.dumps(report,ensure_ascii=False,indent=2),flush=True)
        if report["status"]!="PAIRED_DAILY_CANDIDATES_ONLY":raise SystemExit(2)
    finally:os.close(fd)
if __name__=="__main__":
    try:main()
    except Exception as exc:
        print("RAW_CANDLE_PILOT_STOP:",type(exc).__name__,flush=True)
        raise SystemExit(2)
