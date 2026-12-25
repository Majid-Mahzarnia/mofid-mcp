from collector_telemetry import telemetry
from performance_feed import project as performance_project
"""ATLAS private, offline analysis worker. No broker client."""
from research import *
import bridge, services
from operations_health import project as operations_project, service_health
from options_exposure import exposure
from financial_charts import scenarios, allocation, realized_series
from options_ui_status import status_rows
from options_market_status import attach_market_status
from prediction_integration import status_rows as prediction_rows
import socket,struct,pwd,threading,subprocess
from decimal import getcontext
from functools import lru_cache
ROOT=Path('/var/lib/atlas-desk-input')
SOCK='/run/atlas-desk.sock'
CACHE={}
def utc():return datetime.now(timezone.utc)
def read_json(p,owner=0,limit=8000000):
    d=p.parent.lstat()
    check(stat.S_ISDIR(d.st_mode) and d.st_uid==owner and not d.st_mode&0o022)
    with os.fdopen(os.open(p,os.O_NOFOLLOW|os.O_RDONLY|os.O_NONBLOCK),'rb') as f:
        m=os.fstat(f.fileno())
        check(stat.S_ISREG(m.st_mode) and m.st_uid==owner and not m.st_mode&0o022 and m.st_size<=limit)
        data=f.read(limit+1);check(len(data)<=limit)
    def unique(pairs):
        v=dict(pairs);check(len(v)==len(pairs));return v
    return json.loads(data,object_pairs_hook=unique,parse_constant=lambda x:check(False))
def feed_read(name):
    try:
        d=read_json(ROOT/(name+'.json'))
        check(d['schema']=='atlas.'+name+'.1' and type(d) is dict)
        return d
    except Exception:return {}
def blank(rev=0):
    return dict(active=False,alerts=False,budget=None,market='all',risk='medium',filters={},concentration=None,rev=rev,mcp=False,mcp_control=False)
def control(old,b,actor):
    check(type(b) is dict and set(b)<={'action','budget','alerts','risk','market','filters','rev','mcp','mcp_control','concentration'})
    check(actor in ('ui','mcp') and (actor=='ui' or (old.get('mcp_control',False) and 'mcp' not in b)))
    check(type(b['rev']) is int and b['rev']==old['rev'])
    op=b['action'];rev=old['rev']+1
    fields={'start':{'budget','alerts','risk','market','filters','concentration'},'update':{'budget','alerts','risk','market','filters','concentration'},'stop':set(),'mute':set(),'permit':{'mcp','mcp_control'}}
    check(type(op) is str and op in fields and set(b)-{'action','rev'}<=fields[op])
    check(actor=='ui' or (old.get('mcp') is True and old.get('mcp_control') is True))
    today=utc().astimezone(IR).date().isoformat()
    check(not old.get('day') or old['day']==today or op=='stop')
    if 'concentration' in b:
        check(actor=='ui' and op in ('start','update'))
        policy=b['concentration']
        if policy is not None:
            check(type(policy) is dict and set(policy)=={'underlying_pct','expiry_pct'})
            for v in policy.values():check(type(v) in (int,float) and math.isfinite(v) and 0<v<=100)
    if op=='stop':return blank(rev)
    if op=='mute':
        check(old['active']);return dict(old,alerts=False,rev=rev)
    if op=='permit':
        check(actor=='ui' and type(b['mcp']) is bool and type(b.get('mcp_control',False)) is bool)
        check(not b.get('mcp_control',False) or b['mcp'])
        return dict(old,mcp=b['mcp'],mcp_control=b.get('mcp_control',False),rev=rev,day=utc().astimezone(IR).date().isoformat())
    check((op=='start' and not old['active']) or (op=='update' and old['active']))
    s=blank(rev) if op=='start' else dict(old,rev=rev)
    s['mcp']=old['mcp'];s['mcp_control']=old.get('mcp_control',False);s.update({k:v for k,v in b.items() if k not in ('action','rev','mcp','mcp_control')})
    check(positive(s['budget'])<=10**15 and type(s['alerts']) is bool)
    check(s['risk'] in ('high','medium','low') and s['market'] in ('all','options','stock','gold'))
    check(type(s['filters']) is dict and set(s['filters'])<={'rsi','macd','flow','power'})
    for k,v in s['filters'].items():
        check(type(v) in (float,int) and math.isfinite(v) and abs(v)<=10**18)
        if k=='rsi':check(0<=v<=100)
    s.update(active=True,day=today)
    return s
