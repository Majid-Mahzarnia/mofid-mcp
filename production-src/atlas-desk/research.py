from historical_liquidity import read as read_turnover
from functools import lru_cache
from ledger import *
from market_anomaly import daily_evidence
from microstructure import read as read_microstructure
from liquidity import read as read_flow_baseline
import math,statistics as st,sqlite3,json,os,time,stat
from pathlib import Path
from contextlib import closing
from collections import Counter
DB=Path('/home/mofid-agent/database/market.db')
def ema(a,n):
    if len(a)<n:return []
    out=[sum(a[:n])/n]
    for v in a[n:]:out.append(out[-1]+(v-out[-1])*2/(n+1))
    return out
def metrics(rows):
    a=[float(r[1]) for r in rows]
    check(all(math.isfinite(v) and v>0 for v in a))
    if not a:return dict(sessions=0)
    z=[b/x-1 for x,b in zip(a,a[1:])]
    peak=a[0];dd=0; streak=0;up=0;rebounds=0;trials=0
    for v in a:
        peak=max(v,peak);dd=min(dd,v/peak-1)
    for i,v in enumerate(z):
        streak=streak+1 if v<0 else 0;up+=v>0
        if v<0 and i+1<len(z):trials+=1;rebounds+=z[i+1]>0
    r=dict(sessions=len(a),last_day=datetime.fromtimestamp(rows[-1][0],IR).date().isoformat(),positive=up,red=streak,drawdown=100*dd,
           rebound_n=trials,rebound_pct=100*rebounds/trials if trials else None,
           volume=rows[-1][4],history='LIMITED' if len(a)<60 else 'AVAILABLE')
    for n in (5,20,60,120):
        if len(a)>=n:r['ma'+str(n)]=sum(a[-n:])/n
        if len(a)>n:r['mom'+str(n)]=(a[-1]/a[-1-n]-1)*100
    if len(z)>=14:
        d=[y-x for x,y in zip(a,a[1:])]
        gain=sum(max(0,t) for t in d[:14])/14;loss=sum(max(0,-t) for t in d[:14])/14
        for t in d[14:]:
            gain=(gain*13+max(0,t))/14;loss=(loss*13+max(0,-t))/14
        if gain+loss:r['rsi']=100*gain/(gain+loss)
        if all(x[2] and x[3] and x[2]>=x[3]>0 for x in rows[-14:]):
            r['atr']=sum(max(h-l,abs(h-p),abs(l-p)) for (_,_,h,l,_),p in zip(rows[-14:],a[-15:-1]))/14
    if len(z)>=20:
        r['hv']=st.stdev(math.log1p(x) for x in z[-20:])*math.sqrt(252)
    if len(a)>=34:
        mac=[x-y for x,y in zip(ema(a,12)[14:],ema(a,26))]
        r.update(macd=mac[-1],signal=ema(mac,9)[-1])
    warnings=[]
    if len(z)>=21:
        if abs(z[-1]-st.mean(z[-21:-1]))>3*st.stdev(z[-21:-1]) and abs(z[-1])>.01:warnings.append('PRICE')
        vol=[x[4] for x in rows[-21:]]
        if all(v is not None and v>=0 for v in vol) and st.median(vol[:-1])>0:
            r['volume_ratio']=vol[-1]/st.median(vol[:-1])
            if r['volume_ratio']>=3:warnings.append('VOLUME')
            if z[-1]>.02 and r['volume_ratio']<.5:warnings.append('DIVERGENCE')
    r.update(warnings=warnings,evidence=len(warnings))
    return r
