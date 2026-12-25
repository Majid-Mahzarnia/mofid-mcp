"""Research-only interval evidence; never infers intrabar order or missing coverage."""
from datetime import datetime, timedelta
from decimal import Decimal
from prediction_log import timestamp, price


def evaluate(prediction, bars, interval_seconds, now):
    if type(interval_seconds) is not int or not 1 <= interval_seconds <= 86400:
        raise ValueError('INTERVAL')
    if type(bars) is not list or len(bars)>10000:
        raise ValueError('BARS')
    start, end, current = [datetime.fromisoformat(timestamp(v)) for v in
                           (prediction['generated_at'], prediction['horizon'], now)]
    if not start < end <= current:
        raise ValueError('HORIZON')
    step=timedelta(seconds=interval_seconds)
    target, stop, ref = [Decimal(price(prediction[k])) for k in ('target','stop','reference')]
    if not stop < ref < target:
        raise ValueError('LEVELS')
    cursor=start; first=None; gap=False
    for b in bars:
        if b['instrument'] != prediction['instrument']:
            raise ValueError('INSTRUMENT')
        a,z,r=[datetime.fromisoformat(timestamp(b[k])) for k in ('start','end','received_at')]
        if not start <= a < z <= end or z-a != step or not z <= r <= current or a < cursor:
            raise ValueError('BAR_TIME')
        if a != cursor: gap=True
        cursor=z
        low,high,opening,closing=[Decimal(price(b[k])) for k in ('low','high','open','close')]
        if not low <= min(opening,closing) <= max(opening,closing) <= high:
            raise ValueError('OHLC')
        hit_target=high>=target; hit_stop=low<=stop
        if first is None and (hit_target or hit_stop):
            first='AMBIGUOUS' if hit_target and hit_stop else 'TARGET' if hit_target else 'STOP'
    complete=not gap and cursor==end
    return dict(status=(first or 'NEITHER') if complete else 'INCOMPLETE', coverage_complete=complete,
                evidence='CALLER_SUPPLIED_UNVERIFIED', decision='NO_TRADE')
