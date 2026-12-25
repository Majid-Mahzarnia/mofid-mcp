"""Read-only execution reconciliation. No broker actions or network access."""
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR
from datetime import datetime, timezone, timedelta
from collections import defaultdict, deque
from pathlib import Path
import json, os, stat

def dec(x):
    v=D(str(x))
    if not v.is_finite(): raise ValueError('NONFINITE')
    return v

def positive(x):
    v=dec(x)
    if v<=0: raise ValueError('NONPOSITIVE')
    return v

def integer(x):
    v=positive(x)
    if v!=v.to_integral_value(): raise ValueError('NONINTEGER')
    return int(v)

def rate(x):
    v=dec(x)
    if not 0<=v<1: raise ValueError('FEE')
    return v

def cost(p,q,m,f): return positive(p)*integer(q)*integer(m)*(1+rate(f))
def proceeds(p,q,m,f): return positive(p)*integer(q)*integer(m)*(1-rate(f))
def floor_target(p,b,s,tick,target='0.06'):
    tick=positive(tick)
    return (positive(p)*(1+rate(b))*(1+dec(target))/(1-rate(s))/tick).to_integral_value(rounding=ROUND_CEILING)*tick

def timepoint(s):
    t=datetime.fromisoformat(s.replace('Z','+00:00'))
    if t.tzinfo is None: raise ValueError('TIMEZONE_REQUIRED')
    return t

def depth(rows,qty,side,limit=None):
    qty=integer(qty); remaining=qty; total=D(0); worst=None
    levels=sorted([(positive(p),integer(q)) for p,q in rows],reverse=side=='sell')
    if len({p for p,q in levels})!=len(levels): raise ValueError('DUPLICATE_LEVEL')
    for p,q in levels:
        if limit is not None and (p>dec(limit) if side=='buy' else p<dec(limit)): break
        n=min(q,remaining); total+=p*n; remaining-=n; worst=p
        if not remaining: break
    return {'quantity':qty-remaining,'complete':remaining==0,'vwap':total/(qty-remaining) if qty!=remaining else None,'worst':worst}

def entry(book,qty,cap,budget_toman,m,fee,now,max_age=30):
    if not 0<=(now-timepoint(book['time'])).total_seconds()<=max_age: return {'status':'STALE'}
    r=depth(book['asks'],qty,'buy',cap)
    if not r['complete']: return {**r,'status':'INSUFFICIENT_DEPTH'}
    c=cost(cap,qty,m,fee)
    return {**r,'reserved_irr':c,'estimated_cost_irr':cost(r['vwap'],qty,m,fee),'status':'DRAFT_ONLY' if c<=dec(budget_toman)*10 else 'OVER_BUDGET'}

def reconcile(fills,contracts,positions=None,orders=(),session=None):
    seen={}; lots=defaultdict(deque); realized=defaultdict(lambda:D(0)); bought=D(0); sold=D(0); errors=[]; counts=defaultdict(int); executions=[]
    for f in fills:
        k=f['execution_id']
        if not isinstance(k,str) or not k.strip(): raise ValueError('EXECUTION_ID')
        if k in seen and seen[k]!=f: raise ValueError('CONFLICTING_EXECUTION')
        seen[k]=f
    for f in sorted(seen.values(),key=lambda f:(timepoint(f['time']),f['execution_id'])):
        k=f['contract_id']; c=contracts[k]; q=integer(f['quantity']); p=positive(f['price_irr']); m=integer(c['multiplier']); fee=rate(f['fee_rate']); timepoint(f['time'])
        if f['side'] not in ('buy','sell'): raise ValueError('SIDE')
        today=session is None or timepoint(f['time']).astimezone(timezone(timedelta(hours=3,minutes=30))).date().isoformat()==session
        if today: executions.append(f)
        if f.get('order_id'): counts[f['order_id']]+=q
        if f['side']=='buy':
            v=cost(p,q,m,fee); lots[k].append([q,v/q,p]); bought+=v if today else 0
        else:
            if sum(x[0] for x in lots[k])<q: errors.append('UNMATCHED_SELL:'+k); continue
            v=proceeds(p,q,m,fee); sold+=v if today else 0; remaining=q; basis=D(0)
            while remaining:
                lot=lots[k][0]; n=min(remaining,lot[0]); basis+=lot[1]*n; lot[0]-=n; remaining-=n
                if not lot[0]: lots[k].popleft()
            if today: realized[k]+=v-basis
    opened={k:sum(x[0] for x in v) for k,v in lots.items() if v}
    if positions is None: errors.append('POSITIONS_NOT_VERIFIED')
    elif opened!={k:integer(v) for k,v in positions.items() if v}: errors.append('POSITION_MISMATCH')
    order_view=[]
    for o in orders:
        q=integer(o['quantity']); n=counts[o['order_id']]; reported=int(o.get('reported_filled',0)); status=o['status']
        if n>q: errors.append('ORDER_OVERFILL:'+o['order_id'])
        if reported>n: errors.append('MISSING_EXECUTIONS:'+o['order_id'])
        order_view.append({**o,'actual_filled':n,'effective_status':'COMPLETED' if n==q else ('PARTIAL_CANCELLED' if status=='CANCELLED' else 'PARTIAL') if n else status,'order_page_lag':n>reported})
    return {'status':'RECONCILED' if not errors else 'UNCONFIRMED','errors':errors,'executions':executions,'orders':order_view,'open_positions':opened,'open_basis_irr':{k:sum(q*v for q,v,p in lots[k]) for k in opened},'realized_by_contract_irr':dict(realized),'realized_irr':sum(realized.values(),D(0)) if not errors else None,'buy_cost_irr':bought,'sell_proceeds_irr':sold,'withdrawable_irr':None}

