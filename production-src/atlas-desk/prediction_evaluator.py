"""Read-only explicit interval evidence adapter; no inference from daily candles."""
import json, sqlite3
from contextlib import closing
from pathlib import Path
from prediction_log import timestamp, price
from prediction_integration import private_log
from prediction_path import evaluate


def collect(path, directory, now):
    at=timestamp(now.isoformat()); outcomes=[]; paths=[]
    with private_log(directory) as log:
        pending=log.db.execute('SELECT id,payload FROM research_predictions WHERE id NOT IN (SELECT id FROM research_outcomes) ORDER BY id').fetchall()
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        db.execute('PRAGMA query_only=ON'); db.execute('BEGIN')
        for key,raw in pending:
            p=json.loads(raw)
            if p['horizon']>at: continue
            rows=db.execute('SELECT start,end,received_at,open,high,low,close,interval_seconds FROM prediction_bars WHERE instrument=? AND start>=? AND end<=? ORDER BY start LIMIT 10001',(p['instrument'],p['generated_at'],p['horizon'])).fetchall()
            if not rows or len(rows)>10000: continue
            step=rows[0][-1]
            if any(r[-1]!=step for r in rows): continue
            bars=[dict(zip(('start','end','received_at','open','high','low','close'),r[:-1]),instrument=p['instrument']) for r in rows]
            try:
                if any(timestamp(b[k])!=b[k] for b in bars for k in ('start','end','received_at')): continue
                result=evaluate(p,bars,step,at)
                if not result['coverage_complete']: continue
                last=bars[-1]; price(last['close'])
            except (ValueError,TypeError,ArithmeticError,KeyError): continue
            paths.append(dict(key=key,bars=bars,interval_seconds=step))
            outcomes.append(dict(key=key,instrument=p['instrument'],observed_at=last['end'],received_at=last['received_at'],closing_price=last['close'],source='explicit-interval-unverified'))
            if len(paths)>=100: break
    return dict(paths=paths,outcomes=outcomes)