from external_context import context, affects
from fundamental_impact import impacts, annotate_news
from market_anomaly import report as anomaly_report
from unified_decision import project as decision_project
from opportunity_ranking import rank_and_allocate as fuse_decisions
from stock_ranking import rank as stock_rank
from decision_context import annotate as annotate_decisions
def operations(now):
    rows=[]
    for name,p,user in [('TSETMC','portfolio-tsetmc-public','root'),('CODAL','portfolio-codal-public','portfolio-codal')]:
        try:
            d=read_json(Path('/var/lib')/p/'latest.json',pwd.getpwnam(user).pw_uid,16*1024*1024)
            check(d['decision']=='NO_TRADE')
            ts=d['generated_at'];v=d.get('price') or d.get('coverage') or {}
            status=d.get('status','SNAPSHOT') if fresh(ts,now,300 if name=='Intelligence' else 180) else 'STALE'
            rows.append(dict(engine=name,status=label(status),asof=ts,
                processed=v.get('completed',d.get('boundary_checked',v.get('history_ready'))),
                total=d.get('mapped',d.get('queue_total',v.get('instruments'))),blocked=v.get('blocked',d.get('blocked'))))
            rows[-1].update(telemetry(name,d,now))
        except Exception:rows.append(dict(engine=name,status='UNAVAILABLE'))
    return rows

def attach_installed(data,market,session,now,legacy,feed,ops):
    root=data['summary'][0]
    root.update(core='UNAVAILABLE',legacy_status=legacy['status'],legacy_budget=legacy.get('budget_toman'))
    data.update(sources=[],unified=[])
    try:
        snap=read_json(bridge.SNAPSHOT,pwd.getpwnam('mofid-agent').pw_uid,16*1024*1024)
        imported=bridge.source_rows(data,snap,now)
        coverage=snap.get('coverage',{})
        ops.append(dict(engine='Intelligence',status=root['core'],asof=snap['generated_at'],
            processed=coverage.get('history_ready'),total=coverage.get('instruments'),execution=imported))
    except Exception:ops.append(dict(engine='Intelligence',status='UNAVAILABLE'))
    try:
        terms=read_json(bridge.TERMS,0,2000000)
        check(isinstance(terms,dict))
    except Exception:terms={}
    bridge.add_inventory(data,market,terms,now)
    try:
        x=read_json(bridge.CONTROL/'evidence.json',0,4000000)
        if not feed:bridge.show_replay(data,x,now,session_active=session.get('active',False) and not legacy['paused'])
        else:
            # Never mix sources, even if execution IDs happen to overlap.
            root['parallel_export']='NOT_MERGED'
            if isinstance(x,dict) and x.get('session')==now.astimezone(IR).date().isoformat():
                root.update(feed='CONFLICT',review=0,alert_count=0)
                data.update(entries=[],exits=[],alerts=[],protection=[],daily=[],credit=[],positions=[],orders=[],fills=[],unmatched=[{'reason':'TWO_INPUTS'}])
    except FileNotFoundError:pass
    except Exception:
        root.update(feed='INVALID',review=0,alert_count=0);root['quarantine']+=1
        data.update(entries=[],exits=[],alerts=[],protection=[],daily=[],credit=[],positions=[],orders=[],fills=[])
    if legacy['paused']:
        root.update(review=0,alert_count=0)
        data.update(entries=[],exits=[],alerts=[],protection=[])
    return data

def market_freshness(m,now):
    # Read time is not quote observation time. Require complete fresh coverage.
    rows=m.get('market',[])
    if not rows or not fresh(m.get('generated_at'),now,180):return 'STALE_OR_UNAVAILABLE'
    if m.get('errors',0):return 'PARTIAL'
    valid=[fresh(r.get('asof'),now,180) for r in rows]
    if not all(valid):return 'PARTIAL' if any(valid) else 'STALE_OR_UNAVAILABLE'
    # A fresh observation can still contain an old trade. No intraday trade
    # timestamp is supplied by this schema; require the reported trade day.
    day=now.astimezone(IR).date().isoformat()
    if not all(r.get('last_trade_date')==day for r in rows):return 'UNVERIFIED'
    return 'FRESH'

