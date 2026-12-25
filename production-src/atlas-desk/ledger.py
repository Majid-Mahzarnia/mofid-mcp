"""Read-only replay of long positions. Monetary values in IRR until presentation."""
from decimal import Decimal as D, ROUND_CEILING, ROUND_HALF_UP, getcontext
from datetime import datetime, date, timedelta, timezone
from collections import defaultdict, deque
from fractions import Fraction
from zoneinfo import ZoneInfo
import re
IR=ZoneInfo('Asia/Tehran')
getcontext().prec=48
ZERO=D(0)
def check(test, why="INVALID"):
    if not test: raise ValueError(why)
def amount(x):
    check(type(x) in (str,int,D) and re.fullmatch(r'-?\d{1,20}(?:\.\d{1,14})?',str(x)))
    return D(x)
def positive(x):
    check(type(x) is int and 0<x<=10**16)
    return x
def label(x,n=90):
    check(type(x) is str and 0<len(x)<=n and x.isprintable() or
          type(x) is str and 0<len(x)<=n and x.replace('\u200c','').isprintable())
    return x
def instant(s):
    t=datetime.fromisoformat(s)
    check(t.tzinfo is not None)
    return t.astimezone(timezone.utc)
def fresh(s,now,ttl=30):
    try:return 0<=(now-instant(s)).total_seconds()<=ttl
    except (ValueError,TypeError,OverflowError):return False
def toman(r):
    return int((r/10).quantize(D('1'),rounding=ROUND_HALF_UP))
def fee(f,day):
    label(f['source'])
    check(f.get('verified') is True and date.fromisoformat(f['from'])<=day<=date.fromisoformat(f['to']),'FEE')
    b,s=amount(f['buy']),amount(f['sell'])
    check(0<=b<1 and 0<=s<1,'FEE')
    return 1+b,1-s
