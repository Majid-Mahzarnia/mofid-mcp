"""Opt-in simulation producer using the existing market schema, never broker APIs."""
import json, sqlite3, time
from contextlib import closing
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from pathlib import Path
from prediction_log import timestamp, price
from prediction_integration import private_log
from prediction_automation import cycle
from research import metrics, classify
MODEL='atlas-ma20-simulation-v1'

def batch_from_market(path, directory, now, *, confirmed_irr=False):
    if confirmed_irr is not True: raise ValueError('PRICE_UNIT_UNVERIFIED')
    now=now.astimezone(timezone.utc); at=timestamp(now.isoformat()); start=time.monotonic()
    result={'predictions':[], 'outcomes':[]}
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        db.execute('PRAGMA query_only=ON'); db.execute('BEGIN')
        db.set_progress_handler(lambda:int(time.monotonic()-start>20),10000)
        with private_log(directory) as log:
            existing=log.db.execute('SELECT id,payload FROM research_predictions').fetchall()
        seen=set()
        for key,raw in existing:
            p=json.loads(raw)
            if p['model']!=MODEL or p['mode']!='SIMULATION': continue
            seen.add((p['instrument'],p['observed_at']))
            # Snapshot timestamps are not proven execution or candle-close timestamps.
            # No automatic settlement from an approximate or unverified observation.
        for isin,symbol,group in db.execute('SELECT isin,symbol,asset_group FROM instruments ORDER BY isin LIMIT 10000'):
            if classify(symbol,group)!='stock': continue
            snap=db.execute('SELECT snapshot_time,last_price FROM market_snapshots WHERE isin=? ORDER BY snapshot_time DESC LIMIT 1',(isin,)).fetchone()
            if not snap: continue
            try:
                observed=timestamp(snap[0]); age=(now-datetime.fromisoformat(observed)).total_seconds()
                if not 0<=age<=180 or (isin,observed) in seen: continue
                ref=Decimal(price(str(snap[1])))
                rows=db.execute('SELECT candle_time,close,high,low,volume,imported_at FROM daily_candles WHERE isin=? AND adjusted=1 ORDER BY candle_time DESC LIMIT 181',(isin,)).fetchall()[::-1]
                if len(rows)<60 or any(timestamp(r[5])>at or datetime.fromtimestamp(r[0],timezone.utc).date()>=now.date() for r in rows): continue
                if len({r[0] for r in rows})!=len(rows): continue
                m=metrics([r[:5] for r in rows])
                if not m.get('mom20',0)>0 or m.get('warnings'): continue
                result['predictions'].append(dict(instrument=isin,model=MODEL,generated_at=at,observed_at=observed,horizon=timestamp((now+timedelta(days=7)).isoformat()),reference=str(ref),target=str(ref*Decimal('1.06')),stop=str(ref*Decimal('.97')),mode='SIMULATION'))
                if len(result['predictions'])>=100: break
            except (ValueError,TypeError,ArithmeticError,OverflowError): continue
    return result

def run(path,directory,clock=lambda:datetime.now(timezone.utc),*,confirmed_irr=False,evidence=None):
    now=clock()
    def batch():
        result=batch_from_market(path,directory,now,confirmed_irr=confirmed_irr)
        if evidence is not None:
            from prediction_evaluator import collect
            result.update(collect(evidence,directory,now))
        return result
    return cycle(directory,batch,lambda:now)

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(); p.add_argument('market'); p.add_argument('directory'); p.add_argument('--confirmed-irr',action='store_true'); p.add_argument('--evidence'); a=p.parse_args()
    run(a.market,a.directory,confirmed_irr=a.confirmed_irr,evidence=a.evidence)