def model(S,K,T,r,v,sign):
    check(min(S,K,T,v)>0 and v<=6 and -1<r<2 and sign in (-1,1))
    root=math.sqrt(T);disc=math.exp(-r*T)
    d=(math.log(S/K)+(r+v*v/2)*T)/(v*root);e=d-v*root
    N=lambda x:.5*math.erfc(-x/math.sqrt(2))
    pdf=math.exp(-d*d/2)/math.sqrt(2*math.pi)
    return dict(theory=sign*(S*N(sign*d)-K*disc*N(sign*e)),delta=sign*N(sign*d),
                gamma=pdf/(S*v*root),theta=(-S*pdf*v/(2*root)-sign*r*K*disc*N(sign*e))/365,
                vega=S*pdf*root/100,rho=sign*K*T*disc*N(sign*e)/100)
def option(c,base,now,filters):
    check(c['kind'] in ('call','put'))
    k=positive(c['strike']);s=positive(c['spot']);p=positive(c['price']);positive(c['size'])
    sign=1 if c['kind']=='call' else -1
    val=max(0,(s-k)*sign)
    out=dict(intrinsic=val,time_value=p-val,breakeven=k+sign*p,
        moneyness='ATM' if k==s else 'ITM' if val else 'OTM',deadline=exercise(c,now),
        hv=base.get('hv'),score=0,passes=False,reason='UNVERIFIED_MODEL')
    if c.get('style')!='european' or c.get('no_dividends') is not True or not base.get('hv') or c.get('rate') is None:return out
    expiry=instant(c['expiry_at'])
    check(expiry.astimezone(IR).date().isoformat()==c['expiry'])
    t=(expiry-now).total_seconds()/(365*86400);r=float(amount(c['rate']));v=base['hv']
    check(0<t<=10 and c.get('rate_verified') is True)
    low=.000001;high=6.
    def calc(vol,spot=s,years=t):return model(spot,k,years,r,vol,sign)
    check(calc(low)['theory']<p<calc(high)['theory'],'IV_BOUNDS')
    for _ in range(60):
        mid=(low+high)/2
        if calc(mid)['theory']<p:low=mid
        else:high=mid
    out.update(calc(v),iv=mid,scenarios=[dict(spot_change=u,vol_change=w,days=n,
        premium=calc(mid+w,s*(1+u),t-n/365)['theory'])
        for u,w,n in ((-.05,0,0),(0,0,0),(.05,0,0),(0,.05,0),(0,0,1))
        if t>n/365 and mid+w<=6])
    tests={'TREND':base.get('mom20',0)*sign>0,'MACD':base.get('macd') is not None and
        (base['macd']-base['signal'])*sign>0,'FLOW':(base.get('flow') or 0)*sign>0,
        'VALUE':out['theory']>=p,'TIME':t*365>10}
    out['score']=sum(tests.values())*20
    out['passes']=base.get('history')=='AVAILABLE' and type(base.get('sessions')) is int and base['sessions']>=60 and passes(base,filters) and tests['TIME'] and tests['TREND'] and tests['VALUE'] and not base.get('warnings')
    out['reason']=', '.join(x for x in tests if tests[x]) or 'NO_SUPPORT'
    return out
def passes(a,f):
    return all(f.get(k) is None or (a.get(k) is not None and a[k]>=f[k]) for k in ('rsi','macd','power','flow'))
