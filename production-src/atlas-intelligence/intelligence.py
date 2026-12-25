from session_bridge import enrich as enrich_session
from execution import enrich_execution
from unified import enrich_unified
from live_context import integrate
from decision_engine import enrich_final
from advanced import enrich_advanced
import datetime as dt, json, math, os, sqlite3, statistics, tempfile, time
from pathlib import Path
from contextlib import closing
DB=Path('/home/mofid-agent/database/market.db')
OUT=Path('/var/lib/atlas-intelligence/latest.json')
def stamp(): return dt.datetime.now(dt.timezone.utc)
def age(s):
    try: return (stamp()-dt.datetime.fromisoformat(s.replace('Z','+00:00'))).total_seconds()
    except (ValueError,TypeError,AttributeError): return None
def metrics(rows):
    p=[float(x[1]) for x in rows if x[1] and x[1]>0]
    if len(p)<60:return None
    r=[b/a-1 for a,b in zip(p,p[1:])]; v=statistics.stdev(r[-20:])*math.sqrt(252)
    return {'momentum20':round(100*(p[-1]/p[-21]-1),2),'momentum60':round(100*(p[-1]/p[-60]-1),2),'volatility':round(v*100,2),'above_ma20':p[-1]>statistics.mean(p[-20:]),'last_candle':rows[-1][0],'rsi14':round(100-100/(1+sum(max(x,0) for x in r[-14:])/max(1e-12,sum(max(-x,0) for x in r[-14:]))),2),'drawdown20':round(100*(p[-1]/max(p[-20:])-1),2),'series':[round(x/p[-60]*100,2) for x in p[-60:]]}
def build(db):
    started=time.monotonic(); assets=[]
    for isin,symbol,group in db.execute('SELECT isin,symbol,asset_group FROM instruments'):
        rows=db.execute('SELECT candle_time,close FROM daily_candles WHERE isin=? AND adjusted=1 ORDER BY candle_time DESC LIMIT 61',(isin,)).fetchall()[::-1]
        m=metrics(rows); snap=db.execute('SELECT snapshot_time,last_price,closing_price,trade_value FROM market_snapshots WHERE isin=? ORDER BY snapshot_time DESC LIMIT 1',(isin,)).fetchone()
        assets.append({'isin':isin,'symbol':symbol,'group':group,'metrics':m,'quote':dict(zip(('time','last','close','value'),snap)) if snap else None,'status':'RESEARCH_ONLY' if m else 'INSUFFICIENT_HISTORY'})
    by={}
    for a in assets: by.setdefault(a['symbol'],[]).append(a)
    positions=[]
    for ts,s,q,mv,profit,raw in db.execute('SELECT snapshot_time,symbol,quantity,market_value,total_profit,raw_json FROM portfolio_snapshots WHERE snapshot_time=(SELECT max(snapshot_time) FROM portfolio_snapshots)'):
        p=json.loads(raw); matches=by.get(s,[]); a=matches[0] if len(matches)==1 else None
        cost=p.get('reported_cost_price'); net=p.get('net_sale_value'); ret=100*(net/cost-1) if isinstance(cost,(int,float)) and cost>0 and isinstance(net,(int,float)) else None
        alert='REVIEW_PROFIT' if ret is not None and ret>=6 else 'REVIEW_LOSS' if ret is not None and ret<=-3 else 'MONITOR'
        positions.append({'symbol':s,'quantity':q,'value_irr':mv,'return_percent':ret,'alert':alert,'snapshot_time':ts,'snapshot_age_seconds':age(ts),'market':a,'action':'REVIEW_ONLY','order_quantity':None,'order_price':None})
    return {'schema':'atlas.intelligence.1','generated_at':stamp().isoformat(),'duration_seconds':round(time.monotonic()-started,3),'decision':'NO_TRADE','assets':assets,'positions':positions,'coverage':{'instruments':len(assets),'history_ready':sum(a['metrics'] is not None for a in assets)},'unavailable':['verified_option_contract_terms','personal_trade_learning','news_and_fx','market_supervisor_messages','validated_trade_recommendations']}
def enrich(d,db):
    assets=d['assets']; candidates=[]
    for a in assets:
        m=a['metrics']; q=a['quote'] or {}
        if not m or not q.get('last') or not q.get('value') or a['group']!='EQUITY':continue
        score=m['momentum20']+0.35*m['momentum60']-0.25*m['volatility']+m['drawdown20']
        candidates.append({'symbol':a['symbol'],'isin':a['isin'],'score':round(score,2),'price_irr':q['last'],'quote_time':q['time'],'momentum':m['momentum20'],'risk':m['volatility'],'series':m['series'],'action':'RESEARCH_ONLY'})
    candidates.sort(key=lambda x:x['score'],reverse=True)
    d['watchlist']=candidates[:40]
    d['groups']={g:sum(a['group']==g for a in assets) for g in sorted({str(a['group']) for a in assets})}
    d['groups']['UNKNOWN']=sum(a['group'] is None for a in assets)
    d['breadth']={'positive':sum(a['metrics']['momentum20']>0 for a in assets if a['metrics']),'negative':sum(a['metrics']['momentum20']<0 for a in assets if a['metrics'])}
    for p in d['positions']:
        p['review_quantity']=p['quantity'] if p['alert']!='MONITOR' else None
        p['review_value_irr']=p['value_irr'] if p['alert']!='MONITOR' else None
    d['history_inventory']={'transactions':db.execute('SELECT count(*) FROM account_transactions').fetchone()[0],'orders':db.execute('SELECT count(*) FROM account_orders').fetchone()[0],'status':'UNRECONCILED'}
    d['options_inventory']=[{'symbol':a['symbol'],'group':a['group'],'quote':a['quote'],'metrics':a['metrics']} for a in assets if 'OPTION' in str(a['group']).upper() or 'اختیار' in str(a['group'])]
    d['operations']={'analysis_seconds':d['duration_seconds'],'symbols_per_second':round(len(assets)/max(.001,d['duration_seconds']),1)}

def main():
    with closing(sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
        db.execute('PRAGMA query_only=ON');db.execute('BEGIN'); d=build(db); enrich(d,db); enrich_advanced(d,db); enrich_final(d,db); integrate(d); enrich_unified(d); enrich_execution(d,db); enrich_session(d)
    fd,p=tempfile.mkstemp(dir=OUT.parent)
    try:
        with os.fdopen(fd,'w') as f: json.dump(d,f,ensure_ascii=False,allow_nan=False);f.flush();os.fsync(f.fileno())
        os.chmod(p,0o640);os.replace(p,OUT)
    finally:
        if os.path.exists(p):os.unlink(p)
    print('INTELLIGENCE:',d['coverage'],d['duration_seconds'],flush=True)
if __name__=='__main__':main()