def aggregate(m,f,external,s,now):
    malformed_feed=type(f) is not dict
    if malformed_feed:f={}
    if type(external) is not dict:external={}
    by={x['id']:x for x in m.get('market',[])}
    try:rates,news,hist,bad=context(external,now)
    except Exception:rates,news,hist,bad=[],[],{},1
    news=annotate_news(news,list(by.values()))
    fundamental=impacts(list(by.values()),external,rates,now)
    account={};rep={};allowed=False;state='UNAVAILABLE';items=[];quarantine=m.get('errors',0)+bad
    try:
        rep=reconcile(f,now);account=balances(f)
        state='CONFLICT' if rep['conflict'] or rep['unmatched'] else 'REPLAY' if rep['source']=='REPLAY' else 'UNVERIFIED' if f.get('verified') is not True or f.get('complete') is not True else 'FRESH' if fresh(f['asof'],now) else 'STALE'
        allowed=(state=='FRESH' and f.get('verified') is True and f.get('complete') is True and not rep['unmatched'] and f.get('committed_verified') is True
                 and not any(x['status']=='CONFLICT' for x in rates) and market_freshness(m,now)=='FRESH')
    except Exception:
        if f:state='INVALID';quarantine+=1
        account={};allowed=False
    if malformed_feed:state='INVALID';quarantine+=1
    contracts=f.get('contracts',[])
    if type(contracts) is not list:contracts=[];allowed=False;quarantine+=1
    ids=Counter(x.get('id') for x in contracts if type(x) is dict and isinstance(x.get('id'),str))
    for c in contracts:
        try:
            k=label(c['id']);check(ids[k]==1);label(c['symbol']);label(c['underlying'])
            base=by.get(c['underlying'],{})
            o=option(c,base,now,s['filters'])
            r={i:c.get(i) for i in ('id','symbol','kind','underlying','strike','size','expiry','cash','physical','price','spot','asof','volume','open_interest','tick','bids','asks','fee','verified')}
            r.update(o)
            r['bid_depth']=walk(c['bids'],'bid',1)['depth']
            r['ask_depth']=walk(c['asks'],'ask',1)['depth']
            r['quote_status']='FRESH' if c.get('verified') is True and fresh(c['asof'],now) else 'UNVERIFIED'
            if k in {v['id'] for v in rep.get('positions',[]) if v['size']!=c['size']}:raise ValueError('CONTRACT')
            if c.get('trade_status')!='TRADABLE':r['verified']=False
            r['passes'] &= (base.get('flow_state')=='VALID' and fresh(base.get('flow_at'),now,86400)
                and fresh(base.get('asof'),now,120) and base.get('price')==c['spot'] and
                bool(base.get('last_day')) and 0<=(now.astimezone(IR).date()-date.fromisoformat(base['last_day'])).days<=5
                and c.get('trade_status')=='TRADABLE' and not any(z['status']=='TODAY' and z['category']!='خبر'
                and affects(z,c['symbol'],base.get('symbol')) for z in news))
            if c.get('bids') and c.get('asks'):r['spread']=c['asks'][0][0]-c['bids'][0][0]
            items.append(r)
        except Exception:quarantine+=1
    if state in ('CONFLICT','UNVERIFIED','INVALID','STALE'):
        for k in ('realized','return_pct','profit_toman','cost_toman','net_toman'):
            rep[k]=None
        for row in rep.get('positions',[]):
            row.update(realized=None,return_pct=None)
    # Open-position valuation is distinct from realized execution profit.
    for row in rep.get('positions',[]):
        row.update(unrealized_irr=None, valuation_basis='UNAVAILABLE')
        if state!='FRESH' or not row['quantity']:continue
        matches=[c for c in items if c['id']==row['id']]
        if len(matches)!=1:continue
        c=matches[0]
        try:
            check(c['verified'] is True and fresh(c['asof'],now) and c['size']==row['size'])
            check(row['quantity']==row['broker_quantity'])
            _,sell=fee(c['fee'],now.astimezone(IR).date())
            check(c['bids'] and c['asks'] and c['bids'][0][0]<c['asks'][0][0])
            w=walk(c['bids'],'bid',row['quantity'])
            if w['complete']:
                row.update(unrealized_irr=w['value']*row['size']*sell-row['remaining_cost'],valuation_basis='FULL_BID_DEPTH_NET_ESTIMATE')
        except (ValueError,KeyError,TypeError,ArithmeticError,IndexError):pass
    if not allowed:account['committed']=None
    if not s.get('active'):allowed=False
    if s.get('active'):
        entries,exits,remaining=drafts(items,rep,s,account,now,allowed)
    else:
        entries,exits,remaining=[],[],None
    for c in items:
        c['net_scenarios']=scenarios(c,rep.get('positions',[]),state if not rep.get('unmatched') else 'CONFLICT',now)
    visible=[{k:v for k,v in c.items() if k not in ('fee','bids','asks','verified','passes')} for c in items]
    alerts=[x for x in exits if x['status'].startswith('REVIEW')] if s['active'] and s['alerts'] else []
    market=[x for x in by.values() if not s['active'] or ((s['market']=='all' or x['kind']==s['market']) and passes(x,s['filters']))]
    risk=[x for x in market if x.get('warnings')]
    daily={k:v for k,v in rep.items() if k not in ('positions','orders','fills','unmatched')}
    daily.update(status=state,stock_change=None,gold_change=None,combined=None)
    try:
        check(state in ('FRESH','REPLAY') and f['daily_verified'] is True and not any(r['quantity'] for r in rep['positions']) and not f['opening'])
        stock,gold=amount(f['stock_change']),amount(f['gold_change'])
        daily.update(stock_change=stock,gold_change=gold,combined=rep['realized']+stock+gold)
    except Exception:pass
    senior=dict(market=len(by),visible=len(market),contracts=len(contracts),priced=len(items),missing=len(contracts)-len(items),
        review=sum(x['status']=='REVIEW_ONLY' for x in entries),blocked=sum(x['status']=='BLOCKED' for x in entries),
        quarantine=quarantine,feed=state,market_at=m.get('generated_at'),last_quote=max((instant(x['asof']).isoformat() for x in by.values() if fresh(x.get('asof'),now,180)),default=None),market_status=market_freshness(m,now),
        alert_count=len(alerts),rates=len(rates),news=len(news),decision='NO_TRADE')
    sectors=defaultdict(list)
    for x in market:
        if x.get('sector') is not None and x.get('kind')=='stock' and x.get('mom20') is not None:
            sectors[x['sector'],x.get('last_day')].append(x)
    industry=[]
    for (group,dt),a in sectors.items():
        industry.append(dict(sector=group,last_day=dt,sessions=len(a),median20=st.median(v['mom20'] for v in a),
            positive=sum(v['mom20']>0 for v in a),negative=sum(v['mom20']<0 for v in a)))
    timeline=[];net=ZERO;peak=ZERO
    for v in m.get('history',[]):
        net+=v['profit'];peak=max(peak,net)
        timeline.append(dict(symbol=v['symbol'],exit=v['exit'],profit=v['profit'],cumulative=net,drawdown_irr=net-peak,return_pct=v['return_pct']))
    senior.update({k:account.get(k) for k in ('buying_power','committed')},remaining=remaining,credit_status=state)
    rates=[dict(r,history_points=[dict(day=d,price=v) for d,v in sorted(hist.get(r['kind'],{}).items())[-90:]]) for r in rates]
    return dict(_position_asof=rep.get("asof"),allocation=allocation(m.get('portfolio',[]),list(by.values())),financial_trend=realized_series(m.get('history',[]))[::-1],sectors=industry,timeline=timeline[::-1],summary=[senior],market=market,portfolio=m.get('portfolio',[]),options=visible,_private_contracts=items,
        entries=entries,exits=exits,alerts=alerts,credit=[dict(account,remaining=remaining,status=state)],
        similar=m.get('similar',[]),history=m.get('history',[])[::-1],learning=[m.get('learning',{})],news=news,rates=rates,fundamental=fundamental,risk=risk,anomalies=anomaly_report(list(by.values()),news,now),
        daily=[daily] if rep else [],positions=rep.get('positions',[]),fills=rep.get('fills',[]),
        orders=rep.get('orders',[]),unmatched=[dict(reason=x) for x in rep.get('unmatched',[])],
        protection=[x for x in exits if x.get('status')=='REVIEW_PROFIT'],
        sensitivity=[dict(id=k,kind=j,**sensitivity(a,b)) for k,a in m.get('series',{}).items() for j,b in hist.items()])