def sensitivity(a,b,lag=0):
    """Matched return intervals; lag counts matched intervals, not calendar days."""
    check(type(lag) is int and 0<=lag<=30)
    dates=sorted(set(a)&set(b)); returns=[]
    for u,v in zip(dates[1:],dates[:-1]):
        try:
            vals=[float(a[u]),float(a[v]),float(b[u]),float(b[v])]
            if not all(math.isfinite(x) and x>0 for x in vals):raise ValueError()
            y,x=vals[0]/vals[1]-1,vals[2]/vals[3]-1
            if not all(math.isfinite(z) for z in (y,x)):raise ValueError()
            returns.append((y,x))
        except (ValueError,TypeError,OverflowError,ZeroDivisionError):returns.append(None)
    pairs=[]; used=[]
    for i in range(lag,len(returns)):
        if returns[i] is not None and returns[i-lag] is not None:
            pairs.append((returns[i][0],returns[i-lag][1]));used.append(i)
    n=len(pairs)
    o=dict(n=n,lag=lag,lag_unit='MATCHED_INTERVALS',start=dates[used[0]-lag] if used else None,
           end=dates[used[-1]+1] if used else None,missing_intervals=sum(x is None for x in returns),
           status='INSUFFICIENT_SAMPLE',interpretation='ASSOCIATION_NOT_CAUSATION')
    if n<30:return o
    y,x=zip(*pairs)
    if not st.pstdev(x) or not st.pstdev(y):return dict(o,status='CONSTANT_SERIES')
    corr=st.correlation(x,y);q=math.atanh(max(-.99999999,min(.99999999,corr)))
    return dict(o,status='RESEARCH_ONLY',correlation=corr,beta=st.linear_regression(x,y).slope,
                uncertainty_method='FISHER_IID_APPROX_NOT_TIME_SERIES_ROBUST',
                approx_ci95=[math.tanh(q+i*1.96/math.sqrt(n-3)) for i in (-1,1)])
def classify(symbol,group):
    if symbol in ('زر','زر1') or 'GOLD' in str(group).upper():return 'gold'
    if 'OPTION' in str(group).upper() or 'اختیار' in str(group):return 'options'
    if str(group).upper() in ('EQUITY','STOCK','STOCKS','سهام'):return 'stock'
    return group or 'unknown'
def perf(trades):
    a=[r['profit'] for r in trades];gain=sum((x for x in a if x>0),ZERO);loss=-sum((x for x in a if x<0),ZERO)
    peak=curve=dd=ZERO
    for x in a:
        curve+=x;peak=max(peak,curve);dd=min(dd,curve-peak)
    return dict(n=len(a),win_rate=100*sum(x>0 for x in a)/len(a) if a else None,
                profit_factor=gain/loss if loss else None,pnl=curve,drawdown_irr=dd)
def temporal_evaluation(trades):
    """Chronological descriptive holdout; never a fitted strategy backtest."""
    days=sorted({r['exit'] for r in trades})
    if len(days)<2:
        return dict(later=perf([]),evaluation='INSUFFICIENT_DATES',cutoff=None)
    cutoff=days[min(len(days)-1,max(1,int(.8*len(days))))]
    earlier=[r for r in trades if r['exit']<cutoff]
    later=[r for r in trades if r['entry']>=cutoff and r['exit']>=cutoff]
    return dict(earlier=perf(earlier),later=perf(later),cutoff=cutoff,
                purged=len(trades)-len(earlier)-len(later),
                evaluation='DESCRIPTIVE_HOLDOUT_NOT_MODEL_VALIDATION',
                survivorship='UNKNOWN',prediction_log='NOT_AVAILABLE')

def history(db):
    lots=defaultdict(deque);closed=[];bad=0;seen=set();uncertain=set()
    for key,day,raw in db.execute('SELECT transaction_key,transaction_date,payload_json FROM account_transactions ORDER BY transaction_date,transaction_key'):
        try:
            p=json.loads(raw);p=p.get('payload',p)
            t=p.get('عنوان','').strip();desc=p.get('شرح','')
            if not t.startswith(('خرید ','فروش ')):continue
            sym=t.split(maxsplit=1)[1]
            def num(x):return D(str(x).replace(',','').replace('٬',''))
            q=int(num(re.search(r'تعداد\s+([\d,٬]+)\s+(?:سهم|واحد)',desc)[1]))
            buy=t.startswith('خرید');cash=num(p['بدهکار' if buy else 'بستانکار'])
            check(cash>0 and q>0 and day)
            sig=(day,sym,cash,q,buy)
            if sig in seen or any(x[2]==day for x in lots[sym]) and not buy:uncertain.add(sym)
            seen.add(sig)
            if buy:lots[sym].append([q,cash,day]);continue
            if sum(v[0] for v in lots[sym])<q:uncertain.add(sym);bad+=1;continue
            left=q;cost=ZERO;entry=lots[sym][0][2]
            while left:
                n,c,d=lots[sym][0];take=min(n,left);part=c*take/n;cost+=part;left-=take
                if n==take:lots[sym].popleft()
                else:lots[sym][0]=[n-take,c-part,d]
            closed.append(dict(symbol=sym,entry=entry,exit=day,profit=cash-cost,return_pct=100*(cash/cost-1)))
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,IndexError):bad+=1
    clean=[x for x in closed if x['symbol'] not in uncertain]
    return clean,dict(perf(clean),invalid=bad,excluded=len(closed)-len(clean),
                **temporal_evaluation(clean),status='RESEARCH_ONLY')
