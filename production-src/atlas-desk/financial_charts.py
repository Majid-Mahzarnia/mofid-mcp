"""Descriptive charts; never execution prices or account equity."""
from decimal import Decimal as D
from collections import defaultdict, Counter
from ledger import fee, fresh, IR

def number(v):
    if isinstance(v,bool) or v is None: raise ValueError('NUMBER')
    n=D(str(v))
    if not n.is_finite(): raise ValueError('NUMBER')
    return n

def scenarios(contract, positions, state, now):
    if state!='FRESH' or contract.get('verified') is not True or not fresh(contract.get('asof'),now): return []
    try:
        matches=[p for p in positions if p['id']==contract['id']]
        if len(matches)!=1:return []
        p=matches[0]; q=p['quantity']; size=contract['size']
        if type(q) is not int or q<=0 or type(size) is not int or size<=0 or p['size']!=size or p['broker_quantity']!=q or p['state']!='OPEN':return []
        cost=number(p['remaining_cost']); _,sell=fee(contract['fee'],now.astimezone(IR).date())
        if cost<=0:return []
        out=[]
        for x in contract.get('scenarios',[]):
            premium=number(x['premium'])
            if premium<0:return []
            out.append(dict(x,net_pnl_irr=premium*q*size*sell-cost, basis='THEORETICAL_CURRENT_FEE'))
        return out
    except (ValueError,KeyError,TypeError,ArithmeticError):return []

def allocation(portfolio, market):
    if not portfolio:return []
    try:
        if len({p['symbol'] for p in portfolio})!=len(portfolio) or len({p['asof'] for p in portfolio})!=1 or not portfolio[0]['asof']:return []
        groups=defaultdict(D); counts=Counter(x.get('symbol') for x in market); by={x.get('symbol'):x for x in market}
        total=D(0)
        for p in portfolio:
            v=number(p['value'])
            if v<0:return []
            total+=v
            sector=by.get(p['symbol'],{}).get('sector') if counts[p['symbol']]==1 else None
            for dimension,key in [('asset',p['symbol']),('kind',p.get('kind') or 'UNKNOWN'),('sector',sector or 'UNKNOWN')]:groups[dimension,key]+=v
        if total<=0:return []
        return [dict(dimension=d,symbol=k,value=v,share_pct=100*v/total,asof=portfolio[0]['asof'],basis='REPORTED_PORTFOLIO_ONLY') for (d,k),v in sorted(groups.items())]
    except (ValueError,KeyError,TypeError,ArithmeticError):return []

def realized_series(history):
    try:
        daily=defaultdict(D)
        for r in history:
            day=r['exit']
            if not isinstance(day,str) or not __import__('re').fullmatch(r'\d{4}[-/]\d{2}[-/]\d{2}',day):return []
            daily[day]+=number(r['profit'])
        if len({d[4] for d in daily})>1:return []
        net=peak=D(0);out=[]
        for day,p in sorted(daily.items()):
            net+=p;peak=max(peak,net)
            out.append(dict(day=day,profit=p,cumulative=net,drawdown_irr=net-peak,basis='RESEARCH_CLOSED_TRADES_ONLY'))
        return out
    except (ValueError,KeyError,TypeError,ArithmeticError):return []