def readiness(data, market, f, now, session, svc):
    root=data['summary'][0]
    def latest(rows, key='asof'):
        times=[]
        for r in rows:
            try:
                t=instant(r.get(key))
                if t<=now:times.append(t)
            except (ValueError,TypeError,OverflowError):pass
        return max(times).isoformat() if times else None
    def card(key,state,at,reason,usable=False,details=None):
        return dict(key=key,status=state,observed_at=at,reason=reason,usable=usable,details=details or {})
    opts=[]
    for r in data['options_ui']:
        opts.append(card(r['kind'],r['status'],r['asof'],'OPTION_SOURCE_UNVERIFIED',details=r))
    depth=data['options_market']; states={r.get('status') for r in depth}
    ds='NOT_RECEIVED' if states=={'NOT_RECEIVED'} else 'STALE' if states=={'STALE'} else 'UNVERIFIED'
    opts.append(card('depth',ds,None,'DEPTH_UNVERIFIED',details={'statuses':sorted(str(x) for x in states)}))
    services_detail=[{k:r.get(k) for k in ('engine','status','timer','result','exit_status','last_process_success','last_process_failure')} for r in svc if r.get('engine') in ('mofid-refresh','atlas-options-relay','mofid-market')]
    for r in opts:r['details']=dict(r['details'],services=services_detail)
    market_state=root['market_status']; feed=root['feed']
    # Usability is scoped to the existing market freshness gate, not permission to trade.
    result=[card('market',market_state,latest(market.get('market',[])),'MARKET_GATE_PASSED' if market_state=='FRESH' else 'MARKET_GATE_BLOCKED',market_state=='FRESH',{'services':services_detail}),
        card('portfolio','UNVERIFIED' if data['portfolio'] else 'NOT_RECEIVED',latest(data['portfolio']),'PORTFOLIO_UNIT_UNVERIFIED'),*opts,
        card('daily',feed,latest(data['daily']),'DAILY_RECONCILIATION_REQUIRED' if feed!='FRESH' else 'DAILY_REVIEW_ONLY'),
        card('rates','UNVERIFIED' if data['rates'] else 'NOT_RECEIVED',latest(data['rates']),'UPSTREAM_ONLY' if data['rates'] else 'NO_VALID_ROWS'),
        card('news','UNVERIFIED' if data['news'] else 'NOT_RECEIVED',None,'PUBLICATION_NOT_OBSERVATION' if data['news'] else 'NO_VALID_ROWS',details={'latest_publication':latest(data['news'],'published')}),
        card('entries','BLOCKED',None,'SESSION_STOPPED' if not session['active'] else 'DEPTH_UNVERIFIED'),
        card('exits','UNVERIFIED',None,'REVIEW_ONLY_NO_EXECUTION'),
        card('predictions','DISABLED',None,'PREDICTION_DISABLED')]
    # Every remaining existing section gets a conservative availability label, not inferred validity.
    covered={r['key'] for r in result}
    for k in ('decisions','stock_research','sectors','unified','sources','allocation','fills','orders','unmatched','options','options_market','options_ui','options_exposure','protection','credit','learning','history','similar','timeline','financial_trend','fundamental','sensitivity','risk','anomalies','operations','services','alerts','settings'):
        if k not in covered:
            rs=data.get(k,[])
            result.append(card(k,'UNVERIFIED' if rs else 'UNKNOWN',None,'NO_SECTION_VALIDITY_EVIDENCE'))
    root['workflow'] = {
        'portfolio': {'reported_assets': len(data['portfolio']), 'option_positions': len(data['positions']), 'fills': len(data['fills']), 'orders': len(data['orders']), 'status': feed},
        'opportunities': {'stock_research_rows': len(data['stock_research']), 'decision_rows': len(data['decisions']), 'entry_rows': len(data['entries']), 'exit_rows': len(data['exits']), 'market_status': market_state},
        'blocked': [dict(key=r['key'], status=r['status'], reason=r['reason']) for r in result if not r['usable']]
    }
    root['readiness']=result
    root['option_readiness']=opts

