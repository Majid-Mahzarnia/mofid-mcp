#!/usr/bin/env python3
"""Persistent, bounded TSETMC evidence queue. No production writes or promotion."""
import argparse
from collections import Counter
from contextlib import closing,contextmanager
import datetime as dt
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import ssl
import stat
import time
import urllib.error
import urllib.request
import tsetmc_daily_pilot as t
import tsetmc_catalog_pilot as c
import tsetmc_catalog_replay as r

ROOT=Path("/var/lib/portfolio-capital-audit/tsetmc-collector-v1/state")
REPLAY=Path("/var/lib/portfolio-capital-audit/tsetmc-catalog-replay-hMHGpn/results")
FM=Path("/var/lib/portfolio-capital-audit/tsetmc-daily-pilot-Q6ulzg/results")
SEEDS={
 "IRO1FOLD0001":("46348559193224090",REPLAY/"sample-1.json","6fe049d394ba22176b36297bc4759a71261500a5fdd3b4b96e2cb205994007b4"),
 "IRO1BMLT0001":("778253364357513",REPLAY/"sample-2.json","77e5840fb072e6969269233d0e66474fee14f6e3f7413b4804403a19b63d58af"),
 t.ISIN:(t.CODE,FM/"instrument.json","fa372b3a5c57f797cb8da6e76630a6623350ea9d413741b80948227caabb06e1")}
PILOT=("IRO1FOLD0001","IRO1BMLT0001")
MAX_REQUESTS=6
MAX_TOTAL_REQUESTS=2999
MAX_ARCHIVE=1024**3
MAX_DB=128*1024**2
AGE=48*3600
SCHEMA="""
CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE queue(isin TEXT PRIMARY KEY,symbol TEXT NOT NULL,ins_code TEXT UNIQUE,mapping_status TEXT NOT NULL,status TEXT NOT NULL,
 identity_sha256 TEXT,summary_json TEXT,reason TEXT);
CREATE TABLE requests(id INTEGER PRIMARY KEY,isin TEXT NOT NULL REFERENCES queue(isin),purpose TEXT NOT NULL,endpoint TEXT NOT NULL,
 started_at TEXT NOT NULL,status TEXT NOT NULL,http INTEGER,sha256 TEXT,bytes INTEGER,evidence_file TEXT,reason TEXT,
 UNIQUE(isin,purpose));
CREATE TABLE daily_candidates(isin TEXT NOT NULL REFERENCES queue(isin),trade_date TEXT NOT NULL,status TEXT NOT NULL,
 price_first REAL,price_max REAL,price_min REAL,closing_price REAL,last_price REAL,previous_price REAL,
 volume REAL,trade_count REAL,trade_value REAL,source_sha256 TEXT NOT NULL,PRIMARY KEY(isin,trade_date));
"""
def require(ok,reason):
    if not ok:raise ValueError(reason)
def now():return dt.datetime.now(dt.timezone.utc)
def stamp():return now().isoformat()
def encoded(x):return json.dumps(x,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
def digest(x):return hashlib.sha256(encoded(x)).hexdigest()
def ts(x):
    v=dt.datetime.fromisoformat(x)
    require(v.tzinfo is not None,"TIMESTAMP")
    return v
def reason(exc):
    return str(exc) if type(exc) is ValueError and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc)) else type(exc).__name__
def save_new(path,raw):
    require(0<len(raw)<=t.MAX_BODY,"BODY_LIMIT")
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
    return hashlib.sha256(raw).hexdigest()
def read_raw(path,pin):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno());require(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o077 and 0<s.st_size<=c.MAX_BODY,"ARCHIVE_FILE")
        raw=f.read(c.MAX_BODY+1)
    require(len(raw)<=c.MAX_BODY and hashlib.sha256(raw).hexdigest()==pin,"ARCHIVE_DIGEST")
    return raw
