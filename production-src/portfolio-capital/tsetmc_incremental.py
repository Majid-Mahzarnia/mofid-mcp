#!/usr/bin/env python3
"""ATLAS rolling evidence collection. Existing collector DB/lock, no promotion."""
import datetime as dt
import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import ssl
import stat
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path
import tsetmc_collector as w
import tsetmc_bootstrap as b
import tsetmc_flow_queue as f

VERSION=8
INTERVAL=7*86400
RETRY_INTERVAL=24*3600
MAX_ARCHIVE=4*1024**3
MIN_FREE=4*1024**3
MAX_ATTEMPTS=100000
MAX_NEW_BYTES=32*1024**2
DIR="incremental-v8"
RUNS="atlas_incremental_runs_v8"
DAYS="atlas_incremental_days_v8"
SUCCESS=("CANDIDATES_ONLY","FLOW_AGGREGATE_REVIEW")
HTTP={"HTTP_STOP_"+str(x) for x in w.RECOVERABLE_HTTP}
DATA={"INFO_IDENTITY_REVIEW","EXECUTED_PRICE_GEOMETRY","DUPLICATE_DATE",
      "NO_COMPLETED_TRADES","TRADE_VOLUME_CONFLICT","SINGLE_DAY_REPLAY",
      "FLOW_SINGLE_REPLAY","LATEST_FLOW_MISSING","FLOW_DUPLICATE_DATE",
      "FLOW_AGGREGATE_REVIEW","PRICE_OVERLAP_REVIEW","PRICE_WINDOW_REGRESSION",
      "PRICE_OVERLAP_MISSING","FLOW_INTEGER_PRECISION"}
SCHEMA=f"""
CREATE TABLE IF NOT EXISTS {RUNS} (
 id INTEGER PRIMARY KEY, isin TEXT NOT NULL REFERENCES queue(isin), ins_code TEXT NOT NULL,
 started_at TEXT NOT NULL, ended_at TEXT, status TEXT NOT NULL,
 reason TEXT, request_count INTEGER NOT NULL DEFAULT 0,
 archive_bytes INTEGER NOT NULL DEFAULT 0, receipt_sha256 TEXT,
 latest_date TEXT, new_days INTEGER NOT NULL DEFAULT 0,
 flow_matched_days INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS atlas_incremental_isin_v8 ON {RUNS}(isin,id);
CREATE TABLE IF NOT EXISTS {DAYS} (
 isin TEXT NOT NULL REFERENCES queue(isin), trade_date TEXT NOT NULL,
 price_json TEXT NOT NULL, flow_json TEXT, flow_status TEXT NOT NULL,
 price_sha256 TEXT NOT NULL, run_id INTEGER NOT NULL REFERENCES {RUNS}(id),
 PRIMARY KEY(isin,trade_date)
);
"""

def exists(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(RUNS,)).fetchone() is not None

