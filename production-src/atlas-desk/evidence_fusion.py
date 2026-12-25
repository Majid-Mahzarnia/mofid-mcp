"""Conservative evidence and reservation audit; never creates or enlarges a draft."""
from decimal import Decimal
from collections import Counter
from ledger import fresh

def number(v):
    if isinstance(v,bool): raise ValueError('boolean')
    d=Decimal(str(v))
    if not d.is_finite(): raise ValueError('nonfinite')
    return d

def apply(rows,data,session,now):
    assets={a['id']:a for a in data.get('market',[]) if 'id' in a}
    options={a['id']:a for a in data.get('options',[]) if 'id' in a}
    credit=data.get('credit',[])
    cap=None
    try:
        c=credit[0]
        b,p,k=map(number,(session['budget'],c['buying_power'],c['committed']))
        if min(b,p,k)<0 or c['status']!='FRESH':raise ValueError()
        cap=max(Decimal(0),min(p,b*10-k))
    except (ValueError,ArithmeticError,KeyError,IndexError,TypeError):pass
    remaining=cap
    counts=Counter(r['id'] for r in rows)
    for r in rows:
        ident=r['id']; opt=options.get(ident,{}); base=assets.get(opt.get('underlying',ident),{})
        evidence={'technical':'UNKNOWN','flow':'UNKNOWN','fundamental':'UNKNOWN','history':'UNKNOWN','news':'UNKNOWN','sensitivity':'UNKNOWN'}
        try:
            if fresh(base.get('asof'),now,120) and base.get('sessions',0)>=60:
                m=number(base['mom20']); evidence['technical']='POSITIVE' if m>0 else 'NEGATIVE' if m<0 else 'NEUTRAL'
            if base.get('flow_state')=='VALID' and fresh(base.get('flow_at'),now,180):
                evidence['flow']='OBSERVED'
        except (ValueError,ArithmeticError,KeyError,TypeError):pass
        # Conditional scenarios and aggregate prediction outcomes are not directional votes.
        if any(x.get('id')==base.get('id') and x.get('status')=='CONDITIONAL' for x in data.get('fundamental',[])):evidence['fundamental']='CONDITIONAL_ONLY'
        r.update(evidence=evidence,allocation_unit='IRR',allocation_cap=cap,allocation_remaining=remaining)
        if r['status'] not in ('REVIEW_BUY','REVIEW_INCREASE'):continue
        reason=None
        try:
            reserve,cost,q,limit=map(number,(r['reserve'],r['cost'],r['quantity'],r['limit']))
            if counts[ident]!=1 or min(reserve,cost,q,limit)<=0 or q!=q.to_integral_value() or cost>reserve:raise ValueError()
            if not fresh(r.get('asof'),now,30):reason='STALE_DRAFT'
            elif data['summary'][0].get('market_evidence_gate')!='VERIFIED':reason='UNVERIFIED_DEPTH'
            elif evidence['technical']=='UNKNOWN':reason='TECHNICAL_UNKNOWN'
            elif (opt.get('kind')=='call' and evidence['technical']=='NEGATIVE') or (opt.get('kind')=='put' and evidence['technical']=='POSITIVE'):reason='DIRECTION_CONFLICT'
            elif remaining is None or reserve>remaining:reason='CAPITAL_UNAVAILABLE'
            else:remaining-=reserve
        except (ValueError,ArithmeticError,KeyError,TypeError):reason='INVALID_RESERVATION'
        if reason:r.update(status='NOT_APPROVED',reason=reason,cost=None,quantity=None,limit=None,reserve=None,confidence='UNKNOWN')
        r['allocation_remaining']=remaining
    return rows
