import datetime as dt, json, os, stat
from pathlib import Path
P=Path('/var/lib/atlas-context/latest.json')
def read_context():
    try:
        with os.fdopen(os.open(P,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)) as f:
            s=os.fstat(f.fileno())
            if not stat.S_ISREG(s.st_mode) or s.st_mode&0o022 or s.st_size>4000000:raise ValueError()
            d=json.load(f)
        age=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(d['observed_at'])).total_seconds()
        if d['schema']!='atlas.context.1' or not 0<=age<=1800:raise ValueError()
        return d
    except (OSError,ValueError,KeyError,TypeError):return {'status':'UNAVAILABLE','sources':{}}
def integrate(d):
    c=read_context();d['live_context']=c
    lab=d.get('decision_lab',{}); alerts=[]
    for p in lab.get('positions',[]):
        if p['status'] in ('REVIEW_PROFIT','REVIEW_LOSS'):alerts.append({'symbol':p['symbol'],'type':p['status'],'quantity':p['quantity_scenario'],'price_irr':p['price_irr']})
    d['integrated_decision']={'status':'RESEARCH_ONLY','alerts':alerts,'review_candidates':lab.get('review_count',0),'external_context_ready':False,'reason':'External source semantics and contract terms require verification','decision':'NO_TRADE'}