def respond(data,s,req,now):
    section=req.get('section','summary');check(type(section) is str and not section.startswith('_') and section in data and isinstance(data[section],list))
    q=req.get('q','');check(isinstance(q,str) and len(q)<=80)
    limit=req.get('limit',50);offset=req.get('offset',0)
    check(type(limit) is int and type(offset) is int and 1<=limit<=100 and offset>=0)
    rows=data[section]
    if q:rows=[x for x in rows if any(q.casefold() in str(x.get(k,'')).casefold() for k in ('id','symbol','underlying','title','engine','kind','sector','status','source'))]
    return dict(schema='atlas.desk.1',generated_at=now.isoformat(),source='market.db + ATLAS snapshots / replay',
        validity=data['summary'][0],session=s,decision='NO_TRADE',section=section,total=len(rows),
        offset=offset,rows=rows[offset:offset+limit])
def poll():
    getcontext().prec=48
    last=None
    while True:
        try:
            stamp=tuple((p.stat().st_mtime_ns,p.stat().st_size) if p.exists() else None for p in (DB,Path(str(DB)+'-wal')))
            if stamp!=last or not fresh(CACHE.get('market',{}).get('generated_at'),utc(),100):
                CACHE['market']=read_market();last=stamp
            CACHE['db_error']=False
        except Exception:CACHE['db_error']=True
        time.sleep(45)
