"""Read-only descriptive comparison of same-session cumulative MOFID observations."""
from datetime import datetime
from decimal import Decimal, InvalidOperation
from ledger import IR

def evaluate(rows, now):
    out=dict(status='UNKNOWN',buyer_power_change='UNKNOWN',money_flow_anomaly='UNKNOWN',depth='UNKNOWN',liquidity_mismatch='UNKNOWN',warnings=[])
    if len(rows)<2:return out
    try:
        parsed=[]
        for ts,day,source,status,buy,sell,power,flow in rows[:2]:
            t=datetime.fromisoformat(ts)
            if t.tzinfo is None or source!='MOFID' or status!='VALID' or day!=t.astimezone(IR).date().isoformat():raise ValueError()
            if not 0<=(now-t).total_seconds():raise ValueError()
            b,s,p,f=map(lambda x:Decimal(str(x)),(buy,sell,power,flow))
            if not all(x.is_finite() for x in (b,s,p,f)) or min(b,s,p)<=0:raise ValueError()
            # Collector display values are rounded; preserve reported ratio.
            parsed.append((t,day,p,f))
        a,b=parsed
        gap=(a[0]-b[0]).total_seconds()
        if a[1]!=b[1] or a[1]!=now.astimezone(IR).date().isoformat() or not 30<=gap<=300 or (now-a[0]).total_seconds()>180:return out
        ratio=a[2]/b[2];delta=a[3]-b[3]
        out.update(status='OBSERVED',asof=a[0].isoformat(),previous_at=b[0].isoformat(),gap_seconds=gap,buyer_power_change=str(ratio),net_flow_delta_irr=str(delta),money_flow_anomaly='INSUFFICIENT_BASELINE',source='MOFID_REPORTED',confidence='DESCRIPTIVE_ONLY')
        if ratio>=2 or ratio<=Decimal('.5'):out['warnings'].append('BUYER_POWER_SHIFT')
        return out
    except (ValueError,TypeError,ArithmeticError,InvalidOperation):return out

def read(db,key,now):
    rows=db.execute('SELECT observed_at,trade_date,source,status,retail_buy_per_capita_irr,retail_sell_per_capita_irr,buyer_power,net_retail_money_irr FROM money_flow_observations WHERE isin=? ORDER BY observed_at DESC,id DESC LIMIT 2',(key,)).fetchall()
    return evaluate(rows,now)
