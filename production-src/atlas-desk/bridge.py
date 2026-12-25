"""Adapter for the installed Session & Replay Bridge. No imports from a writable path."""
from ledger import *
from pathlib import Path
import hashlib, json, os, stat, importlib.util
from email.utils import parsedate_to_datetime
from functools import lru_cache

CORE=Path('/opt/atlas-intelligence')
CONTROL=Path('/etc/atlas-execution')
SNAPSHOT=Path('/var/lib/atlas-intelligence/latest.json')
TERMS=Path('/etc/atlas-intelligence/verified-context.json')

@lru_cache(maxsize=1)
def core_execution():
    expected=json.loads(Path(__file__).with_name('manifest.json').read_text())['opt/atlas-intelligence/execution.py']
    path=CORE/'execution.py'
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as f:
        info=os.fstat(f.fileno())
        check(stat.S_ISREG(info.st_mode) and not info.st_mode&0o022 and info.st_size<=100000)
        raw=f.read(100001)
    check(hashlib.sha256(raw).hexdigest()==expected,'CORE_CHANGED')
    # Use the verified bytes, with no second path lookup.
    import types
    module=types.ModuleType('atlas_installed_execution')
    exec(compile(raw,'execution.py','exec'),module.__dict__)
    return module

def legacy_settings(read,now):
    day=now.astimezone(IR).date().isoformat()
    try:
        x=read(CONTROL/'session.json',0,4000000)
        check(isinstance(x,dict))
        paused=x.get('paused_date')==day
        budget=x.get('budget_toman') if x.get('date')==day else None
        if budget is not None:positive(budget)
        return dict(status='PAUSED' if paused else 'READ_ONLY',paused=paused,budget_toman=budget)
    except FileNotFoundError:return dict(status='ABSENT',paused=False)
    except Exception:return dict(status='INVALID',paused=True)

