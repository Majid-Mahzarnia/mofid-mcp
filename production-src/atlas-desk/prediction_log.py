"""Offline research ledger. Caller supplies an isolated private SQLite database.
No broker access, no automatic predictions, no operational database writes.
"""
import sqlite3, json, hashlib, re
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from decimal import Decimal


def timestamp(value):
    t = datetime.fromisoformat(value)
    if t.tzinfo is None or t.utcoffset() is None:
        raise ValueError('TIMEZONE_REQUIRED')
    return t.astimezone(timezone.utc).isoformat(timespec='microseconds')


def price(value):
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        raise ValueError('PRICE_TYPE')
    d = Decimal(value)
    if not d.is_finite() or not 0 < d <= Decimal('1e18'):
        raise ValueError('PRICE_RANGE')
    return str(d.normalize())


def token(value):
    if not isinstance(value, str) or not re.fullmatch(r'[\w.:-]{1,128}', value):
        raise ValueError('IDENTIFIER')
    return value


def canonical(row):
    return json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


class PredictionLog:
    def __init__(self, db):
        self.db = db
        with db:
            for table in ('research_predictions', 'research_outcomes'):
                db.execute(f'CREATE TABLE IF NOT EXISTS {table} (id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
                for op in ('UPDATE', 'DELETE'):
                    db.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_{op.lower()} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT, 'APPEND_ONLY'); END")

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def _append(self, table, key, row):
        raw = canonical(row)
        with self.db if not self.db.in_transaction else nullcontext():
            self.db.execute(f'INSERT OR IGNORE INTO {table} VALUES (?,?)', (key, raw))
            existing = self.db.execute(f'SELECT payload FROM {table} WHERE id=?', (key,)).fetchone()
            if existing[0] != raw:
                raise ValueError('CONFLICT')
        return key

    def record(self, *, instrument, model, generated_at, observed_at, horizon, reference, target, stop, now, mode='RESEARCH'):
        g, o, h, n = map(timestamp, (generated_at, observed_at, horizon, now))
        if not o <= g <= n < h or mode not in ('RESEARCH', 'SIMULATION'):
            raise ValueError('TEMPORAL_OR_MODE')
        r, t, s = map(price, (reference, target, stop))
        if not Decimal(s) < Decimal(r) < Decimal(t):
            raise ValueError('LONG_ONLY_LEVELS')
        row = dict(instrument=token(instrument), model=token(model), generated_at=g, observed_at=o,
                   horizon=h, reference=r, target=t, stop=s, mode=mode, unit='IRR')
        key = hashlib.sha256(canonical(row).encode()).hexdigest()
        return self._append('research_predictions', key, row)

    def settle(self, key, *, instrument, observed_at, received_at, closing_price, source, now):
        p = self.db.execute('SELECT payload FROM research_predictions WHERE id=?', (key,)).fetchone()
        if p is None:
            raise ValueError('UNKNOWN_PREDICTION')
        p = json.loads(p[0]); o, r, n = map(timestamp, (observed_at, received_at, now))
        if instrument != p['instrument'] or not p['horizon'] == o <= r <= n:
            raise ValueError('OUTCOME_TIME_OR_INSTRUMENT')
        v = Decimal(price(closing_price)); base = Decimal(p['reference'])
        row = dict(observed_at=o, received_at=r, source=token(source), closing_price=str(v),
                   return_pct=str(100*(v/base-1)), error_irr=str(v-Decimal(p['target'])),
                   target_at_horizon=v>=Decimal(p['target']), stop_at_horizon=v<=Decimal(p['stop']),
                   mode=p['mode'], evidence='CALLER_SUPPLIED_UNVERIFIED', decision='NO_TRADE')
        return self._append('research_outcomes', key, row)

    def summary(self, mode='RESEARCH'):
        if mode not in ('RESEARCH', 'SIMULATION'):
            raise ValueError('MODE')
        rows = [json.loads(r[0]) for r in self.db.execute('SELECT payload FROM research_outcomes')]
        rows = [r for r in rows if r['mode']==mode]
        n = len(rows)
        return dict(n=n, target_rate_pct=100*sum(r['target_at_horizon'] for r in rows)/n if n else None,
                    mae_irr=str(sum(abs(Decimal(r['error_irr'])) for r in rows)/n) if n else None,
                    evidence='UNVERIFIED_RESEARCH_ONLY', decision='NO_TRADE')
