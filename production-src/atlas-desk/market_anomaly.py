"""Descriptive daily anomalies, not evidence of manipulation."""
import math
import statistics as st
from datetime import datetime
from ledger import IR

def number(v):
    return type(v) in (int,float) and math.isfinite(v)

def daily_evidence(rows):
    if len(rows)<22:return {'status':'INSUFFICIENT_DATA'}
    a=rows[-22:]
    try:
        days=[datetime.fromtimestamp(r[0],IR).date() for r in a]
        if any(x>=y for x,y in zip(days,days[1:])):raise ValueError()
        p=[r[1] for r in a];v=[r[4] for r in a]
        if not all(number(x) and x>0 for x in p):raise ValueError()
        ret=[y/x-1 for x,y in zip(p,p[1:])];base=ret[:-1];last=ret[-1]
        sd=st.stdev(base);delta=abs(last-st.mean(base));flags=[]
        if delta>3*sd and abs(last)>.01:flags.append('PRICE')
        ratio=None
        if all(number(x) and x>=0 for x in v) and st.median(v[:-1])>0:
            ratio=v[-1]/st.median(v[:-1])
            if ratio>=3:flags.append('VOLUME')
            if abs(last)>.02 and ratio<.5:flags.append('DIVERGENCE')
        return dict(status='OBSERVED',day=days[-1].isoformat(),samples=20,return_pct=100*last,volume_ratio=ratio,flags=flags)
    except (ValueError,TypeError,ArithmeticError,IndexError,OSError):return {'status':'INVALID'}

def report(assets,news,now):
    out=[]
    for a in assets:
        e=a.get('anomaly_evidence',{});status=e.get('status','INSUFFICIENT_DATA');flags=[]
        if status=='OBSERVED':
            try:
                from datetime import date
                age=(now.astimezone(IR).date()-date.fromisoformat(e['day'])).days
                status='HISTORICAL' if 0<age<=5 else 'UNCONFIRMED_SESSION' if age==0 else 'STALE_OR_INVALID'
                if status=='HISTORICAL':flags=e['flags']
            except (ValueError,KeyError,TypeError):status='INVALID'
        micro=a.get('microstructure',{})
        flags=list(flags)+list(micro.get('warnings',[]))
        baseline=micro.get('flow_baseline',{})
        if baseline.get('warning') is True:flags.append('MONEY_FLOW_OUTLIER')
        related=sum(a.get('symbol') in n.get('symbols',[]) for n in news if isinstance(n.get('symbols'),list))
        out.append(dict(id=a['id'],symbol=a['symbol'],status=status,last_day=e.get('day'),samples=e.get('samples'),return_pct=e.get('return_pct'),volume_ratio=e.get('volume_ratio'),warnings=flags,severity='REVIEW' if flags else 'NONE' if status=='HISTORICAL' else 'UNKNOWN',confidence='DESCRIPTIVE_ONLY' if flags else 'UNKNOWN',related_news=related,depth='UNKNOWN',liquidity_mismatch=a.get('historical_liquidity',{}).get('status','UNKNOWN'),historical_liquidity=a.get('historical_liquidity',{}),buyer_power_change=micro.get('buyer_power_change','UNKNOWN'),money_flow_anomaly=micro.get('money_flow_anomaly','UNKNOWN'),microstructure=micro,manipulation='NOT_ESTABLISHED'))
    return out
