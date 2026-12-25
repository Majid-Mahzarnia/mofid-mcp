"""Attach contextual evidence without treating associations as independent votes."""
from ledger import instant, IR
from external_context import affects

def annotate(rows,data,now):
    assets={a['id']:a for a in data.get('market',[]) if 'id' in a}
    opts={a['id']:a for a in data.get('options',[]) if 'id' in a}
    for r in rows:
        ident=opts.get(r['id'],{}).get('underlying',r['id']); a=assets.get(ident,{})
        evidence=dict(r.get('evidence',{}))
        evidence.update(fundamental='UNKNOWN',history='UNKNOWN',news='UNKNOWN',sensitivity='UNKNOWN')
        for f in data.get('fundamental',[]):
            try:
                if f.get('id')==ident and f.get('status')=='CONDITIONAL' and instant(f['asof'])<=now<=instant(f['valid_to']):evidence['fundamental']='CONDITIONAL_ONLY'
            except (ValueError,TypeError,KeyError):pass
        for n in data.get('news',[]):
            try:
                if affects(n,a.get('symbol'),r.get('symbol')) and instant(n['published'])<=now and instant(n['published']).astimezone(IR).date()==now.astimezone(IR).date():evidence['news']='CONTEXT_ONLY'
            except (ValueError,TypeError,KeyError):pass
        if a.get('symbol') and any(x.get('symbol')==a['symbol'] and x.get('status')=='RESEARCH_ONLY' for x in data.get('similar',[])):evidence['history']='DESCRIPTIVE_ONLY'
        if any(x.get('id')==ident and x.get('status')=='RESEARCH_ONLY' and x.get('interpretation')=='ASSOCIATION_NOT_CAUSATION' for x in data.get('sensitivity',[])):evidence['sensitivity']='ASSOCIATION_ONLY'
        r['evidence']=evidence
        r['context_policy']='NO_ADDITIONAL_DIRECTIONAL_VOTES'
    return rows
