"""Descriptive stock research ranking, never a capital or execution draft."""
from collections import Counter
from datetime import date
from ledger import fresh, IR
from evidence_fusion import number

def rank(data,session,now):
    if not session.get('active'):return []
    stocks=[a for a in data.get('market',[]) if a.get('kind')=='stock']
    ids=Counter(a.get('id') for a in stocks); symbols=Counter(a.get('symbol') for a in stocks)
    holdings=Counter(a.get('symbol') for a in data.get('portfolio',[]) if a.get('kind')=='stock' and a.get('quantity'))
    warnings={a.get('id') for a in data.get('anomalies',[]) if a.get('warnings')}
    out=[]
    for a in stocks:
        ident=a.get('id');sym=a.get('symbol')
        r=dict(id=ident,symbol=sym,kind='stock',decision='NO_TRADE',status='INSUFFICIENT_DATA',reason='EVIDENCE_UNKNOWN',asof=a.get('asof'),rank=None,held='UNKNOWN',cost=None,quantity=None,limit=None)
        try:
            if not ident or not sym or ids[ident]!=1 or symbols[sym]!=1:raise ValueError()
            if data['summary'][0].get('market_status')!='FRESH' or not fresh(a.get('asof'),now,120):raise ValueError()
            if not 0<=(now.astimezone(IR).date()-date.fromisoformat(a['last_day'])).days<=5 or a['sessions']<60:raise ValueError()
            if a.get('flow_state')!='VALID' or not fresh(a.get('flow_at'),now,180):raise ValueError()
            m,p,f=map(number,(a['mom20'],a['power'],a['flow']))
            if p<=0:raise ValueError()
            r.update(momentum20=m,buyer_power=p,net_flow_irr=f,held='REPORTED_HELD' if holdings[sym]==1 else 'UNKNOWN')
            if ident in warnings or a.get('warnings'):r.update(status='REVIEW_RISK',reason='ANOMALY_REVIEW')
            elif m>0 and p>1 and f>0:r.update(status='RESEARCH_ONLY',reason='ALIGNED_TREND_AND_FLOW')
            else:r.update(status='NOT_APPROVED',reason='TREND_FLOW_NOT_ALIGNED')
        except (ValueError,TypeError,KeyError,ArithmeticError):pass
        out.append(r)
    eligible=sorted((r for r in out if r['status']=='RESEARCH_ONLY'),key=lambda r:(-r['momentum20'],-r['buyer_power'],r['id']))
    for i,r in enumerate(eligible,1):r['rank']=i
    return eligible+[r for r in out if r['status']!='RESEARCH_ONLY']