def thresholds(cost,units,sell,tick):
    positive(tick)
    ratio=Fraction(cost)/(units*Fraction(sell))
    steps=ratio*106/(100*tick)
    goal=D(-(-steps.numerator//steps.denominator)*tick)
    review=ratio*97/100
    return goal,D(review.numerator)/review.denominator
def walk(rows,side,qty):
    positive(qty)
    check(side in ('bid','ask') and isinstance(rows,list) and len(rows)<=100)
    fill=0; value=ZERO; last=None; total=0; cap=None
    for p,v in rows:
        positive(p);positive(v)
        check(last is None or (p>last if side=='ask' else p<last),'BOOK_ORDER')
        last=p; total+=v
        take=min(v,qty-fill)
        if take:cap=p
        value+=D(p)*take;fill+=take
    return dict(depth=total,fillable=fill,vwap=value/fill if fill else None,limit=cap,
                value=value,complete=fill==qty)
def reconcile(feed,now):
    day=now.astimezone(IR).date()
    check(feed['day']==day.isoformat() and feed.get('source') in ('MOFID_TODAY','REPLAY'))
    check(feed['positions_source'] in ('MOFID_OPTIONS','REPLAY') and
          (feed['source']=='REPLAY')==(feed['positions_source']=='REPLAY'))
    observed=instant(feed['asof']);check(observed<=now and observed.astimezone(IR).date()==day)
    book=defaultdict(deque); seen={}; totals=defaultdict(lambda:[ZERO,ZERO,ZERO,0])
    sizes={}; counts=defaultdict(int); events=[]; unmatched=[]; orders=[]; oid={}
    for x in feed['opening']:
        k=label(x['id']);m=positive(x['size']);q=positive(x['quantity']);cost=amount(x['cost'])
        check(cost>0 and sizes.setdefault(k,m)==m)
        book[k].append([q,cost])
    for e in sorted(feed['fills'],key=lambda x:instant(x['time'])):
        uid=label(e['execution']);k=label(e['id']);m=positive(e['size'])
        p=positive(e['price']);q=positive(e['quantity']);t=instant(e['time'])
        check(t<=observed and t.astimezone(IR).date()==day and sizes.setdefault(k,m)==m)
        b,s=fee(e['fee'],day);side=e['side'];order=label(e['order'])
        check(side in ('buy','sell') and oid.setdefault(order,(k,side))==(k,side))
        ident=(k,order,t,m,p,q,side,b,s)
        if uid in seen:
            check(seen[uid]==ident,'EXEC_CONFLICT');continue
        seen[uid]=ident
        counts[order]+=q
        gross=D(p)*q*m; lot=book[k];r=totals[k]
        if side=='buy':
            lot.append([q,gross*b]);r[0]+=gross*b
        else:
            left=q;cost=ZERO
            while left:
                check(lot,'UNMATCHED_SELL')
                n,c=lot[0];take=min(left,n);part=c*take/n
                cost+=part;left-=take
                if n==take:lot.popleft()
                else:lot[0]=[n-take,c-part]
            r[1]+=gross*s;r[2]+=cost;r[3]+=q
        events.append(dict(id=k,execution=uid,order=order,time=e['time'],quantity=q,
                           size=m,price=p,side=side,fee_irr=gross*(b-1 if side=='buy' else 1-s)))
    listed=set()
    for x in feed['orders']:
        o=label(x['order']);n=positive(x['quantity']);q=counts[o]
        check(o not in listed);listed.add(o)
        if q>n or x.get('filled')!=q:unmatched.append('ORDER_LAG:'+o)
        orders.append(dict(order=o,status=label(x['status']),quantity=n,filled=q,
                      fill_state='ZERO' if not q else 'PARTIAL' if q<n else 'FILLED' if q==n else 'CONFLICT'))
    unmatched.extend('ORDER_ABSENT:'+o for o in oid if o not in listed)
    positions=feed['positions'];check(type(positions) is dict)
    rows=[];cost=proceeds=bought=ZERO;conflict=False
    for k in sorted(set(book)|set(positions)):
        label(k);lots=book[k];q=sum(x[0] for x in lots);actual=positions.get(k,0)
        check(type(actual) is int and actual>=0)
        if actual!=q:unmatched.append('POSITION:'+k);conflict=True
        buy,net,used,sold=totals[k];cost+=used;proceeds+=net;bought+=buy
        rows.append(dict(id=k,size=sizes.get(k),quantity=q,broker_quantity=actual,sold=sold,
              remaining_cost=sum((x[1] for x in lots),ZERO),cost=used,net=net,
              realized=net-used,return_pct=100*(net/used-1) if used else None,
              state='CONFLICT' if q!=actual else 'OPEN' if q else 'CLOSED'))
    pnl=proceeds-cost
    return dict(asof=feed['asof'],source=feed['source'],positions=rows,fills=events,orders=orders,
        unmatched=unmatched,conflict=conflict,bought=bought,cost=cost,net=proceeds,realized=pnl,
        cost_toman=toman(cost),net_toman=toman(proceeds),profit_toman=toman(pnl),
        return_pct=100*pnl/cost if cost else None)
def exercise(c,now):
    a,b=c.get('cash'),c.get('physical')
    if not a or not b or not c.get('exit_reference'):return None
    dates=[date.fromisoformat(x) for x in (a,b)]
    check(c['exit_reference'] in ('cash','physical','earliest'))
    d={'cash':dates[0],'physical':dates[1],'earliest':min(dates)}[c['exit_reference']]
    check(max(dates)<=date.fromisoformat(c['expiry']))
    return (d-timedelta(days=2)).isoformat()
def balances(f):
    r={}
    for k in ('buying_power','blocked','withdrawable','settled','committed'):
        r[k]=amount(f[k]) if f.get(k) is not None else None
        check(r[k] is None or r[k]>=0)
    return r
def drafts(items,report,session,account,now,allowed):
    remaining=None
    if session.get('active') and account.get('buying_power') is not None and account.get('committed') is not None:
        remaining=max(ZERO,min(account['buying_power'],D(session['budget'])*10-account['committed']))
    held={r['id']:r for r in report.get('positions',[]) if r['quantity']}
    entries=[];exits=[];today=now.astimezone(IR).date().isoformat()
    for c in sorted(items,key=lambda x:x.get('score') or 0,reverse=True):
        k=c['id'];r={i:c.get(i) for i in ('id','symbol','kind','underlying','expiry','deadline','size','asof','score','reason')}
        r.update(status='BLOCKED',reason='INSUFFICIENT_DATA')
        entries.append(r)
        try:
            m=positive(c['size']);tick=positive(c['tick'])
            b,s=fee(c['fee'],now.astimezone(IR).date())
            check(allowed and fresh(c['asof'],now) and c['verified'] is True,'STALE_OR_UNVERIFIED')
            bids,asks=c['bids'],c['asks']
            walk(bids,'bid',1);walk(asks,'ask',1)
            check(all(p%tick==0 for p,_ in bids+asks),'TICK')
            check(not bids or not asks or bids[0][0]<asks[0][0],'CROSSED')
            if k in held:
                h=held[k];q=h['quantity'];cost=h['remaining_cost'];check(h['size']==m)
                w=walk(bids,'bid',q);g,l=thresholds(cost,q*m,s,tick)
                net=w['value']*m*s-cost if w['complete'] else None
                status='NO_FULL_DEPTH' if net is None else 'REVIEW_PROFIT' if net>=cost*D('.06') else 'REVIEW_RISK' if net<=-cost*D('.03') else 'HOLD'
                if not c.get('deadline'):status='UNKNOWN_EXIT'
                elif c['deadline']<=today:status='REVIEW_EXIT'
                exits.append(dict(id=k,symbol=c['symbol'],quantity=q,cost=cost,bid=bids[0][0] if bids else None,
                    bid_qty=bids[0][1] if bids else 0,depth=w['fillable'],vwap=w['vwap'],target=g,
                    review=l,estimated=net,status=status,deadline=c.get('deadline'),asof=c['asof']))
            check(remaining is not None and remaining>0,'NO_BUDGET')
            check(c['kind'] in ('call','put') and session['market'] in ('all','options'),'MARKET')
            check(c.get('deadline') and c['deadline']>today,'EXIT_WINDOW')
            check(c.get('score',0)>={'low':90,'medium':80,'high':70}[session['risk']] and c.get('passes'),'FILTERS')
            check(asks and bids,'ONE_SIDED')
            check((asks[0][0]-bids[0][0])*100<=asks[0][0]*3,'SPREAD')
            # Reserve at the worst eligible limit, never at the optimistic VWAP.
            n=0;depth=0
            for price,v in asks:
                depth+=v;n=max(n,min(depth,int(remaining//(D(price)*m*b))))
            n=min(n,sum(v for p,v in bids if p*100>=asks[0][0]*97))
            check(n>0,'DEPTH_OR_BUDGET')
            w=walk(asks,'ask',n)
            check(w['limit']*100<=bids[0][0]*103,'SLIPPAGE')
            reserve=D(w['limit'])*m*b*n
            check(reserve<=remaining,'BUDGET')
            remaining-=reserve
            r.update(quantity=n,limit=w['limit'],cost=w['value']*m*b,reserve=reserve,depth=w['depth'],
                     vwap=w['vwap'],status='REVIEW_ONLY',reason=c['reason'])
        except (ValueError,KeyError,TypeError,ArithmeticError,IndexError) as e:
            if isinstance(e,ValueError) and re.fullmatch('[A-Z_]{1,32}',str(e)):r['reason']=str(e)
    for k in held:
        if not any(x['id']==k for x in exits):exits.append(dict(id=k,status='UNVERIFIED',quantity=held[k]['quantity']))
    return entries,exits,remaining