def replay(x,now,core=None):
    """Match the actual export keys and reconcile all lots, including earlier buys."""
    day=now.astimezone(IR).date().isoformat()
    check(x['source']=='MOFID_READ_ONLY_EXPORT' and x['session']==day)
    at=instant(x['observed_at'])
    check(at<=now and at.astimezone(IR).date().isoformat()==day)
    check(isinstance(x['contracts'],dict) and isinstance(x['positions'],dict))
    check(type(x['fills']) is list and type(x['orders']) is list and len(x['fills'])<=15000)
    engine=core or core_execution()
    # Do not expose raw rows, account identifiers or extra payload fields in responses.
    unique={};contracts={};orders=[];positions={};order_ids=set();mapping={}
    for k,c in x['contracts'].items():
        label(k);contracts[k]={'multiplier':positive(engine.integer(c['multiplier']))}
        if c.get('symbol'):contracts[k]['symbol']=label(c['symbol'])
    for k,q in x['positions'].items():
        check(k in contracts)
        positions[k]=positive(engine.integer(q)) if q!=0 else 0
    for v in x['orders']:
        o=label(v['order_id']);check(o not in order_ids);order_ids.add(o)
        n=positive(engine.integer(v['quantity']));filled=engine.dec(v.get('reported_filled',0))
        check(filled==int(filled) and 0<=filled<=n)
        orders.append(dict(order_id=o,quantity=n,reported_filled=int(filled),status=label(v['status'])))
    for v in x['fills']:
        uid=label(v['execution_id']);k=label(v['contract_id']);t=instant(v['time'])
        check(k in contracts and t<=at and v['side'] in ('buy','sell'))
        price=positive(engine.integer(v['price_irr']))
        qty=positive(engine.integer(v['quantity']))
        fr=amount(str(v['fee_rate']));check(0<=fr<1)
        oid=label(v['order_id']) if v.get('order_id') else None
        if oid:check(mapping.setdefault(oid,(k,v['side']))==(k,v['side']))
        e=dict(execution_id=uid,contract_id=k,time=t.isoformat(),side=v['side'],
               order_id=oid,quantity=qty,price_irr=price,fee_rate=str(fr))
        check(unique.setdefault(uid,e)==e,'EXEC_CONFLICT')
    out=engine.reconcile(list(unique.values()),contracts,positions,orders,day)
    issues=list(out['errors']);mismatch=bool(issues)
    rows=[];sold=defaultdict(int);proceeds=defaultdict(lambda:ZERO);events=[]
    for e in out['executions']:
        k=e['contract_id'];q=e['quantity'];m=contracts[k]['multiplier'];p=e['price_irr']
        gross=D(p)*q*m;fees=gross*amount(e['fee_rate'])
        if e['side']=='sell':sold[k]+=q;proceeds[k]+=gross-fees
        events.append(dict(id=k,symbol=contracts[k].get('symbol'),execution=e['execution_id'],
            side=e['side'],order=e['order_id'],price=p,quantity=q,size=m,time=e['time'],fee_irr=fees))
    details=[]
    for o in out['orders']:
        if o['order_page_lag']:issues.append('ORDER_LAG:'+o['order_id'])
        details.append(dict(order=o['order_id'],quantity=o['quantity'],status=o['status'],
            filled=o['actual_filled'],fill_state=o['effective_status'],lag=o['order_page_lag']))
    keys={v['id'] for v in events}|set(positions)|set(out['open_positions'])
    for k in sorted(keys):
        q=out['open_positions'].get(k,0);actual=positions.get(k,0)
        pnl=out['realized_by_contract_irr'].get(k,ZERO)
        basis=proceeds[k]-pnl
        rows.append(dict(id=k,symbol=contracts[k].get('symbol'),size=contracts[k]['multiplier'],
            quantity=q,broker_quantity=actual,sold=sold[k],cost=None if mismatch else basis,
            remaining_cost=out['open_basis_irr'].get(k,ZERO),net=proceeds[k],
            realized=None if mismatch else pnl,return_pct=100*pnl/basis if basis and not mismatch else None,
            state='CONFLICT' if q!=actual else 'OPEN' if q else 'CLOSED'))
    pnl=out['realized_irr'];net=out['sell_proceeds_irr'];cost=net-pnl if pnl is not None else None
    status='CONFLICT' if mismatch else 'REPLAY' if fresh(x['observed_at'],now) else 'STALE_REPLAY'
    result=dict(asof=x['observed_at'],source='MOFID_READ_ONLY_EXPORT',status=status,
        fee_status='REPORTED_RATE_ONLY',positions=rows,fills=events,orders=details,unmatched=issues,
        bought=out['buy_cost_irr'],net=net,cost=cost,realized=pnl,
        cost_toman=toman(cost) if cost is not None else None,net_toman=toman(net),
        profit_toman=toman(pnl) if pnl is not None else None,return_pct=100*pnl/cost if cost else None)
    credit=balances(dict(buying_power=x.get('buying_power_irr'),blocked=x.get('blocked_irr')))
    return result,credit

def show_replay(data,x,now,core=None,*,session_active=True):
    root=data['summary'][0]
    try:
        r,credit=replay(x,now,core)
        root['feed']=r['status']
        for k in ('positions','orders','fills','unmatched'):
            data[k]=r.pop(k)
        data['unmatched']=[dict(reason=w) for w in data['unmatched']]
        data['daily']=[r]
        data['credit']=[dict(credit,asof=r['asof'],remaining=None,status=r['status'])]
        data['exits']=[dict(id=v['id'],quantity=v['quantity'],cost=v['remaining_cost'],status='REPLAY_ONLY')
                       for v in data['positions'] if v['quantity'] and session_active]
    except Exception:
        root['feed']='INVALID';root['quarantine']+=1
    data['entries']=[];data['alerts']=[];data['protection']=[]
    root.update(review=0,alert_count=0)