def history_stats(prices):
    changes=[(positive(b)/positive(a)-1) for a,b in zip(prices,prices[1:])]; streak=longest=0; rebounds=[]
    for i,r in enumerate(changes):
        if r<0: streak+=1; longest=max(longest,streak)
        else:
            if streak and r>0: rebounds.append(r)
            streak=0
    return {'sessions':len(prices),'return_observations':len(changes),'positive_days':sum(r>0 for r in changes),'longest_red_streak':longest,'current_red_streak':streak,'positive_rebounds':len(rebounds)}

def encode(x):
    if isinstance(x,D): return str(x)
    raise TypeError(type(x).__name__)

def enrich_execution(d,db):
    # No execution-level or dedicated options positions table in the exported schema.
    orders=db.execute('SELECT count(*) FROM account_orders').fetchone()[0]
    options=[a for a in d['assets'] if 'OPTION' in str(a.get('group')).upper() or 'اختیار' in str(a.get('group'))]
    stats=[]
    for a in d['assets']:
        if a.get('group')!='EQUITY' or a.get('symbol')=='زر': continue
        rows=db.execute('SELECT close FROM daily_candles WHERE isin=? AND adjusted=1 AND close>0 ORDER BY candle_time DESC LIMIT 61',(a['isin'],)).fetchall()
        stats.append({'symbol':a['symbol'],'isin':a['isin'],**history_stats([r[0] for r in reversed(rows)])})
    d['execution_review']={'status':'UNCONFIRMED','decision':'NO_TRADE','order_records':orders,'option_universe_observed':len(options),'verified_contracts':0,'verified_execution_count':None,'realized_irr':None,'open_profit_irr':None,'buying_power_irr':None,'allocated_budget_irr':None,'blocked_irr':None,'entry_drafts':[],'exit_drafts':[],'equity_session_stats':stats,'missing':['EXECUTION_IDS_AND_ACTUAL_PRICES','DEDICATED_OPTION_POSITIONS','VERIFIED_CONTRACT_TERMS_AND_DEADLINES','TIMESTAMPED_ORDER_BOOK','DATED_FEE_SOURCE','SESSION_CONTROL','FX_SERIES_AND_NEWS'],'source':'market.db: account_orders, instruments, daily_candles','generated_at':datetime.now(timezone.utc).isoformat()}
    # Previous fixed-budget and quote-only suggestions are not execution-ready.
    if 'unified' in d:
        d['unified']['eligible_count']=0
        for r in d['unified'].get('candidates',[]): r['status']='WAIT'; r.setdefault('failed_gates',[]).append('EXECUTION_DEPTH_UNVERIFIED')
    for p in d.get('positions',[]):
        if p.get('symbol')=='زر': p['asset_policy']='GOLD_FUND_SEPARATE'
