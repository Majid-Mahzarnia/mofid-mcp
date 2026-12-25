import datetime as dt, math
from decision_engine import age, positive

def enrich_unified(d):
    lab=d.get('decision_lab',{}); context=d.get('live_context',{}).get('sources',{})
    assets={a['isin']:a for a in d['assets']}; held={p['symbol'] for p in d['positions']}
    rows=[]
    for r in lab.get('candidates',[]):
        a=assets.get(r['isin'],{}); q=a.get('quote') or {}; m=a.get('metrics') or {}; e=r['evidence']
        gates={'fresh_quote':0<=age(q.get('time'))<=900,'historical_evidence':e['samples']>=20 and e['win_lower_bound']>.5 and (e['mean_net_percent'] or 0)>0,'trend':bool(m.get('above_ma20')) and (m.get('momentum20') or 0)>0,'observed_turnover':positive(q.get('value')),'not_held':r['symbol'] not in held}
        rows.append({**r,'gates':gates,'status':'REVIEW_CANDIDATE' if all(gates.values()) else 'WAIT','failed_gates':[k for k,v in gates.items() if not v],'turnover_irr':q.get('value'),'volatility_percent':m.get('volatility')})
    rows.sort(key=lambda r:(r['status']=='REVIEW_CANDIDATE',r['evidence']['win_lower_bound'],r['evidence']['mean_net_percent'] or -999),reverse=True)
    d['unified']={'status':'RESEARCH_ONLY','decision':'NO_TRADE','candidates':rows,'positions':lab.get('positions',[]),'options':lab.get('options',[]),'sources':{k:v.get('status') for k,v in context.items()},'eligible_count':sum(r['status']=='REVIEW_CANDIDATE' for r in rows),'allocation_policy':{'max_positions':5,'max_fraction':.2,'turnover_fraction':.001,'assumed_entry_cost':.0075,'risk_fraction':.01},'limitations':['NO_VERIFIED_FX_RATE','NO_VERIFIED_OPTION_FEED','NO_EXECUTION_VALIDATION','NO_GUARANTEED_RETURN']}
