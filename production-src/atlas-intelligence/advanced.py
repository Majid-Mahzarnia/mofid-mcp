import json, math, statistics, re, datetime as dt
from collections import defaultdict, deque, Counter

def norm(x): return str(x or '').translate(str.maketrans('يك۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩','یک01234567890123456789')).replace('\u200c',' ').strip()
def num(x): return int(norm(x).replace(',','').replace('٬',''))
def finite(x): return isinstance(x,(int,float)) and math.isfinite(x)
def learning(db):
    lots=defaultdict(deque); results=defaultdict(list); bad=set(); skipped=0; seen=set(); events=defaultdict(list)
    for key,date,raw in db.execute('SELECT transaction_key,transaction_date,payload_json FROM account_transactions ORDER BY transaction_date,transaction_key'):
        try:
            p=json.loads(raw); title=norm(p.get('عنوان')); m=re.match(r'^(خرید|فروش)\s+(.+)$',title)
            if not m: continue
            side,s=m.groups(); s=re.sub(r'1$','',s); q=re.search(r'تعداد\s+([\d,٬]+)\s+(?:سهم|واحد)',norm(p.get('شرح')))
            if not q: bad.add(s); continue
            qty=num(q[1]); amount=num(p['بدهکار' if side=='خرید' else 'بستانکار']); day=tuple(map(int,re.match(r'^(\d{4})/(\d{1,2})/(\d{1,2})',norm(date)).groups()))
            if qty<=0 or amount<=0: bad.add(s); continue
            signature=(day,s,side,qty,amount,norm(p.get('مانده')))
            if signature in seen: bad.add(s); continue
            seen.add(signature); events[(day,s)].append((side,qty,amount))
        except (ValueError,TypeError,KeyError,AttributeError): skipped+=1
    for (day,s),ev in sorted(events.items()):
        if len({x[0] for x in ev})>1: bad.add(s); continue
        for side,q,a in ev:
            if side=='خرید': lots[s].append([q,a/q]); continue
            if sum(x[0] for x in lots[s])<q: bad.add(s); continue
            left=q; cost=0
            while left:
                lot=lots[s][0]; take=min(left,lot[0]); cost+=take*lot[1]; lot[0]-=take; left-=take
                if not lot[0]: lots[s].popleft()
            results[s].append((a-cost,100*(a/cost-1)))
    return {'status':'UNRECONCILED_FIFO_RESEARCH','excluded_symbols':len(bad),'parse_errors':skipped,'symbols':[{'symbol':s,'closed_sales':len(v),'wins':sum(x[0]>0 for x in v),'profit_irr':round(sum(x[0] for x in v)),'mean_return':round(statistics.mean(x[1] for x in v),2)} for s,v in sorted(results.items()) if s not in bad]}
def enrich_advanced(d,db):
    d['learning']=learning(db); winners={x['symbol'] for x in d['learning']['symbols'] if x['profit_irr']>0}; by={a['symbol']:a for a in d['assets'] if a['metrics']}; anchors=[by[s] for s in winners if s in by]; candidates=[]
    for a in d['assets']:
        m=a['metrics']; q=a['quote'] or {}; isin=a['isin']
        if not m: continue
        f=db.execute('SELECT snapshot_time,eps,pe,dps FROM financial_history WHERE isin=? ORDER BY snapshot_time DESC LIMIT 1',(isin,)).fetchone(); a['fundamental']=dict(zip(('time','eps','pe','dps'),f)) if f else None
        flow=db.execute('SELECT observed_at,status,buyer_power,net_retail_money_irr FROM money_flow_observations WHERE isin=? ORDER BY observed_at DESC LIMIT 1',(isin,)).fetchone(); a['flow']=dict(zip(('time','status','buyer_power','net_irr'),flow)) if flow else None
        if a['group']!='EQUITY' or not finite(q.get('last')) or q['last']<=0: continue
        dist=lambda b: math.sqrt(sum(((m[k]-b['metrics'][k])/scale)**2 for k,scale in [('momentum20',20),('momentum60',40),('volatility',50),('rsi14',30)]))
        near=min(anchors,key=dist) if anchors else None
        if near: candidates.append({'symbol':a['symbol'],'similar_to':near['symbol'],'distance':round(dist(near),3),'price_irr':q['last'],'quote_time':q['time']})
    d['similarities']=sorted(candidates,key=lambda x:x['distance'])[:40]
    d['anomalies']=[{'symbol':a['symbol'],'momentum':a['metrics']['momentum20'],'volatility':a['metrics']['volatility']} for a in d['assets'] if a['metrics'] and abs(a['metrics']['momentum20'])>30 and a['metrics']['volatility']>70][:100]
    d['backtest_evidence']=[{'horizon':h,'count':n,'mean_return':r} for h,n,r in db.execute('SELECT horizon,count(*),avg(return_percent) FROM market_backtest_trades WHERE run_id IN (SELECT run_id FROM market_backtest_runs ORDER BY generated_at DESC LIMIT 1) GROUP BY horizon')]
    d['source_status']={'options_terms':'UNAVAILABLE','news':'UNAVAILABLE','fx':'UNAVAILABLE','supervisor':'UNAVAILABLE','learning':'UNRECONCILED','similarity':'CURRENT_FEATURES_NOT_HISTORICAL_ENTRY','anomalies':'VOLATILITY_SCREEN_NOT_MANIPULATION_PROOF','allocation':'SCENARIO_ONLY'}
    d['unavailable']=['verified_option_contract_terms','news_and_fx','market_supervisor_messages','validated_trade_recommendations','reconciled_personal_learning']
