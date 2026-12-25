"""Reconciled long premium cost and hypothetical review reserves, not market value."""
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal as D
from financial_charts import number
from ledger import fresh, IR

def exposure(data, session, now):
    def unknown(reason):return [dict(status='UNKNOWN',reason=reason,basis='LONG_PREMIUM_COST',decision='NO_TRADE')]
    try:
        if data['summary'][0]['feed']!='FRESH' or not fresh(data.get('_position_asof'),now) or data.get('unmatched'):return unknown('POSITION_EVIDENCE')
        opts=data['options']; counts=Counter(o['id'] for o in opts); by={o['id']:o for o in opts}
        groups=defaultdict(lambda:[D(0),D(0)])
        def add(k,v,i):
            o=by[k];u=o['underlying'];e=date.fromisoformat(o['expiry'])
            if counts[k]!=1 or o.get('verified') is not True or not fresh(o.get('asof'),now) or not isinstance(u,str) or not u.strip() or e<now.astimezone(IR).date():raise ValueError()
            for key in [('underlying',u),('expiry',e.isoformat())]:groups[key][i]+=v
        seen=set()
        for p in data['positions']:
            k=p['id'];q=p['quantity']
            if k in seen or type(q) is not int or q<0 or type(p['broker_quantity']) is not int or p['broker_quantity']!=q:raise ValueError()
            seen.add(k)
            if q:
                c=number(p['remaining_cost'])
                if p['state']!='OPEN' or c<=0 or p['size']!=by[k]['size']:raise ValueError()
                add(k,c,0)
        seen=set()
        if session.get('active'):
            for r in data.get('decisions',[]):
                if r['status'] not in ('REVIEW_BUY','REVIEW_INCREASE'):continue
                k=r['id'];v=number(r['reserve'])
                if k in seen or v<=0:raise ValueError()
                seen.add(k);add(k,v,1)
        budget=number(session['budget'])*10 if session.get('active') else None
        if budget is not None and budget<=0:raise ValueError()
        policy=session.get('concentration') if budget is not None else None
        out=[]
        for (dim,key),(held,reserve) in sorted(groups.items()):
            pct=100*(held+reserve)/budget if budget else None
            cap=number(policy[dim+'_pct']) if policy else None
            if cap is not None and not 0<cap<=100:raise ValueError()
            out.append(dict(dimension=dim,symbol=key,held_cost_irr=held,review_reserve_irr=reserve,budget_share_pct=pct,limit_pct=cap,status='ABOVE_LIMIT' if cap is not None and pct>cap else 'WITHIN_LIMIT' if cap is not None else 'NO_LIMIT',basis='LONG_PREMIUM_COST',decision='NO_TRADE'))
        return out or [dict(status='EMPTY',basis='LONG_PREMIUM_COST',decision='NO_TRADE')]
    except (ValueError,KeyError,TypeError,ArithmeticError):return unknown('EXPOSURE_EVIDENCE')
