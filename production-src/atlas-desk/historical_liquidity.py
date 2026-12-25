"""Research-only matched-session turnover and comparable depth evidence."""
from decimal import Decimal
from statistics import median
from liquidity import num,stamp,book_metrics
from ledger import IR

def turnover(rows,now):
    out={'status':'UNKNOWN','reason':'INSUFFICIENT_OR_UNVERIFIED_DATA'}
    try:
        parsed=[];seen=set()
        for ts,day,value,price in rows:
            t=stamp(ts);d=t.astimezone(IR).date().isoformat()
            if t>now or day!=d or t in seen:return out
            seen.add(t);v,p=num(value),num(price)
            if v<=0 or p<=0:return out
            parsed.append((t,d,v,p))
        if not parsed:return out
        parsed.sort(reverse=True);t,d,v,p=parsed[0]
        if (now-t).total_seconds()>180:return out
        local=lambda x:x.astimezone(IR).hour*3600+x.astimezone(IR).minute*60+x.astimezone(IR).second
        base={}
        for s,day,val,price in parsed[1:]:
            if day<d and abs(local(s)-local(t))<=60:base.setdefault(day,(val,price))
        if len(base)<20:return out
        vals=list(base.values())[:20];m=median(x[0] for x in vals);ratio=v/m
        # Same-clock snapshot return, not daily close return or Amihud.
        change=p/vals[0][1]-1
        return dict(status='DESCRIPTIVE_UNVERIFIED',samples=20,turnover_ratio=str(ratio),price_change_pct=str(100*change),warning=ratio<Decimal('.5') and abs(change)>Decimal('.02'),amihud='UNKNOWN',reason='SNAPSHOT_VALUE_NOT_VERIFIED_DAILY_TURNOVER')
    except (ValueError,TypeError,ArithmeticError,AttributeError):return out

def read(db,key,now):
    # last_trade_date must match the local snapshot date exactly; no guessed format.
    rows=db.execute('SELECT snapshot_time,last_trade_date,trade_value,last_price FROM market_snapshots WHERE isin=? ORDER BY snapshot_time DESC LIMIT 1000',(key,)).fetchall()
    return turnover(rows,now)

def depth_change(previous,current,now):
    out={'status':'UNKNOWN'}
    try:
        if not previous or not current or not current.get('id') or previous.get('id')!=current['id']:return out
        t=stamp(current['asof']);s=stamp(previous['asof']);gap=(t-s).total_seconds()
        if not 30<=gap<=300 or t.astimezone(IR).date()!=s.astimezone(IR).date():return out
        if book_metrics(current,now)['status']!='UNVERIFIED' or book_metrics(previous,s)['status']!='UNVERIFIED':return out
        n=min(len(b[k]) for b in (previous,current) for k in ('bids','asks'))
        old=sum(num(r['quantity']) for k in ('bids','asks') for r in previous[k][:n]);new=sum(num(r['quantity']) for k in ('bids','asks') for r in current[k][:n]);ratio=new/old
        return dict(status='DESCRIPTIVE_UNVERIFIED',levels=n,seconds=gap,depth_ratio=str(ratio),warning=ratio<Decimal('.5'),manipulation='NOT_ESTABLISHED')
    except (ValueError,TypeError,KeyError,ArithmeticError,AttributeError):return out
