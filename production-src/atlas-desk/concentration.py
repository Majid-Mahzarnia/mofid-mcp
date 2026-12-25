"""Optional explicit premium-cost concentration policy; no inferred limits."""
from collections import Counter, defaultdict
from datetime import date
from evidence_fusion import number
from decimal import Decimal

ENTRY=('REVIEW_BUY','REVIEW_INCREASE')
def audit(rows,data,session):
    policy=session.get('concentration')
    if policy is None:return rows
    def reject(r,reason):
        r.update(status='NOT_APPROVED',reason=reason,cost=None,quantity=None,limit=None,reserve=None,confidence='UNKNOWN')
    base=defaultdict(Decimal); expiry=defaultdict(Decimal)
    try:
        budget=number(session['budget'])*10
        a,b=map(number,(policy['underlying_pct'],policy['expiry_pct']))
        if budget<=0 or not 0<a<=100 or not 0<b<=100:raise ValueError()
        opts={o['id']:o for o in data['options']}; counts=Counter(o['id'] for o in data['options'])
        def identity(k):
            o=opts[k]; u=o['underlying']; e=date.fromisoformat(o['expiry']).isoformat()
            if counts[k]!=1 or not isinstance(u,str) or not u or o.get('verified') is not True:raise ValueError()
            return u,e
        seen=set()
        for p in data['positions']:
            k=p['id']; q=number(p['quantity'])
            if k in seen or q<0 or q!=q.to_integral_value():raise ValueError()
            seen.add(k)
            if not q:continue
            if p['state']!='OPEN' or number(p['broker_quantity'])!=q:raise ValueError()
            u,e=identity(k); c=number(p['remaining_cost'])
            if c<=0:raise ValueError()
            base[u]+=c;expiry[e]+=c
    except (ValueError,ArithmeticError,KeyError,TypeError):
        for r in rows:
            if r['status'] in ENTRY:reject(r,'CONCENTRATION_UNKNOWN')
        return rows
    for r in rows:
        if r['status'] not in ENTRY:continue
        try:
            u,e=identity(r['id']); reserve=number(r['reserve'])
            if reserve<=0:raise ValueError()
            room=min(budget*a/100-base[u],budget*b/100-expiry[e])
            r['concentration_room_irr']=max(Decimal(0),room)
            if reserve>room:reject(r,'CONCENTRATION_LIMIT');continue
            base[u]+=reserve;expiry[e]+=reserve
        except (ValueError,ArithmeticError,KeyError,TypeError):reject(r,'CONCENTRATION_UNKNOWN')
    return rows