@contextmanager
def locked(root):
    r.private_dir(root)
    fd=os.open(root/"collector.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    try:
        s=os.fstat(fd);require(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o077,"LOCK_FILE")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
    finally:os.close(fd)
def connect(path):
    if path.exists():
        s=path.lstat();require(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o077 and s.st_size<=MAX_DB,"QUEUE_FILE")
    db=sqlite3.connect(path,timeout=5)
    db.row_factory=sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("PRAGMA journal_mode=DELETE")
    db.execute("PRAGMA trusted_schema=OFF")
    return db
def init(root):
    require(not (root/"queue.db").exists() and not (root/"evidence").exists(),"ALREADY_INITIALIZED_OR_REVIEW")
    for folder in (r.SOURCE,REPLAY,FM):
        r.private_dir(folder.parent);r.private_dir(folder)
    m,mh,_=r.read(REPLAY/"tsetmc-catalog-replay.json")
    require(m["schema_version"]=="capital.tsetmc-catalog-replay.1" and m["status"]=="CATALOG_MAPPING_CANDIDATES_ONLY" and m["decision"]=="NO_TRADE" and m["ranking_eligible"] is False and m["raw_basis_verified"] is False,"REPLAY_CONTRACT")
    captured=ts(m["generated_at"]);require(0<=(now()-captured).total_seconds()<=AGE,"CATALOG_AGE")
    require(m["universe_sha256"]==r.UNIVERSE_PIN and m["archive"]["marketwatch_sha256"]==r.PIN,"REPLAY_PINS")
    raw=json.loads(read_raw(r.SOURCE/"marketwatch.json",r.PIN))
    normalized,aliases=r.normalize(raw)
    require(aliases==m["alias_evidence"] and aliases["isin_field"]=="insID" and aliases["symbol_field"]=="lva","ALIAS_CONTRACT")
    universe=c.load_universe(c.DB);require(digest(universe)==r.UNIVERSE_PIN,"UNIVERSE_CHANGED")
    rows,_=c.map_universe(universe,normalized)
    require(rows==m["mapping_rows"] and len(rows)==609,"MAPPING_REPLAY")
    require(Counter(x["status"] for x in rows)=={"BULK_ID_AND_SYMBOL_CANDIDATE":600,"NOT_FOUND":9},"MAPPING_COUNTS")
    seeds={}
    for x in rows:
        if x["isin"] not in SEEDS:continue
        code,path,pin=SEEDS[x["isin"]]
        require(x["ins_code"]==code,"SEED_CODE")
        body=read_raw(path,pin);info=json.loads(body)
        require(c.confirm(info,x)=="EXACT_INFO_IDENTITY_MATCH","SEED_IDENTITY")
        seeds[x["isin"]]=(pin,body)
    require(set(seeds)==set(SEEDS),"SEED_INVENTORY")
    evidence=root/"evidence";evidence.mkdir(mode=0o700)
    for i,(pin,body) in seeds.items():require(save_new(evidence/(i+"-identity-seed.json"),body)==pin,"SEED_COPY")
    with closing(connect(root/"queue.db")) as db:
        db.executescript(SCHEMA)
        with db:
            db.executemany("INSERT INTO meta VALUES (?,?)",[("schema","1"),("catalog_at",captured.isoformat()),("universe_sha256",r.UNIVERSE_PIN),("mapping_sha256",digest(rows)),("replay_sha256",mh),("initialized","1")])
            for x in rows:
                i=x["isin"];status="IDENTITY_READY" if i in seeds else ("PENDING_IDENTITY" if x["ins_code"] else "MISSING_MAPPING")
                db.execute("INSERT INTO queue VALUES (?,?,?,?,?,?,NULL,NULL)",(i,x["symbol"],x["ins_code"],x["status"],status,seeds[i][0] if i in seeds else None))
    print("QUEUE_INITIALIZED: 609; IDENTITY_READY=3; PENDING_IDENTITY=597; MISSING_MAPPING=9",flush=True)
class GeometryReview(ValueError):
    def __init__(self,dates):
        super().__init__("EXECUTED_PRICE_GEOMETRY")
        self.dates=tuple(sorted(dates))
def row_record(obj,code,today):
    require(isinstance(obj,dict) and c.code(obj.get("insCode"))==code,"DAILY_IDENTITY")
    day=t.day(obj.get("dEven"));require(day<=today,"FUTURE_DATE")
    v=[t.number(obj.get(k)) for k in t.PRICE_KEYS]
    o,h,l,close,last,prev,vol,trades,value=v
    if vol==0 or trades==0:
        require(vol==trades==0,"TRADE_VOLUME_CONFLICT");status="NO_TRADES"
    else:
        if not (0<l<=o<=h and l<=last<=h and close>0):raise GeometryReview([day.isoformat()])
        status="TRADED" if l<=close<=h else "TRADED_CLOSING_OUTSIDE_RANGE"
    return day.isoformat(),status,*v
def history(obj,code,today):
    require(isinstance(obj,dict) and isinstance(obj.get("closingPriceDaily"),list),"DAILY_LIST")
    raw=obj["closingPriceDaily"];require(0<len(raw)<=10000,"DAILY_LIMIT")
    all_rows={};seen=set();bad=[]
    for x in raw:
        try:
            v=row_record(x,code,today);date=v[0]
        except GeometryReview as exc:
            date=exc.dates[0];bad.append(date);v=None
        require(date not in seen,"DUPLICATE_DATE");seen.add(date)
        if v is not None:all_rows[date]=v
    if bad:raise GeometryReview(bad)
    cutoff=(today-dt.timedelta(days=190)).isoformat()
    rows={k:v for k,v in all_rows.items() if cutoff<=k<today.isoformat()}
    traded={k:v for k,v in rows.items() if v[1]!="NO_TRADES"}
    require(traded,"NO_COMPLETED_TRADES")
    return rows,traded,len(raw)
def adjust(obj,code,today):
    require(isinstance(obj,dict) and isinstance(obj.get("priceAdjust"),list),"ADJUSTMENT_LIST")
    rows=obj["priceAdjust"];require(len(rows)<=10000,"ADJUSTMENT_LIMIT")
    dates=[]
    for x in rows:
        require(isinstance(x,dict) and c.code(x.get("insCode"))==code,"ADJUSTMENT_IDENTITY")
        date=t.day(x.get("dEven"));require(date<=today,"FUTURE_ADJUSTMENT")
        dates.append(date.isoformat())
    return {"records":len(rows),"unique_dates":len(set(dates)),"corporate_action_completeness_verified":False}
def endpoint(code,purpose,day=None):
    require(c.code(code)==code,"CODE_SCOPE")
    if purpose=="identity":return "Instrument/GetInstrumentInfo/"+code
    if purpose=="daily":return "ClosingPrice/GetClosingPriceDailyList/"+code+"/190"
    if purpose=="adjustments":return "ClosingPrice/GetPriceAdjustList/"+code
    if purpose=="single":
        require(isinstance(day,str) and dt.date.fromisoformat(day).isoformat()==day,"SINGLE_DATE")
        return "ClosingPrice/GetClosingPriceDaily/"+code+"/"+day.replace("-","")
    raise ValueError("ENDPOINT_SCOPE")
def interrupted(db):
    with db:
        n=db.execute("UPDATE queue SET status='BLOCKED_INTERRUPTED',reason='PREVIOUS_RUN_INTERRUPTED' WHERE status='RUNNING'").rowcount
        db.execute("UPDATE requests SET status='BLOCKED_INTERRUPTED',reason='PREVIOUS_RUN_INTERRUPTED' WHERE status='IN_FLIGHT'")
    return n


# ATLAS TSETMC RECOVERY V4

RECOVERABLE_HTTP = {500, 502, 503, 504}

SYMBOL_DATA_REASONS = {
    "SINGLE_DAY_REPLAY": "single",
    "DUPLICATE_DATE": "daily",
    "NO_COMPLETED_TRADES": "daily",
    "TRADE_VOLUME_CONFLICT": "daily",
}

def verify_capture(req, isin, code):
    rid, purpose, ep, started, status, http, pin, size, name, why = req

    require(
        status == "CAPTURED"
        and http == 200
        and why is None
        and isinstance(pin,str)
        and re.fullmatch(r"[a-f0-9]{64}",pin)
        and name == str(rid)+"-"+isin+"-"+purpose+".json"
        and type(size) is int
        and 0<size<=t.MAX_BODY,
        "ISOLATED_CAPTURE_CONTRACT"
    )

    if purpose=="single":
        prefix="ClosingPrice/GetClosingPriceDaily/"+code+"/"
        require(
            ep.startswith(prefix)
            and re.fullmatch(r"[0-9]{8}",ep[len(prefix):]),
            "ISOLATED_SINGLE_ENDPOINT"
        )
        day=dt.datetime.strptime(
            ep[len(prefix):],"%Y%m%d"
        ).date().isoformat()
        require(ep==endpoint(code,purpose,day),
                "ISOLATED_ENDPOINT")
    else:
        require(ep==endpoint(code,purpose),
                "ISOLATED_ENDPOINT")

    raw=read_raw(ROOT/"evidence"/name,pin)

    require(len(raw)==size,"ISOLATED_CAPTURE_SIZE")

    obj=json.loads(raw)
    require(isinstance(obj,dict),"ISOLATED_CAPTURE_OBJECT")

    return obj

def isolated_http_failures(db):
    # Compatibility name retained for bootstrap V2.
    # Includes verified symbol-level data failures.

    accepted=set()

    blocked=db.execute("""
        SELECT isin,symbol,ins_code,status,reason,
               identity_sha256
        FROM queue WHERE status LIKE 'BLOCKED%'
    """).fetchall()

    failures=db.execute("""
        SELECT isin,purpose,status,reason,http
        FROM requests WHERE status!='CAPTURED'
    """).fetchall()

    failed_by_symbol={}

    for req in failures:
        i,purpose,status,why,http=req

        require(
            status=="BLOCKED_SOURCE"
            and http in RECOVERABLE_HTTP
            and why=="HTTP_STOP_"+str(http)
            and purpose in (
                "identity","daily","adjustments","single"
            )
            and i not in failed_by_symbol,
            "REQUEST_REVIEW_REQUIRED"
        )

        failed_by_symbol[i]=req

    for item in blocked:
        i,symbol,code,status,why,identity_pin=item

        require(
            status=="BLOCKED_SOURCE_REVIEW"
            and c.code(code)==code,
            "BLOCKED_QUEUE_REVIEW_REQUIRED"
        )

        require(not db.execute("""
            SELECT 1 FROM daily_candidates
            WHERE isin=? LIMIT 1
        """,(i,)).fetchone(),
            "ISOLATED_SYMBOL_HAS_CANDIDATES")

        if i in failed_by_symbol:
            require(
                why==failed_by_symbol[i][3],
                "HTTP_FAILURE_REASON_MISMATCH"
            )
            accepted.add(i)
            continue

        if why=="INFO_IDENTITY_REVIEW":
            records=db.execute("""
                SELECT id,purpose,endpoint,started_at,
                       status,http,sha256,bytes,
                       evidence_file,reason
                FROM requests
                WHERE isin=? ORDER BY id
            """,(i,)).fetchall()

            require(
                len(records)==1
                and records[0][1]=="identity",
                "IDENTITY_FAILURE_INVENTORY"
            )

            info=verify_capture(records[0],i,code)

            require(
                c.confirm(info,{
                    "isin":i,
                    "symbol":symbol,
                    "ins_code":code
                })!="EXACT_INFO_IDENTITY_MATCH",
                "IDENTITY_FAILURE_REPLAY"
            )

            accepted.add(i)
            continue

        require(
            why in SYMBOL_DATA_REASONS,
            "UNCLASSIFIED_SYMBOL_FAILURE"
        )

        records=db.execute("""
            SELECT id,purpose,endpoint,started_at,
                   status,http,sha256,bytes,
                   evidence_file,reason
            FROM requests
            WHERE isin=? ORDER BY id
        """,(i,)).fetchall()

        captures={}
        request_dates={}

        for req in records:
            purpose=req[1]
            require(purpose not in captures,
                    "ISOLATED_DUPLICATE_PURPOSE")

            captures[purpose]=verify_capture(req,i,code)

            request_dates[purpose]=ts(
                req[3]
            ).astimezone(t.TEHRAN).date()

        expected={"daily"}

        if why=="SINGLE_DAY_REPLAY":
            expected.update({"adjustments","single"})

        if "identity" in captures:
            expected.add("identity")

        require(
            set(captures)==expected,
            "ISOLATED_REQUEST_INVENTORY"
        )

        identity={
            "isin":i,
            "symbol":symbol,
            "ins_code":code
        }

        if "identity" in captures:
            identity_req=next(
                x for x in records if x[1]=="identity"
            )

            require(
                identity_req[6]==identity_pin,
                "ISOLATED_IDENTITY_PIN"
            )

            info=captures["identity"]

        else:
            require(i in SEEDS,"ISOLATED_SEED_MISSING")

            seed_code,_,seed_pin=SEEDS[i]

            require(
                code==seed_code and identity_pin==seed_pin,
                "ISOLATED_SEED_PIN"
            )

            info=json.loads(read_raw(
                ROOT/"evidence"/(i+"-identity-seed.json"),
                seed_pin
            ))

        require(
            c.confirm(info,identity)
            =="EXACT_INFO_IDENTITY_MATCH",
            "ISOLATED_IDENTITY_REPLAY"
        )

        today=request_dates["daily"]

        require(
            len(set(request_dates.values()))==1,
            "ISOLATED_SESSION_DATE"
        )

        replay_reason=None

        try:
            rows,traded,returned=history(
                captures["daily"],code,today
            )

            if why=="SINGLE_DAY_REPLAY":
                adjust(
                    captures["adjustments"],code,today
                )

                latest=max(traded)

                single_req=next(
                    x for x in records if x[1]=="single"
                )

                require(
                    single_req[2]==endpoint(
                        code,"single",latest
                    ),
                    "ISOLATED_SINGLE_DATE"
                )

                require(
                    row_record(
                        captures["single"].get(
                            "closingPriceDaily"
                        ),
                        code,today
                    )==traded[latest],
                    "SINGLE_DAY_REPLAY"
                )

        except Exception as exc:
            replay_reason=reason(exc)

        require(
            replay_reason==why,
            "SYMBOL_FAILURE_REPLAY_MISMATCH"
        )

        accepted.add(i)

    require(
        set(failed_by_symbol)<=accepted,
        "UNACCOUNTED_REQUEST_FAILURE"
    )

    return accepted


def gate(db, *, refresh_only=False):
    require(db.execute("PRAGMA quick_check").fetchone()[0]=="ok","SQLITE_INTEGRITY")
    meta=dict(db.execute("SELECT key,value FROM meta"))
    require(meta.get("schema")=="1" and meta.get("initialized")=="1" and meta.get("universe_sha256")==r.UNIVERSE_PIN,"QUEUE_SCHEMA")
    catalog_age=(now()-ts(meta["catalog_at"])).total_seconds()
    require(catalog_age>=0 and (refresh_only or catalog_age<=AGE),"CATALOG_AGE")
    rows=db.execute("SELECT isin,symbol,ins_code,mapping_status,status FROM queue ORDER BY isin").fetchall()
    require(len(rows)==609,"QUEUE_COUNT")
    original=[{"isin":x[0],"symbol":x[1],"status":x[3],"ins_code":x[2],"verified":False} for x in rows]
    require(digest(original)==meta["mapping_sha256"],"MAPPING_CHANGED")
    require(digest([(x[0],x[1]) for x in rows])==r.UNIVERSE_PIN,"UNIVERSE_CHANGED")
    interrupted(db)
    isolated_http_failures(db)
    for item in db.execute("SELECT isin,reason,summary_json FROM queue WHERE status='QUARANTINED_GEOMETRY'"):
        i,why,raw=item
        summary=json.loads(raw)
        req=db.execute("SELECT status,sha256 FROM requests WHERE isin=? AND purpose='daily'",(i,)).fetchone()
        require(why=="EXECUTED_PRICE_GEOMETRY" and summary["isin"]==i and summary["status"]=="QUARANTINED_GEOMETRY"
            and summary["raw_basis_verified"] is False and summary["ranking_eligible"] is False and summary["automatic_retry"] is False
            and summary["invalid_count"]==len(summary["invalid_dates"])>0
            and req is not None and tuple(req)==("CAPTURED",summary["daily_sha256"])
            and not db.execute("SELECT 1 FROM daily_candidates WHERE isin=? LIMIT 1",(i,)).fetchone(),"QUARANTINE_STATE_REVIEW")
    return meta

def catalog_excluded(db):
    import tsetmc_catalog_refresh as refresh
    meta = dict(db.execute("SELECT key,value FROM meta"))
    seq = refresh.proof(ROOT,db,meta)
    if not seq:
        return set()
    receipt,_,_ = r.read(
        ROOT/refresh.DIR/str(seq)/"receipt.json"
    )
    return {
        x["isin"]
        for x in receipt["comparison"]["mapped_changes"]
    }

class Client:
    def __init__(self,db,root):
        self.db=db;self.root=root;self.used=0
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),t.NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    def get(self,row,purpose,day=None):
        require(self.used<MAX_REQUESTS,"RUN_BUDGET")
        require(self.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0]<MAX_TOTAL_REQUESTS,"TOTAL_BUDGET")
        i=row["isin"];e=endpoint(row["ins_code"],purpose,day)
        last=self.db.execute("SELECT started_at FROM requests ORDER BY id DESC LIMIT 1").fetchone()
        if last:
            elapsed=(now()-ts(last[0])).total_seconds();require(elapsed>=0,"CLOCK_ROLLBACK")
            time.sleep(max(0,5-elapsed))
        used=self.db.execute("SELECT COALESCE(SUM(bytes),0) FROM requests").fetchone()[0]
        require(used+t.MAX_BODY<=MAX_ARCHIVE and shutil.disk_usage(self.root).free>=256*1024**2,"STORAGE_BUDGET")
        with self.db:
            rid=self.db.execute("INSERT INTO requests(isin,purpose,endpoint,started_at,status) VALUES (?,?,?,?,'IN_FLIGHT')",(i,purpose,e,stamp())).lastrowid
        self.used+=1
        status=None
        try:
            url=t.BASE+e
            req=urllib.request.Request(url,method="GET",headers={"Accept":"application/json","Accept-Encoding":"identity","User-Agent":"ATLAS-Research-Pilot/1.0"})
            with self.opener.open(req,timeout=25) as res:
                status=res.status
                require(status==200 and res.geturl()==url,"HTTP_OR_REDIRECT")
                require(res.headers.get_content_type() in ("application/json","text/json") and res.headers.get("Content-Encoding","identity").lower()=="identity","CONTENT_TYPE")
                length=res.headers.get("Content-Length")
                if length is not None:require(length.isdecimal() and 0<int(length)<=t.MAX_BODY,"DECLARED_BODY_LIMIT")
                raw=res.read(t.MAX_BODY+1)
            require(0<len(raw)<=t.MAX_BODY,"BODY_LIMIT")
            obj=json.loads(raw);require(isinstance(obj,dict),"RESPONSE_OBJECT")
            name=str(rid)+"-"+i+"-"+purpose+".json"
            h=save_new(self.root/"evidence"/name,raw)
            with self.db:self.db.execute("UPDATE requests SET status='CAPTURED',http=?,sha256=?,bytes=?,evidence_file=? WHERE id=?",(status,h,len(raw),name,rid))
            print("COLLECTOR_REQUEST:",i,purpose,"HTTP",status,"BYTES",len(raw),flush=True)
            return obj,h
        except Exception as exc:
            if isinstance(exc,urllib.error.HTTPError):
                status=exc.code;exc.close();exc=ValueError("HTTP_STOP_"+str(status))
            with self.db:self.db.execute("UPDATE requests SET status='BLOCKED_SOURCE',http=?,reason=? WHERE id=?",(status,reason(exc),rid))
            raise exc
