#!/usr/bin/env python3
"""Capture actual ATLAS UI against isolated synthetic data. Never use a live host."""
import os, sys, json, math, random, secrets, sqlite3, tempfile, threading, time
from pathlib import Path
from datetime import datetime, timezone, timedelta
from http.server import ThreadingHTTPServer
from playwright.sync_api import sync_playwright

source=Path(sys.argv[1]).resolve()
out=Path(sys.argv[2]).resolve()
out.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(source))
with tempfile.TemporaryDirectory(prefix="atlas-doc-demo-") as tmp:
    p=Path(tmp)
    # Bind an ephemeral local port first; no public listeners.
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1",0)); port=s.getsockname()[1]
    origin=f"http://127.0.0.1:{port}"
    os.environ.update(CC_TEST_MODE="1",CC_PROXY="0",CC_BIND="127.0.0.1",CC_PORT=str(port),CC_ORIGIN=origin,CC_DB=str(p/"users.db"),CC_SNAPSHOT=str(p/"latest.json"),CC_MFA_KEY=str(p/"mfa.key"),CC_AUTH_SOCKET=str(p/"unused-auth.sock"),CC_BROKER_SOCKET=str(p/"unused-broker.sock"),CC_BROWSER_SOCKET=str(p/"unused-browser.sock"))
    (p/"mfa.key").write_bytes(os.urandom(32))
    import server, broker
    server.init()
    password=secrets.token_urlsafe(24)
    server.useradd("demo-admin",password,"admin")
    broker.MARKET_DB=p/"market.db"
    rng=random.Random(310)
    today=datetime.now(timezone.utc)
    stamp=today.isoformat(timespec="seconds")
    end=today.replace(hour=0,minute=0,second=0,microsecond=0)
    dates=[end-timedelta(days=i) for i in reversed(range(260))]
    symbols={}; ranking=[]; histories={}
    with sqlite3.connect(broker.MARKET_DB) as c:
        c.execute("CREATE TABLE daily_candles(isin TEXT,candle_time INTEGER,adjusted INTEGER,open REAL,high REAL,low REAL,close REAL,volume REAL)")
        for n in range(1,65):
            key=f"DEMO{n:08d}"
            symbol=f"نمونه {n:02d}"
            group="EQUITY" if n<=48 else "FUND"
            price=1800+n*71; closes=[]; rows=[]
            for j,dt in enumerate(dates):
                o=price*(1+rng.uniform(-.014,.014))
                drift=.0028 if n%4<2 else -.0019
                cl=max(100,o*(1+drift+rng.uniform(-.031,.031)+.008*math.sin(j/9+n)))
                h=max(o,cl)*(1+rng.uniform(.003,.018)); l=min(o,cl)*(1-rng.uniform(.003,.018))
                rows.append((key,int(dt.timestamp()),1,round(o,2),round(h,2),round(l,2),round(cl,2),rng.randint(300000,9000000)))
                closes.append(round(cl,2)); price=cl
            c.executemany("INSERT INTO daily_candles VALUES(?,?,?,?,?,?,?,?)",rows)
            windows={}
            for w in ["1","3","5","10","30","90","240","all"]:
                count=259 if w=="all" else int(w)
                cs=closes[-count-1:]
                rets=[b/a-1 for a,b in zip(cs,cs[1:])]
                pos=sum(x>0 for x in rets); neg=sum(x<0 for x in rets)
                peak=cs[0]; dd=0
                for val in cs: peak=max(peak,val); dd=min(dd,(val/peak-1)*100)
                loss=-sum(x for x in rets if x<0)
                windows[w]={"status":"VALID","observations":count,"required_returns":count,"cumulative_return_percent":round((cs[-1]/cs[0]-1)*100,2),"positive_days":pos,"negative_days":neg,"flat_days":count-pos-neg,"positive_percent":round(pos/count*100,2),"maximum_drawdown_percent":round(dd,2),"daily_profit_factor":round(sum(x for x in rets if x>0)/loss,2) if loss else None}
            rsi=round(45+rng.random()*24,2)
            pe=round(4+rng.random()*13,2)
            symbols[key]={"isin":key,"symbol":symbol,"asset_group":group,"financial_available":True,"financial_cache_fresh":True,"financial_fields":{"eps":round(closes[-1]/pe,2),"pe":pe,"gpe":9.2},"research":{"status":"VALID","candle_count":260,"last_candle_date":end.date().isoformat(),"calculated_at":stamp,"technical_fields":{"indicators.rsi14":rsi,"indicators.last_close":closes[-1]},"return_statistics":{"basis":"ADJUSTED_CLOSE_TO_CLOSE","windows":windows}}}
            ranking.append({"isin":key,"symbol":symbol,"score":round(windows["90"]["positive_percent"],2),"returns_percent":{k:windows[k]["cumulative_return_percent"] for k in ("1","3","30","90")},"rsi14":rsi,"price_irr":closes[-1]})
            histories[key]=closes[-1]
    ranking=sorted(ranking[:48],key=lambda x:-x["score"])[:15]
    for i,x in enumerate(ranking,1):x["rank"]=i
    market={"status":"OK","universe_symbols":80,"history_ready":64,"standard_analyzed":58,"financial_valid":61,"financial_fresh":59,"stored_adjusted_candles":16640,"history_coverage_percent":80,"financial_coverage_percent":76.25}
    health={"status":"OK","local_mcp":{"status":"PASS","tool_count":31},"tunnel":{"ready":True,"live":True},"scanner":{"status":"RUNNING"},"authentication":{"status":"AUTHENTICATED"}}
    snap={"version":"1.31.0","generated_epoch":time.time(),"generated_at":stamp,"status":"OK","sections":{"market":market,"health":health,"research":{"status":"OK","historical_analyzed":64},"fundamental":{"status":"OK","financial_valid":61},"universe":{"status":"OK","summary":{"universe":80}},"quality":{"status":"OK","temporal_validation":{"status":"COMPLETED_EXPLORATORY"}},"diagnostics":{"status":"OK"},"statistical_ranking":{"status":"OK","top50":ranking,"eligible_candidates":len(ranking)}},"symbols":symbols,"operational_trade_levels":{}}
    # Include 16 explicitly unavailable histories in the demonstration universe.
    for n in range(65,81):
        k=f"DEMO{n:08d}";snap["symbols"][k]={"isin":k,"symbol":f"نمونه {n:02d}","asset_group":"EQUITY"}
    (p/"latest.json").write_text(json.dumps(snap,ensure_ascii=False))
    portfolio=[{"symbol":symbols[k]["symbol"],"quantity":q,"market_price":histories[k],"market_value":round(q*histories[k],2),"return_percent":round(rng.uniform(-12,23),2)} for k,q in zip(list(histories)[:6],[8000,5500,7000,3600,2400,1900])]
    val=sum(x["market_value"] for x in portfolio)
    report={"status":"OK","generated_at":stamp,"summary":{"market_value":val,"net_sale_value":val*.995,"unrealized_profit":val*.082,"total_profit":val*.103},"portfolio":portfolio}
    live={"status":"RUNNING","stage":"HISTORY_SCAN","live_progress":{"status":"RUNNING","scan_status":"RUNNING","observed_at":stamp,"universe_symbols":80,"universe_with_history":64,"universe_standard_analyzed":58,"universe_processed":60,"stored_daily_candles":16640,"remaining_without_history":16,"database_size_mb":18.4,"elapsed_seconds":127}}
    # All integration responses below are fixtures; no real IPC, service actions or accounts.
    server.browser_call=lambda cmd: report if cmd=="mofid_report" else live if cmd=="market_status" else {"status":"OK"}
    server.auth_state=lambda:{"status":"AUTHENTICATED"}
    def broker_fixture(d):
        if d.get("action")=="candles":return broker.candles(d["isin"],d["limit"])
        if d.get("action")=="config_inventory":return {"ok":True,"tunnel_secret_keys":[],"credentials":{}}
        return {"ok":False,"status":"DEMO_READ_ONLY"}
    server.broker_request=broker_fixture
    server.units=lambda:[{"Id":u,"LoadState":"loaded","ActiveState":"active" if u.endswith(".timer") or u in ("mofid-browser.service","portfolio-mcp.service","portfolio-tunnel.service","mofid-market.service","portfolio-research.service","portfolio-validation.service") else "inactive","SubState":"waiting" if u.endswith(".timer") else "running" if u in ("mofid-browser.service","portfolio-mcp.service","portfolio-tunnel.service","mofid-market.service","portfolio-research.service","portfolio-validation.service") else "dead","Result":"success","NRestarts":"0","UnitFileState":"enabled","NextElapseUSecRealtime":""} for u in server.UNITS]
    server.local_probe=lambda:{"mcp":{"http":406,"reachable":True},"tunnel":{"http":200,"reachable":True,"live":True,"ready":True,"control_plane_status":"healthy"}}
    server.machine=lambda:{"cpu_count":16,"load_average":[2.4,1.8,1.5],"memory_total_bytes":32*2**30,"memory_available_bytes":21*2**30,"disk_total_bytes":160*2**30,"disk_used_bytes":48*2**30,"disk_free_bytes":112*2**30}
    http=ThreadingHTTPServer(("127.0.0.1",port),server.H)
    threading.Thread(target=http.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True)
            page=browser.new_page(viewport={"width":1600,"height":1080},device_scale_factor=1)
            errors=[];page.on("pageerror",lambda e: errors.append(str(e)))
            page.goto(origin)
            page.locator("#loginform").wait_for()
            def shot(name,full=False):
                page.wait_for_timeout(650)
                # Visible watermark added by capture harness, not a feature of production UI.
                page.evaluate("""() => {let x=document.querySelector('#docs-demo-watermark');if(!x){x=document.createElement('div');x.id='docs-demo-watermark';x.textContent='ATLAS / DEMO • SYNTHETIC DATA';Object.assign(x.style,{position:'fixed',bottom:'12px',left:'12px',zIndex:'99999',background:'#111827',color:'#f8fafc',padding:'8px 12px',border:'1px solid #64748b',borderRadius:'8px',font:'12px Arial'});document.body.append(x)}}""")
                page.screenshot(path=str(out/name),full_page=full,animations="disabled")
                print("SCREENSHOT:",name,flush=True)
            shot("login.png")
            page.locator("input[name=name]").fill("demo-admin")
            page.locator("input[name=password]").fill(password)
            page.locator("#loginform button").click()
            page.locator("#shell").wait_for(state="visible")
            page.locator(".heat-cell").first.wait_for(timeout=20000)
            page.locator("svg .candle").first.wait_for(timeout=20000)
            shot("overview-fa.png",True)
            page.locator("#language").click()
            page.wait_for_function("document.documentElement.dir === 'ltr'")
            page.locator(".heat-cell").first.wait_for()
            page.locator("svg .candle").first.wait_for()
            shot("overview-en.png",True)
            page.locator(".heat-cell").first.click()
            page.locator("svg .candle").first.wait_for()
            shot("symbol-en.png",True)
            page.locator("nav button[data-view=portfolio]").click()
            page.get_by_text("Allocation",exact=True).first.wait_for()
            shot("portfolio-en.png",True)
            page.locator("nav button[data-view=services]").click()
            page.locator(".job-tile").first.wait_for()
            shot("infrastructure-en.png",False)
            page.locator("nav button[data-view=market]").click()
            page.locator("[data-live-scanner] .indeterminate").first.wait_for()
            shot("scanner-en.png",True)
            page.locator("nav button[data-view=overview]").click()
            page.locator("svg .candle").first.wait_for()
            page.locator("#theme").click()
            shot("overview-light-en.png",True)
            browser.close()
            assert not errors,errors
    finally:
        http.shutdown();http.server_close()
print("DEMO_CAPTURE: PASS")