from risk_store import RiskStore
class Handler:
    def __init__(self, risk_store=None):
        self.s=blank(int(time.time()*1000));self.cached=None;self.cached_db_error=False
        self.risk_store=risk_store
        self.preference=None;self.policy_error=False
        if risk_store is not None:
            try:self.preference=risk_store.load()
            except Exception:self.policy_error=True
    def expire(self,now):
        if self.s.get('day') and self.s['day']!=now.astimezone(IR).date().isoformat():
            self.s=blank(self.s['rev']+1);self.cached=None
    def accept_next(self,srv):
        self.expire(utc())
        try:return srv.accept()
        except socket.timeout:
            self.expire(utc());return None
    def apply_control(self,req,actor):
        self.expire(utc())
        req=dict(req)
        explicit="concentration" in req
        if self.risk_store is not None and req.get("action")=="start" and not explicit:
            check(not self.policy_error)
            if actor=="ui":req["concentration"]=self.preference
            else:check(self.preference is None)
        if self.policy_error and req.get("action") in ("start","update"):
            check(explicit and actor=="ui")
        new=control(self.s,req,actor)
        if self.risk_store is not None and explicit:
            try:self.risk_store.save(new["concentration"])
            except Exception:
                self.policy_error=True;self.s=blank(self.s["rev"]+1);self.cached=None;raise
            self.preference=new["concentration"];self.policy_error=False
        self.s=new;self.cached=None
    def handle(self,req,actor):
        now=utc()
        self.expire(now)
        legacy=bridge.legacy_settings(read_json,now)
        if legacy['paused'] and (self.s['active'] or self.s['mcp']):
            self.s=blank(self.s['rev']+1);self.cached=None
        if legacy['paused'] and 'action' in req:check(req['action']=='stop')
        check(actor in ("ui","mcp"))
        if actor=="mcp":check(self.s["mcp"])
        if 'action' not in req:check(set(req)<={'section','q','limit','offset'})
        if 'action' in req:
            self.apply_control(req,actor);req={}
        # Source validity can change within the former three-second response cache.
        # Re-read bounded local snapshots on every request; market DB polling stays separate.
        market=CACHE.get('market',{}) if not CACHE.get('db_error') else {}
        # Do not present an expired market cache as a current snapshot.
        if market and not fresh(market.get('generated_at'),now,180):market={}
        f=feed_read('options');ext=feed_read('context')
        data=aggregate(market,f,ext,self.s,now)
        ops=operations(now)
        attach_installed(data,market,self.s,now,legacy,f,ops)
        data['operations']=ops+[dict(engine='Desk',status='DEGRADED' if CACHE.get('db_error') else 'WAITING' if not market else 'RUNNING',
            asof=market.get('generated_at'),processed=len(market.get('market',[])))]
        data['options_ui']=status_rows(feed_read('options-ui'),now)
        data['predictions']=prediction_rows(feed_read('prediction-summary'),now)
        attach_market_status(data,feed_read('options-market'),now)
        self.cached=now,data;self.cached_db_error=bool(CACHE.get('db_error'))
        stamp,data=self.cached
        # Session-only monitoring must not survive stop, expiry or restart.
        # Copy cached data so the gate cannot mutate the underlying snapshot.
        data=dict(data,summary=[dict(data['summary'][0])])
        root=data['summary'][0]
        root['session_monitoring']='ACTIVE' if self.s['active'] else 'STOPPED'
        if not self.s['active']:
            data.update(entries=[],exits=[],alerts=[],protection=[])
            root.update(review=0,blocked=0,alert_count=0)
        elif not self.s['alerts']:
            data['alerts']=[];root['alert_count']=0
        private=data.pop('_private_contracts',None)
        internal=dict(data,options=private) if private is not None else data
        data['decisions']=fuse_decisions(decision_project(data,self.s),internal,self.s,now)
        data['decisions']=annotate_decisions(data['decisions'],internal,now)
        data['options_exposure']=exposure(dict(internal,decisions=data['decisions']),self.s,now)
        data.pop('_position_asof',None)
        data['stock_research']=annotate_decisions(stock_rank(data,self.s,now),data,now)
        if req.get('section')=='operations':data['operations']=operations_project(data['operations'],now)+performance_project(feed_read('performance'),now)
        if req.get('section') in ('summary','options','services'):
            svc=service_health(services.snapshot())
            if req.get('section')=='services':data=dict(data,services=svc)
            else:readiness(data,market or CACHE.get('market',{}),f,now,self.s,svc)
        revision=self.s['rev']
        self.expire(utc())
        check(self.s['rev']==revision)
        return respond(data,dict(self.s,saved_concentration=self.preference,policy_storage="ERROR" if self.policy_error else "READY" if self.risk_store else "DISABLED"),req,stamp)