def read_market(path=DB):
    check(path.is_file())
    out=[];hold=[];errors=0;series={};start=time.monotonic()
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        db.execute('pragma query_only=on');db.execute('begin')
        db.set_progress_handler(lambda:int(time.monotonic()-start>75),10000)
        for key,sym,group,sector in db.execute('SELECT isin,symbol,asset_group,sector FROM instruments ORDER BY isin'):
            try:
                rows=db.execute('SELECT candle_time,close,high,low,volume FROM daily_candles WHERE isin=? AND adjusted=1 ORDER BY candle_time DESC LIMIT 181',(key,)).fetchall()[::-1]
                row=dict(id=key,symbol=sym,kind=classify(sym,group),sector=sector,anomaly_evidence=daily_evidence(rows),**metrics(rows))
                series[key]={datetime.fromtimestamp(y[0],IR).date().isoformat():float(y[1]) for y in rows}
                for sql,fields in [
                    ('snapshot_time,last_price,trade_value,liquidity_percentile,last_trade_date FROM market_snapshots ORDER BY snapshot_time','asof price value liquidity last_trade_date'),
                    ('snapshot_time,eps,pe,gpe,dps FROM financial_history ORDER BY snapshot_time','financial_at eps pe group_pe dps'),
                    ('observed_at,buyer_power,net_retail_money_irr,status FROM money_flow_observations ORDER BY observed_at','flow_at power flow flow_state')]:
                    r=db.execute('SELECT '+sql.replace(' ORDER BY',' WHERE isin=? ORDER BY')+' DESC LIMIT 1',(key,)).fetchone()
                    if r:row.update(zip(fields.split(),r))
                row['microstructure']=read_microstructure(db,key,datetime.now(timezone.utc))
                row['historical_liquidity']=read_turnover(db,key,datetime.now(timezone.utc))
                row['microstructure']['flow_baseline']=read_flow_baseline(db,key,datetime.now(timezone.utc))
                if row.get('flow_state')!='VALID':row.pop('flow',None);row.pop('power',None)
                recent=db.execute("SELECT trade_date,net_retail_money_irr FROM money_flow_observations WHERE isin=? AND status='VALID' ORDER BY observed_at DESC LIMIT 50",(key,))
                days={}
                for d,v in recent:
                    if d and v is not None:days.setdefault(d,v)
                    if len(days)>=5:break
                if days:row.update(flow_days=len(days),inflow_days=sum(v>0 for v in days.values()))
                json.dumps(row,allow_nan=False);out.append(row)
            except (ArithmeticError,TypeError,ValueError,IndexError,OSError):errors+=1
        by={a['symbol']:a['kind'] for a in out}
        for ts,s,q,m,raw in db.execute('SELECT snapshot_time,symbol,quantity,market_value,raw_json FROM portfolio_snapshots WHERE snapshot_time=(SELECT MAX(snapshot_time) FROM portfolio_snapshots)'):
            try:
                a=json.loads(raw)
                hold.append(dict(symbol=s,kind=classify(s,by.get(s)),quantity=q,value=m,asof=ts,
                        **{k:a.get(k) for k in ('unrealized_profit','realized_profit','return_percent','reported_cost_price','net_sale_value')}))
            except (ValueError,TypeError,AttributeError):errors+=1
        try:trades,stats=history(db)
        except sqlite3.Error:trades=[];stats={'status':'UNAVAILABLE'}
        similar=learning_context(db,trades,out)
    return dict(market=out,portfolio=hold,history=trades,learning=stats,similar=similar,series=series,
                errors=errors,generated_at=datetime.now(timezone.utc).isoformat())