def quarantine_geometry(db,i,pin,dates):
    require(isinstance(pin,str) and re.fullmatch(r"[a-f0-9]{64}",pin) and dates and len(dates)<=10000 and len(set(dates))==len(dates),"QUARANTINE_EVIDENCE")
    require(all(dt.date.fromisoformat(k).isoformat()==k for k in dates),"QUARANTINE_DATES")
    request=db.execute("SELECT status,sha256 FROM requests WHERE isin=? AND purpose='daily'",(i,)).fetchone()
    require(request is not None and tuple(request)==("CAPTURED",pin),"QUARANTINE_CAPTURE")
    require(not db.execute("SELECT 1 FROM daily_candidates WHERE isin=? LIMIT 1",(i,)).fetchone(),"QUARANTINE_EXISTING_CANDIDATES")
    summary={"isin":i,"status":"QUARANTINED_GEOMETRY","reason":"EXECUTED_PRICE_GEOMETRY",
        "daily_sha256":pin,"invalid_dates":list(dates),"invalid_count":len(dates),
        "raw_basis_verified":False,"ranking_eligible":False,"automatic_retry":False}
    with db:
        require(db.execute("UPDATE queue SET status='QUARANTINED_GEOMETRY',summary_json=?,reason='EXECUTED_PRICE_GEOMETRY' WHERE isin=? AND status IN ('RUNNING','BLOCKED_SOURCE_REVIEW')",(encoded(summary).decode(),i)).rowcount==1,"QUARANTINE_TRANSITION")
    print("SYMBOL_QUARANTINED:",json.dumps(summary,ensure_ascii=False),flush=True)
