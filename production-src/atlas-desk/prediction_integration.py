"""Development-only research batch adapter; no broker or operational DB access."""
import os, stat, sqlite3, json
from pathlib import Path
from datetime import datetime, timezone
from contextlib import contextmanager
from prediction_log import PredictionLog, timestamp, price
from prediction_path import evaluate

@contextmanager
def private_log(directory):
    p=Path(directory)
    m=p.lstat()
    if not stat.S_ISDIR(m.st_mode) or m.st_uid!=os.getuid() or m.st_mode&0o077:
        raise ValueError('PRIVATE_DIRECTORY_REQUIRED')
    path=p/'prediction-research.sqlite3'
    fd=os.open(path,os.O_CREAT|os.O_NOFOLLOW|os.O_RDWR|os.O_NONBLOCK,0o600)
    try:
        m=os.fstat(fd)
        if not stat.S_ISREG(m.st_mode) or m.st_uid!=os.getuid() or m.st_mode&0o077 or m.st_nlink!=1:
            raise ValueError('PRIVATE_DATABASE_REQUIRED')
    finally: os.close(fd)
    db=sqlite3.connect(path,timeout=10)
    try:
        db.execute('PRAGMA recursive_triggers=ON')
        yield PredictionLog(db)
    finally: db.close()

def run_batch(directory, batch, clock=lambda:datetime.now(timezone.utc)):
    now=timestamp(clock().isoformat())
    if type(batch) is not dict or set(batch)-{'predictions','outcomes','paths'}: raise ValueError('BATCH_SCHEMA')
    for key in ('predictions','outcomes','paths'):
        if type(batch.get(key,[])) is not list or len(batch.get(key,[]))>1000: raise ValueError('BATCH_LIMIT')
    with private_log(directory) as log, log.transaction():
        # Commit the complete batch or roll back all records.
        for row in batch.get('predictions',[]):
            if 'now' in row: raise ValueError('CALLER_CLOCK')
            log.record(**row,now=now)
        log.db.execute('CREATE TABLE IF NOT EXISTS research_paths (id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
        for op in ('UPDATE','DELETE'):
            log.db.execute(f"CREATE TRIGGER IF NOT EXISTS research_paths_{op.lower()} BEFORE {op} ON research_paths BEGIN SELECT RAISE(ABORT, 'APPEND_ONLY'); END")
        for row in batch.get('paths',[]):
            if set(row) != {'key','bars','interval_seconds'}: raise ValueError('PATH_SCHEMA')
            p=log.db.execute('SELECT payload FROM research_predictions WHERE id=?',(row['key'],)).fetchone()
            if p is None: raise ValueError('UNKNOWN_PREDICTION')
            prediction=json.loads(p[0])
            result=evaluate(prediction,row['bars'],row['interval_seconds'],now)
            if not result['coverage_complete']: continue
            from prediction_log import canonical
            import hashlib
            result.update(mode=prediction['mode'], evidence_sha256=hashlib.sha256(canonical(row).encode()).hexdigest())
            log._append('research_paths',row['key'],result)
        for row in batch.get('outcomes',[]):
            if 'now' in row: raise ValueError('CALLER_CLOCK')
            log.settle(**row,now=now)
        paths=[json.loads(r[0]) for r in log.db.execute('SELECT payload FROM research_paths')]
        counts={mode:{state:sum(r['mode']==mode and r['status']==state for r in paths) for state in ('TARGET','STOP','AMBIGUOUS','NEITHER')} for mode in ('RESEARCH','SIMULATION')}
        return dict(path_counts=counts,schema='atlas.prediction-summary.1' ,generated_at=now,decision='NO_TRADE',
                    rows=[dict(log.summary(mode),mode=mode) for mode in ('RESEARCH','SIMULATION')])

def status_rows(feed, now):
    try:
        if feed['schema']!='atlas.prediction-summary.1' or feed['decision']!='NO_TRADE': raise ValueError()
        at=timestamp(feed['generated_at'])
        age=(now-datetime.fromisoformat(at)).total_seconds()
        if not 0<=age<=180: raise ValueError()
        rows=feed['rows']; result=[]
        if type(rows) is not list or len(rows)!=2 or {r['mode'] for r in rows}!={'RESEARCH','SIMULATION'}: raise ValueError()
        for r in rows:
            n=r['n']; rate=r['target_rate_pct']; mae=r['mae_irr']
            if type(n) is not int or n<0 or r['decision']!='NO_TRADE' or r['evidence']!='UNVERIFIED_RESEARCH_ONLY': raise ValueError()
            if n==0:
                if rate is not None or mae is not None: raise ValueError()
            else:
                from decimal import Decimal
                if type(rate) not in (int,float) or not 0<=rate<=100 or not isinstance(mae,str) or not Decimal(mae).is_finite() or Decimal(mae)<0: raise ValueError()
            counts=feed.get('path_counts',{}).get(r['mode'],{})
            if counts and (set(counts)!={'TARGET','STOP','AMBIGUOUS','NEITHER'} or any(type(v) is not int or v<0 for v in counts.values())): raise ValueError()
            result.append(dict(path_counts=counts,mode=r['mode'],n=n,target_rate_pct=rate,mae_irr=mae,asof=at,status='UNVERIFIED_RESEARCH_ONLY',decision='NO_TRADE'))
        return result
    except Exception:
        return [dict(status='UNAVAILABLE',decision='NO_TRADE')]

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('private_directory');parser.add_argument('batch_json')
    args=parser.parse_args()
    with open(args.batch_json,encoding='utf-8') as f: batch=json.load(f)
    print(json.dumps(run_batch(args.private_directory,batch),ensure_ascii=False))
