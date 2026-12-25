import datetime as dt, math, statistics as st, json, os, stat
from pathlib import Path
NOW=lambda:dt.datetime.now(dt.timezone.utc)
def age(s):
    try:return (NOW()-dt.datetime.fromisoformat(s.replace('Z','+00:00'))).total_seconds()
    except (ValueError,TypeError,AttributeError):return float('inf')
def positive(x):return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) and x>0
def normal(x):return (1+math.erf(x/math.sqrt(2)))/2
def option(s,k,t,r,v,kind):
    d1=(math.log(s/k)+(r+v*v/2)*t)/(v*math.sqrt(t));d2=d1-v*math.sqrt(t)
    call=s*normal(d1)-k*math.exp(-r*t)*normal(d2)
    put=call-s+k*math.exp(-r*t)
    return max(0,call if kind=='CALL' else put),normal(d1)-(kind=='PUT')
def evidence(prices):
    # Nonoverlapping five-session forward observations; entry at next close.
    returns=[]
    for i in range(60,len(prices)-6,6):
        if prices[i]>st.mean(prices[i-19:i+1]) and prices[i]>prices[i-20]:
            returns.append(100*(prices[i+6]/prices[i+1]-1)-1.5)
    n=len(returns);wins=sum(r>0 for r in returns);mean=st.mean(returns) if n else None
    # Wilson lower bound, descriptive only; no independence guarantee.
    p=wins/n if n else 0;z=1.96
    lower=(p+z*z/(2*n)-z*math.sqrt(p*(1-p)/n+z*z/(4*n*n)))/(1+z*z/n) if n else 0
    return {'samples':n,'wins':wins,'mean_net_percent':round(mean,2) if n else None,'win_lower_bound':round(lower,3),'status':'RESEARCH_ONLY'}
def feed():
    p=Path('/etc/atlas-intelligence/verified-context.json')
    try:
        with os.fdopen(os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)) as f:
            s=os.fstat(f.fileno())
            if s.st_uid!=0 or s.st_mode&0o022 or not stat.S_ISREG(s.st_mode) or s.st_size>2000000:return {}
            d=json.load(f)
        return d if isinstance(d,dict) and 0<=age(d.get('observed_at'))<=3600 else {}
    except (OSError,ValueError,TypeError):return {}
def enrich_final(d,db):
    context=feed(); assets={a['isin']:a for a in d['assets']}; rows=[]
    for a in d['assets']:
        m=a.get('metrics');q=a.get('quote') or {}
        if a['group']!='EQUITY' or not m or not positive(q.get('last')):continue
        prices=[r[0] for r in db.execute('SELECT close FROM daily_candles WHERE isin=? AND adjusted=1 AND close>0 ORDER BY candle_time DESC LIMIT 500',(a['isin'],))][::-1]
        e=evidence(prices); price=q['last'];fresh=0<=age(q.get('time'))<=900
        rows.append({'symbol':a['symbol'],'isin':a['isin'],'price_irr':price,'quote_time':q.get('time'),'evidence':e,'stop_irr':round(price*.97),'target_irr':round(price*1.06),'status':'REVIEW_CANDIDATE' if fresh and e['samples']>=20 and e['win_lower_bound']>.5 and e['mean_net_percent']>0 and m['above_ma20'] and m['momentum20']>0 else 'WAIT'})
    rows.sort(key=lambda x:(x['status']=='REVIEW_CANDIDATE',x['evidence']['win_lower_bound'],x['evidence']['samples']),reverse=True)
    plans=[]
    for p in d['positions']:
        q=(p.get('market') or {}).get('quote') or {};fresh=0<=age(p.get('snapshot_time'))<=900 and 0<=age(q.get('time'))<=900
        price=q.get('last');qty=p.get('quantity');alert=p.get('alert');eligible=fresh and positive(price) and positive(qty) and alert in ('REVIEW_PROFIT','REVIEW_LOSS')
        plans.append({'symbol':p['symbol'],'status':alert if eligible else 'WAIT','quantity_scenario':int(qty) if eligible else None,'price_irr':price if eligible else None,'gross_irr':round(qty*price) if eligible else None,'return_percent':p.get('return_percent'),'reason':'THRESHOLD_SCENARIO_NOT_ORDER' if eligible else 'NO_FRESH_THRESHOLD_EVIDENCE'})
    options=[];terms=context.get('options',{})
    if not isinstance(terms,dict):terms={}
    for a in d['assets']:
        if 'OPTION' not in str(a['group']).upper() and 'اختیار' not in str(a['group']):continue
        o={'symbol':a['symbol'],'status':'TERMS_UNAVAILABLE'};c=terms.get(a['isin'],{});q=a.get('quote') or {}
        try:
            u=assets[c['underlying_isin']];uq=u['quote'];s=uq['last'];k=c['strike_irr'];v=u['metrics']['volatility']/100;r=c['annual_rate'];t=(dt.date.fromisoformat(c['expiry'])-NOW().date()).days/365
            if c['kind'] not in ('CALL','PUT') or not all(positive(x) for x in (s,k,v,t,q.get('last'),c['multiplier'])) or not isinstance(r,(int,float)) or not 0<=r<=1 or not all(0<=age(x)<=900 for x in (uq['time'],q['time'])):raise ValueError()
            fair,delta=option(s,k,t,r,v,c['kind']);o.update(status='MODEL_SCENARIO',fair_irr=round(fair,2),premium_irr=q['last'],delta=round(delta,3),days=round(t*365),break_even_irr=k+q['last'] if c['kind']=='CALL' else k-q['last'],contract_cost_irr=q['last']*c['multiplier'])
        except (KeyError,TypeError,ValueError,ZeroDivisionError,OverflowError):pass
        options.append(o)
    d['decision_lab']={'candidates':rows[:100],'positions':plans,'options':options,'assumed_roundtrip_cost_percent':1.5,'status':'RESEARCH_ONLY','context':{k:context.get(k) for k in ('observed_at','fx','news','supervisor')},'context_status':'OPERATOR_SUPPLIED_UNVERIFIED' if context else 'NO_VERIFIED_FEED','candidate_count':len(rows),'review_count':sum(x['status']=='REVIEW_CANDIDATE' for x in rows)}