def collect(db,client,row):
    i=row["isin"];code=row["ins_code"];today=now().astimezone(t.TEHRAN).date()
    with db:
        require(db.execute("UPDATE queue SET status='RUNNING' WHERE isin=? AND status IN ('IDENTITY_READY','PENDING_IDENTITY')",(i,)).rowcount==1,"QUEUE_TRANSITION")
    try:
        if row["status"]=="PENDING_IDENTITY":
            info,pin=client.get(row,"identity")
            require(c.confirm(info,dict(row))=="EXACT_INFO_IDENTITY_MATCH","INFO_IDENTITY_REVIEW")
            with db:db.execute("UPDATE queue SET identity_sha256=? WHERE isin=?",(pin,i))
        else:
            body=read_raw(client.root/"evidence"/(i+"-identity-seed.json"),row["identity_sha256"])
            require(c.confirm(json.loads(body),dict(row))=="EXACT_INFO_IDENTITY_MATCH","SEED_REPLAY")
        obj,pin=client.get(row,"daily")
        try:
            rows,traded,returned=history(obj,code,today)
        except GeometryReview as exc:
            quarantine_geometry(db,i,pin,exc.dates)
            return True
        a,_=client.get(row,"adjustments");a=adjust(a,code,today)
        latest=max(traded)
        one,_=client.get(row,"single",latest)
        require(row_record(one.get("closingPriceDaily"),code,today)==traded[latest],"SINGLE_DAY_REPLAY")
        require(now().astimezone(t.TEHRAN).date()==today,"SESSION_DATE_CHANGED")
        summary={"isin":i,"symbol":row["symbol"],"status":"DAILY_CANDIDATES_ONLY","returned_rows":returned,
            "completed_rows":len(rows),"traded_rows":len(traded),"no_trade_rows":len(rows)-len(traded),
            "first_date":min(rows),"last_date":max(rows),"latest_traded_date":latest,"adjustments":a,
            "single_day_fields_match":True,"raw_basis_verified":False,"ranking_eligible":False}
        with db:
            db.executemany("INSERT INTO daily_candidates VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",[(i,*v,pin) for _,v in sorted(rows.items())])
            db.execute("UPDATE queue SET status='DAILY_CANDIDATES_ONLY',summary_json=? WHERE isin=?",(encoded(summary).decode(),i))
        print("SYMBOL_CAPTURED:",json.dumps(summary,ensure_ascii=False),flush=True)
        return True
    except Exception as exc:
        with db:db.execute("UPDATE queue SET status='BLOCKED_SOURCE_REVIEW',reason=? WHERE isin=?",(reason(exc),i))
        print("SYMBOL_BLOCKED:",i,reason(exc),flush=True)
        return False