def source_rows(data,snap,now):
    root=data['summary'][0];rows=[];rank=[];sources=[];headlines=[]
    check(snap['schema']=='atlas.intelligence.1' and snap['decision']=='NO_TRADE')
    good=fresh(snap['generated_at'],now,300)
    ctx=snap.get('live_context',{})
    valid=good and fresh(ctx.get('observed_at'),now,1800)
    for k,v in ctx.get('sources',{}).items():
        if k not in ('news','supervisor','options','fx') or not isinstance(v,dict):continue
        sources.append(dict(source=k,status=label(v.get('status','UNAVAILABLE')) if valid else 'STALE',asof=ctx.get('observed_at')))
        if k=='news' and v.get('status')=='HEADLINES_ONLY' and valid:
            for x in v.get('items',[])[:25]:
                try:
                    ts=parsedate_to_datetime(x['published']);check(ts.tzinfo is not None and ts<=now)
                    title=label(x['title'],300);check(title.strip())
                    headlines.append(dict(title=title,source='SENA RSS',published=ts.isoformat(),
                        status='HEADLINE_ONLY',symbols='',category='خبر',importance='UNVERIFIED'))
                except Exception:continue
    for x in snap.get('unified',{}).get('candidates',[])[:100]:
        try:
            e=x['evidence']
            rank.append(dict(id=label(x['isin']),symbol=label(x['symbol']),asof=x.get('quote_time'),
                status='RESEARCH_ONLY' if good and fresh(x.get('quote_time'),now,900) else 'STALE',
                samples=int(e['samples']),wins=int(e['wins']),mean_net_percent=e.get('mean_net_percent'),
                win_lower_bound=e.get('win_lower_bound'),failed_gates=[label(v) for v in x.get('failed_gates',[])[:20]]))
        except Exception:continue
    seen={''.join(x['title'].split()) for x in data['news']}
    for x in headlines:
        key=''.join(x['title'].split())
        if key not in seen:data['news'].append(x);seen.add(key)
    root['news']=len(data['news'])
    data.update(sources=sources,unified=rank)
    root.update(core='FRESH' if good else 'STALE',core_at=snap['generated_at'])
    return snap.get('execution_review',{}).get('status','UNAVAILABLE')

def add_inventory(data,m,terms,now):
    # Terms from the existing operator file are unverified research only.
    valid=fresh(terms.get('observed_at'),now,3600)
    raw=terms.get('options',{}) if valid else {}
    if not isinstance(raw,dict):raw={}
    have={v['id'] for v in data['options']}
    pool={a['id']:a for a in m.get('market',[])}
    root=data['summary'][0];extra=0
    for k,a in pool.items():
        if not (a['kind']=='options' or k in raw) or k in have:continue
        row=dict(id=k,symbol=a['symbol'],price=a.get('price'),asof=a.get('asof'),status='TERMS_UNAVAILABLE',
                 history=a.get('history','LIMITED'),sessions=a.get('sessions',0))
        try:
            c=raw[k];base=pool[label(c['underlying_isin'])]
            check(c['kind'] in ('CALL','PUT'))
            p=amount(str(a['price']));s=amount(str(base['price']));strike=amount(str(c['strike_irr']))
            check(min(p,s,strike)>0)
            exp=date.fromisoformat(c['expiry'])
            unit=positive(c['multiplier']);sign=1 if c['kind']=='CALL' else -1
            intrinsic=max(ZERO,(s-strike)*sign)
            row.update(kind=c['kind'],underlying=base['id'],size=unit,expiry=str(exp),
                strike=strike,spot=s,intrinsic=intrinsic,time_value=p-intrinsic,breakeven=strike+sign*p,
                hv=base.get('hv'),status='OPERATOR_ONLY' if all(fresh(v.get('asof'),now,900) for v in (a,base)) else 'STALE')
        except Exception:pass
        data['options'].append(row);extra+=1
    root['observed_options']=len(data['options'])
    root['inventory_only']=extra
    root['contracts']=len(data['options'])+root.get('missing',0)