def unique_request(pairs):
    result=dict(pairs);check(len(result)==len(pairs));return result
def socket_response(conn,worker,peers):
    try:
        uid=struct.unpack('3i',conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]
        actor=peers[uid];raw=conn.makefile('rb').readline(8193);check(len(raw)<=8192)
        req=json.loads(raw,object_pairs_hook=unique_request,parse_constant=lambda x:check(False));check(type(req) is dict and raw.endswith(b'\n'))
        data=worker.handle(req,actor)
        result=json.dumps(data,ensure_ascii=False,allow_nan=False,default=str).encode()
        check(len(result)<1000000)
        revision=worker.s['rev'];worker.expire(utc());check(worker.s['rev']==revision)
    except Exception:result=b'{"error":"INVALID_OR_DENIED"}'
    return result
def serve():
    peers={pwd.getpwnam('portfolio-ui').pw_uid:'ui',pwd.getpwnam('portfolio-mcp').pw_uid:'mcp'}
    threading.Thread(target=poll,daemon=True).start()
    check(os.environ.get("LISTEN_PID")==str(os.getpid()) and os.environ.get("LISTEN_FDS")=="1")
    srv=socket.socket(fileno=3)
    check(srv.family==socket.AF_UNIX and srv.getsockname()==SOCK)
    worker=Handler(RiskStore(Path("/var/lib/atlas-desk-policy")))
    srv.settimeout(1.0)
    while True:
        accepted=worker.accept_next(srv)
        if accepted is None:continue
        conn,_=accepted
        with conn:
            conn.settimeout(3)
            result=socket_response(conn,worker,peers)
            try:conn.sendall(result+b'\n')
            except OSError:pass
if __name__=='__main__':serve()