def init(db):
    db.executescript(SCHEMA)
    w.require(not db.execute(f"SELECT 1 FROM {RUNS} WHERE status='RUNNING' LIMIT 1").fetchone(),"INCREMENTAL_INTERRUPTED_REVIEW")
    page_size=db.execute("PRAGMA page_size").fetchone()[0]
    w.require(db.execute("PRAGMA page_count").fetchone()[0]<=w.MAX_DB//page_size,"INCREMENTAL_DB_BUDGET")
    db.execute("PRAGMA max_page_count="+str(w.MAX_DB//page_size))

def last_runs(db):
    if not exists(db):return {}
    return {r['isin']:r for r in db.execute(f"SELECT a.* FROM {RUNS} a JOIN (SELECT isin,MAX(id) AS last_id FROM {RUNS} GROUP BY isin) b ON a.id=b.last_id")}

def eligible_rows(db,excluded,root):
    import tsetmc_catalog_refresh as refresh
    meta=dict(db.execute("SELECT key,value FROM meta"))
    seq=refresh.proof(root,db,meta)
    discovered={}
    if seq:
        receipt,_,_=w.r.read(root/refresh.DIR/str(seq)/"receipt.json")
        used={x[0] for x in db.execute("SELECT ins_code FROM queue WHERE ins_code IS NOT NULL")}
        for item in receipt["comparison"]["missing_mapping_changes"]:
            code=item["new_code"]
            if item["new_status"]=="BULK_ID_AND_SYMBOL_CANDIDATE" and code is not None and w.c.code(code)==code and code not in used:
                discovered[item["isin"]]=code;used.add(code)
    for original in db.execute("SELECT * FROM queue WHERE status IN ('DAILY_CANDIDATES_ONLY','BLOCKED_SOURCE_REVIEW','MISSING_MAPPING') ORDER BY isin"):
        row=dict(original);i=row['isin']
        if i in excluded:continue
        if row['status']=='BLOCKED_SOURCE_REVIEW' and row['reason'] not in HTTP:continue
        if row['status']=='MISSING_MAPPING':
            if i not in discovered:continue
            row['ins_code']=discovered[i]
        yield row

def targets(db,excluded,now,root):
    last=last_runs(db);out=[]
    for row in eligible_rows(db,excluded,root):
        i=row['isin']
        prev=last.get(i)
        if prev is None:
            # Avoid re-downloading a just-captured initial history.
            baseline=db.execute("SELECT MAX(started_at) FROM requests WHERE isin=?",(i,)).fetchone()[0]
            if baseline:
                end=w.ts(baseline);w.require(end<=now,'INCREMENTAL_CLOCK')
                delay=RETRY_INTERVAL if row['status']=='BLOCKED_SOURCE_REVIEW' else INTERVAL
                if (now-end).total_seconds()<delay:continue
            else:end=dt.datetime.min.replace(tzinfo=dt.timezone.utc)
            out.append((end,i,row));continue
        if prev['ins_code']!=row['ins_code'] or prev['status'] in ('SOURCE_REVIEW','RUNNING'):continue
        end=w.ts(prev['ended_at']);w.require(end<=now,'INCREMENTAL_CLOCK')
        delay=RETRY_INTERVAL if prev['status']=='NETWORK_DEFERRED' else INTERVAL
        if prev['status']=='NETWORK_DEFERRED':
            # At most two failed retries in a rolling week, never retry immediately.
            n=db.execute(f"SELECT COUNT(*) FROM {RUNS} WHERE isin=? AND status='NETWORK_DEFERRED' AND ended_at>=?",(i,(now-dt.timedelta(days=7)).isoformat())).fetchone()[0]
            if n>=2:delay=INTERVAL
        if (now-end).total_seconds()>=delay:out.append((end,i,row))
    return [x[2] for x in sorted(out,key=lambda x:(x[0],x[1]))]

def summary(db,excluded,now,root):
    last=last_runs(db);statuses=Counter(x['status'] for x in last.values())
    total=0;days=0;used=0;attempts=0
    if exists(db):
        attempts,used,total=db.execute(f"SELECT COUNT(*),COALESCE(SUM(request_count),0),COALESCE(SUM(archive_bytes),0) FROM {RUNS}").fetchone()
        days=db.execute(f"SELECT COUNT(*) FROM {DAYS}").fetchone()[0]
    eligible=sum(1 for _ in eligible_rows(db,excluded,root))
    recovered=sum(r['status'] in SUCCESS and db.execute("SELECT status FROM queue WHERE isin=?",(i,)).fetchone()[0]=='BLOCKED_SOURCE_REVIEW' for i,r in last.items())
    recovered_missing=sum(r['status'] in SUCCESS and db.execute("SELECT status FROM queue WHERE isin=?",(i,)).fetchone()[0]=='MISSING_MAPPING' for i,r in last.items())
    return {'enabled':True,'status':'RESEARCH_ONLY','interval_days':7,'eligible':eligible,
            'due':len(targets(db,excluded,now,root)),'captured':sum(statuses[k] for k in SUCCESS),
            'flow_review':statuses['FLOW_AGGREGATE_REVIEW'],'source_review':statuses['SOURCE_REVIEW'],
            'network_deferred':statuses['NETWORK_DEFERRED'],'running':statuses['RUNNING'],
            'recovered_initial_http':recovered,'recovered_missing_mapping':recovered_missing,'attempts':attempts,'requests':used,
            'candidate_days':days,'archive_bytes':total,'decision':'NO_TRADE','ranking_eligible':False}

class Client:
    def __init__(self,folder,code):
        self.folder=folder;self.code=code;self.requests=[];self.last=None
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),w.t.NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    def get(self,name,day=None):
        w.require(name in ('identity','daily','adjustments','single','flow-history','flow-day'),'INCREMENTAL_ENDPOINT')
        w.require(len(self.requests)<w.MAX_REQUESTS and name not in {x['name'] for x in self.requests},'INCREMENTAL_REQUEST_BUDGET')
        ep=f.ep(self.code,name,day or '2000-01-01') if name.startswith('flow-') else w.endpoint(self.code,name,day)
        if self.last is not None:time.sleep(max(0,5-(time.monotonic()-self.last)))
        else:time.sleep(5)
        req={'name':name,'endpoint':ep,'started_at':w.stamp(),'status':'IN_FLIGHT'}
        self.requests.append(req)
        # A durable reservation exists before the network call. No automatic replay of interrupted runs.
        w.save_new(self.folder/(name+'.request.json'),w.encoded(req))
        cap=f.f.MAX_BODY if name.startswith('flow-') else w.t.MAX_BODY
        try:
            url=w.t.BASE+ep
            request=urllib.request.Request(url,method='GET',headers={'Accept':'application/json','Accept-Encoding':'identity','User-Agent':'ATLAS-Research-Pilot/1.0'})
            with self.opener.open(request,timeout=25) as response:
                req['http']=response.status
                w.require(response.status==200 and response.geturl()==url,'HTTP_OR_REDIRECT')
                w.require(response.headers.get_content_type() in ('application/json','text/json') and response.headers.get('Content-Encoding','identity').lower()=='identity','CONTENT_TYPE')
                length=response.headers.get('Content-Length')
                if length is not None:w.require(length.isdecimal() and 0<int(length)<=cap,'DECLARED_BODY_LIMIT')
                raw=response.read(cap+1)
            w.require(0<len(raw)<=cap,'BODY_LIMIT')
            obj=json.loads(raw);w.require(isinstance(obj,dict),'RESPONSE_OBJECT')
            compressed=gzip.compress(raw,compresslevel=6,mtime=0)
            w.require(len(compressed)<=cap+65536,'INCREMENTAL_COMPRESSED_LIMIT')
            # Use O_EXCL and sync, preserve the original wire-body hash and size.
            path=self.folder/(name+'.json.gz')
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'wb') as stream:stream.write(compressed);stream.flush();os.fsync(stream.fileno())
            b.fsync_dir(self.folder)
            req.update(status='CAPTURED',sha256=hashlib.sha256(raw).hexdigest(),bytes=len(raw),compressed_sha256=hashlib.sha256(compressed).hexdigest(),compressed_bytes=len(compressed))
            # Verify compressed evidence immediately before accepting candidates.
            with gzip.open(path,'rb') as stream:check=stream.read(cap+1)
            w.require(check==raw,'INCREMENTAL_CAPTURE_REPLAY')
            return obj
        except urllib.error.HTTPError as ex:
            req.update(status='HTTP_STOP',http=ex.code);ex.close();raise ValueError('HTTP_STOP_'+str(ex.code)) from None
        except Exception:
            if req['status']!='CAPTURED':req['status']='SOURCE_REVIEW'
            raise
        finally:
            self.last=time.monotonic()
            w.save_new(self.folder/(name+'.result.json'),w.encoded(req))

def previous_prices(db,i):
    prior={r[0]:tuple(r) for r in db.execute("SELECT trade_date,status,price_first,price_max,price_min,closing_price,last_price,previous_price,volume,trade_count,trade_value FROM daily_candidates WHERE isin=?",(i,))}
    for day,raw in db.execute(f"SELECT trade_date,price_json FROM {DAYS} WHERE isin=?",(i,)):
        prior[day]=tuple(json.loads(raw))
    return prior

def validate_overlap(prior,rows):
    if not prior:return
    overlap=set(prior)&set(rows)
    w.require(overlap,'PRICE_OVERLAP_MISSING')
    w.require(max(rows)>=max(prior),'PRICE_WINDOW_REGRESSION')
    w.require(all(prior[k]==tuple(rows[k]) for k in overlap),'PRICE_OVERLAP_REVIEW')
    # Missing rows within the overlapping returned window cannot silently disappear.
    w.require(all(k in rows for k in prior if min(rows)<=k<=max(rows)),'PRICE_OVERLAP_REVIEW')

def collect(db,root,row,client_type=Client):
    i=row['isin'];code=row['ins_code'];w.require(w.c.isin(i)==i and w.c.code(code)==code,'INCREMENTAL_ID')
    path=root/DIR
    if not os.path.lexists(path):path.mkdir(mode=0o700);b.fsync_dir(root)
    w.r.private_dir(path)
    n,used=db.execute(f"SELECT COUNT(*),COALESCE(SUM(archive_bytes),0) FROM {RUNS}").fetchone()
    w.require(n<MAX_ATTEMPTS and used+MAX_NEW_BYTES<=MAX_ARCHIVE and shutil.disk_usage(root).free>=MIN_FREE+MAX_NEW_BYTES,'INCREMENTAL_STORAGE_BUDGET')
    with db:
        rid=db.execute(f"INSERT INTO {RUNS}(isin,ins_code,started_at,status) VALUES (?,?,?,'RUNNING')",(i,code,w.stamp())).lastrowid
    folder=path/str(rid);folder.mkdir(mode=0o700);b.fsync_dir(path)
    w.save_new(folder/'attempt.json',w.encoded({'schema_version':'capital.tsetmc.incremental-attempt.1','run_id':rid,'isin':i,'ins_code':code,'request_budget':6,'automatic_retry':False,'decision':'NO_TRADE'}))
    client=client_type(folder,code);today=w.now().astimezone(w.t.TEHRAN).date()
    status='SOURCE_REVIEW';why=None;latest=None;new_days=0;matched=0;rows={};flows={};comparisons={};price_pin=None
    try:
        info=client.get('identity');w.require(w.c.confirm(info,dict(row))=='EXACT_INFO_IDENTITY_MATCH','INFO_IDENTITY_REVIEW')
        daily=client.get('daily');price_pin=client.requests[-1]['sha256']
        rows,traded,_=w.history(daily,code,today)
        adjustment=w.adjust(client.get('adjustments'),code,today)
        latest=max(traded)
        one=client.get('single',latest)
        w.require(w.row_record(one.get('closingPriceDaily'),code,today)==traded[latest],'SINGLE_DAY_REPLAY')
        prior=previous_prices(db,i);validate_overlap(prior,rows)
        flow_history=client.get('flow-history');flow_day=client.get('flow-day',latest)
        result=f.evaluate((row,rows,traded,price_pin),[flow_history,flow_day],client.requests[-2:],False)
        flows,_=f.f.history(flow_history,today,min(rows),max(rows),code)
        comparisons={x['date']:x for x in result['daily_comparisons']}
        w.require(w.now().astimezone(w.t.TEHRAN).date()==today,'SESSION_DATE_CHANGED')
        new_days=len(set(rows)-set(prior));matched=result['comparison_counts'].get('EXACT_AGGREGATE_MATCH',0)
        status='CANDIDATES_ONLY' if result['status']=='FLOW_CANDIDATES_ONLY' else 'FLOW_AGGREGATE_REVIEW'
    except w.GeometryReview:
        why='EXECUTED_PRICE_GEOMETRY'
    except Exception as exc:
        why=w.reason(exc)
        if why in HTTP:status='NETWORK_DEFERRED'
        elif why not in DATA:raise
    receipt={'schema_version':'capital.tsetmc.incremental-receipt.1','run_id':rid,'isin':i,'ins_code':code,'status':status,'reason':why,'latest_date':latest,'new_days':new_days,'flow_matched_days':matched,'requests':client.requests,'generated_at':w.stamp(),'decision':'NO_TRADE','ranking_eligible':False,'raw_basis_verified':False,'flow_finality_verified':False}
    pin=w.save_new(folder/'receipt.json',w.encoded(receipt))
    size=0
    for p in folder.iterdir():
        st=p.lstat();w.require(stat.S_ISREG(st.st_mode) and st.st_uid==0 and not st.st_mode&0o077,'INCREMENTAL_ARCHIVE_FILE');size+=st.st_size
    w.require(size<=MAX_NEW_BYTES and used+size<=MAX_ARCHIVE,'INCREMENTAL_ARCHIVE_BUDGET')
    with db:
        if status in SUCCESS:
            # Store only new price days, and recent flow evidence; prior initial and
            # incremental raw captures are immutable. Revisions require review.
            cutoff=(today-dt.timedelta(days=14)).isoformat()
            for day,v in sorted(rows.items()):
                if day in prior and day<cutoff:continue
                comp=comparisons.get(day)
                flow_status=comp['status'] if comp else 'NO_TRADES_OR_FLOW_NOT_COMPARABLE'
                flow_json=w.encoded({'raw':flows.get(day),'comparison':comp}).decode() if day in flows or comp else None
                db.execute(f"INSERT INTO {DAYS} VALUES (?,?,?,?,?,?,?) ON CONFLICT(isin,trade_date) DO UPDATE SET price_json=excluded.price_json,flow_json=excluded.flow_json,flow_status=excluded.flow_status,price_sha256=excluded.price_sha256,run_id=excluded.run_id",(i,day,w.encoded(v).decode(),flow_json,flow_status,price_pin,rid))
        w.require(db.execute(f"UPDATE {RUNS} SET ended_at=?,status=?,reason=?,request_count=?,archive_bytes=?,receipt_sha256=?,latest_date=?,new_days=?,flow_matched_days=? WHERE id=? AND status='RUNNING'",(w.stamp(),status,why,len(client.requests),size,pin,latest,new_days,matched,rid)).rowcount==1,'INCREMENTAL_TRANSITION')
    print('INCREMENTAL_V8:',json.dumps({k:v for k,v in receipt.items() if k!='requests'},ensure_ascii=False),flush=True)
    import collector_run as telemetry
    if status in SUCCESS:telemetry.progress()
    else:telemetry.failure()
    return len(client.requests)

def step(root,db,excluded):
    init(db)
    now=w.now()
    recent=db.execute(f"SELECT status,ended_at FROM {RUNS} ORDER BY id DESC LIMIT 3").fetchall()
    if len(recent)==3 and all(x[0]=='NETWORK_DEFERRED' for x in recent) and (now-w.ts(recent[0][1])).total_seconds()<1800:
        print('INCREMENTAL_WAIT_NETWORK_COOLDOWN',flush=True);return 0
    due=targets(db,excluded,now,root)
    if not due:print('INCREMENTAL_IDLE: NO_DUE_SYMBOL',flush=True);return 0
    return collect(db,root,due[0])