def gregorian_to_jalali(gy, gm, gd):
    offsets = [
        0,31,59,90,120,151,
        181,212,243,273,304,334
    ]
    gy2 = gy + 1 if gm > 2 else gy

    days = (
        355666 + 365 * gy
        + (gy2 + 3) // 4
        - (gy2 + 99) // 100
        + (gy2 + 399) // 400
        + gd + offsets[gm - 1]
    )

    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461

    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365

    if days < 186:
        return jy, 1 + days // 31, 1 + days % 31

    return jy, 7 + (days - 186) // 30, 1 + (days - 186) % 30


def jday(d):
    y,m,n=gregorian_to_jalali(d.year,d.month,d.day)
    return f'{y:04}/{m:02}/{n:02}'
def prior(rows,entry):
    # Both trading date and import date must precede entry. No same-day close.
    ok=[]
    for row in rows:
        try:
            if jday(datetime.fromtimestamp(row[0],IR).date())<entry and jday(instant(row[5]).astimezone(IR).date())<entry:
                ok.append(row[:5])
        except (ValueError,TypeError,OSError,OverflowError):continue
    # Duplicate eligible candle timestamps are ambiguous, not extra sessions.
    check(len({r[0] for r in ok})==len(ok),'DUPLICATE_CANDLE')
    return metrics(sorted(ok,key=lambda r:r[0]))
def learning_context(db,closed,assets):
    matches=defaultdict(list);samples=[];peers=defaultdict(list)
    for x in assets:
        matches[x['symbol']].append(x)
        if x.get('sector') is not None and x.get('mom20') is not None and x['kind']=='stock':
            peers[x['sector'],x['last_day']].append(x['mom20'])
    for a in assets:
        peer=peers.get((a.get('sector'),a.get('last_day')),[])
        if len(peer)>1 and a['kind']=='stock' and a.get('mom20') is not None:
            a['relative20']=a['mom20']-st.median(peer)
            a['sector_n']=len(peer)
    today=jday(datetime.now(IR).date())
    @lru_cache(maxsize=128)
    def history_rows(key):
        return db.execute('SELECT candle_time,close,high,low,volume,imported_at FROM daily_candles WHERE isin=? AND adjusted=1 ORDER BY candle_time',(key,)).fetchall()
    for r in closed:
        try:
            if not re.fullmatch(r'14\d\d/\d\d/\d\d',r['entry']) or not r['entry']<r['exit']<today:continue
            sym=r['symbol'];cand=matches.get(sym,[])
            if sym.endswith('1'):cand=cand+matches.get(sym[:-1],[])
            if len(cand)!=1 or cand[0]['kind'] not in ('stock','gold'):continue
            a=cand[0];old=prior(history_rows(a['id']),r['entry'])
            dist=math.sqrt(sum(((old[k]-a[k])/scale)**2 for k,scale in
                    [('rsi',15),('mom20',10),('hv',.25),('drawdown',15)]))
            samples.append(dict(symbol=a['symbol'],entry=r['entry'],exit=r['exit'],distance=round(dist,4),
                    prior_rsi=old['rsi'],prior_mom20=old['mom20'],return_pct=r['return_pct'],profit=r['profit'],
                    status='RESEARCH_ONLY'))
        except (ValueError,ArithmeticError,KeyError,AttributeError,TypeError):continue
    return sorted(samples,key=lambda x:x['distance'])

