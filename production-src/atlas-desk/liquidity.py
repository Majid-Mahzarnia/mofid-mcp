"""Descriptive liquidity evidence; never infers missing order book depth."""
from decimal import Decimal
from datetime import datetime
from statistics import median
from ledger import IR

def num(x):
    if isinstance(x,bool):raise ValueError()
    v=Decimal(str(x))
    if not v.is_finite():raise ValueError()
    return v

def stamp(x):
    t=datetime.fromisoformat(x)
    if t.utcoffset() is None:raise ValueError()
    return t

def book_metrics(book,now):
    out={'status':'UNKNOWN','verified':False}
    try:
        if not book:return out
        if not 0<=(now-stamp(book['asof'])).total_seconds()<=30:return out
        sides=[]
        for side in ('bids','asks'):
            rows=book[side]
            if not isinstance(rows,list) or not 1<=len(rows)<=100:return out
            pairs=[(num(r['price']),num(r['quantity'])) for r in rows]
            if any(p<=0 or q<=0 or q!=q.to_integral_value() for p,q in pairs):return out
            if any(not (a[0]>b[0] if side=='bids' else a[0]<b[0]) for a,b in zip(pairs,pairs[1:])):return out
            sides.append(pairs)
        b,a=sides;bid,ask=b[0][0],a[0][0]
        if ask<=bid:return out
        # Equal number of levels, not total exchange depth.
        n=min(len(b),len(a));bv=sum(q for p,q in b[:n]);av=sum(q for p,q in a[:n])
        return dict(status='UNVERIFIED',verified=False,levels=n,spread_pct=str(200*(ask-bid)/(ask+bid)),imbalance=str((bv-av)/(bv+av)),depth_change='UNKNOWN')
    except (ValueError,TypeError,KeyError,ArithmeticError,AttributeError):return out

def compare_flow(rows,now):
    out={'status':'UNKNOWN'}
    try:
        if len(rows)<21:return out
        parsed=[]
        for ts,day,source,status,flow in rows:
            t=stamp(ts)
            if source!='MOFID' or status!='VALID' or day!=t.astimezone(IR).date().isoformat() or t>now:return out
            parsed.append((t,day,num(flow)))
        t,day,value=parsed[0]
        if not 0<=(now-t).total_seconds()<=180:return out
        # Compare cumulative values at comparable local times, one per day.
        baseline={};seen=set()
        for old,d,v in parsed[1:]:
            if old in seen or old>=t:return out
            seen.add(old)
            if d>=day:continue
            if abs((old.astimezone(IR).hour*3600+old.astimezone(IR).minute*60+old.second)-(t.astimezone(IR).hour*3600+t.astimezone(IR).minute*60+t.second))<=60:
                baseline.setdefault(d,v)
        if len(baseline)<20:return out
        vals=list(baseline.values())[:20];m=median(vals);mad=median(abs(v-m) for v in vals)
        if mad==0:return out
        z=Decimal('.6745')*(value-m)/mad
        return dict(status='DESCRIPTIVE',samples=20,robust_z=str(z),warning=abs(z)>=Decimal('3.5'),source='MOFID_REPORTED')
    except (ValueError,TypeError,ArithmeticError,AttributeError):return out

def read(db,key,now):
    rows=db.execute('SELECT observed_at,trade_date,source,status,net_retail_money_irr FROM money_flow_observations WHERE isin=? ORDER BY observed_at DESC,id DESC LIMIT 10000',(key,)).fetchall()
    return compare_flow(rows,now)