def work(root,pilot):
    require((root/"queue.db").exists(),"QUEUE_MISSING");r.private_dir(root/"evidence")
    with closing(connect(root/"queue.db")) as db:
        gate(db);excluded=catalog_excluded(db);client=Client(db,root)
        if pilot:
            targets=[db.execute("SELECT * FROM queue WHERE isin=?",(i,)).fetchone() for i in PILOT]
            require(all(x is not None and x["status"] in ("IDENTITY_READY","DAILY_CANDIDATES_ONLY") for x in targets),"PILOT_QUEUE_REVIEW")
        else:
            targets=db.execute("SELECT * FROM queue WHERE status IN ('IDENTITY_READY','PENDING_IDENTITY') ORDER BY CASE status WHEN 'IDENTITY_READY' THEN 0 ELSE 1 END,isin").fetchall()
            targets=[x for x in targets if x['isin'] not in excluded][:2]
        ok=True
        for row in targets:
            if row["status"]=="DAILY_CANDIDATES_ONLY" or row["isin"] in excluded:continue
            needed=3 if row["status"]=="IDENTITY_READY" else 4
            if client.used+needed>MAX_REQUESTS:break
            if not collect(db,client,row):
                try:
                    isolated = isolated_http_failures(db)
                    require(
                        row["isin"] in isolated,
                        "UNCLASSIFIED_SYMBOL_FAILURE"
                    )
                    print(
                        "SYMBOL_FAILURE_ISOLATED:",
                        row["isin"],
                        flush=True
                    )
                    # End this request cycle.
                    # Never retry the failed symbol automatically.
                    break
                except Exception:
                    ok=False
                    break
        report={"schema_version":"capital.tsetmc-collector-status.1","generated_at":stamp(),"status":"CANDIDATE_COLLECTION_ONLY" if ok else "SOURCE_REVIEW_REQUIRED",
            "queue_counts":dict(db.execute("SELECT status,COUNT(*) FROM queue GROUP BY status")),"request_counts":dict(db.execute("SELECT status,COUNT(*) FROM requests GROUP BY status")),
            "daily_candidate_rows":db.execute("SELECT COUNT(*) FROM daily_candidates").fetchone()[0],"requests_this_run":client.used,"request_budget":MAX_REQUESTS,
            "blocked":[dict(x) for x in db.execute("SELECT isin,symbol,status,reason FROM queue WHERE status LIKE 'BLOCKED%'")],
            "quarantined":[dict(x) for x in db.execute("SELECT isin,symbol,status,reason FROM queue WHERE status='QUARANTINED_GEOMETRY' ORDER BY isin")],
            "missing_mapping":[dict(x) for x in db.execute("SELECT isin,symbol FROM queue WHERE status='MISSING_MAPPING' ORDER BY isin")],
            "decision":"NO_TRADE","ranking_eligible":False,"raw_basis_verified":False,"production_database_writes":0,"daily_raw_imports":0,
            "limitations":["Pinned catalog snapshot; no periodic refresh or automated scheduling.","Candidate records only; no independent raw basis or corporate action completeness verification.","Verified isolated HTTP 5xx and reproducible symbol-level data failures are excluded without automatic retry; unknown failures stop collection. Captured daily geometry defects quarantine the entire symbol without inserting candidates."]}
        out=root/("status-"+str(time.time_ns())+".json");save_new(out,encoded(report))
        print("TSETMC_COLLECTOR:",json.dumps(report,ensure_ascii=False,indent=2),flush=True)
        if pilot:ok=ok and all(db.execute("SELECT status FROM queue WHERE isin=?",(i,)).fetchone()[0]=="DAILY_CANDIDATES_ONLY" for i in PILOT)
        return 0 if ok else 2
def main():
    parser=argparse.ArgumentParser();parser.add_argument("mode",choices=("init","pilot","work"));a=parser.parse_args()
    require(os.geteuid()==0,"ROOT_REQUIRED")
    with locked(ROOT):
        if a.mode=="init":init(ROOT)
        else:raise SystemExit(work(ROOT,a.mode=="pilot"))
if __name__=="__main__":
    try:main()
    except Exception as exc:
        print("COLLECTOR_STOP:",reason(exc),flush=True);raise SystemExit(2)
