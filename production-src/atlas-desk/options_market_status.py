"""Unverified market evidence: display only, fail closed for entry review."""
from options_market_evidence import inspect_market
from liquidity import book_metrics
from historical_liquidity import depth_change

def market_rows(payload, now):
    if not isinstance(payload,dict) or payload.get('schema')!='atlas.options-market.1' or payload.get('verified') is not False:
        return [dict(status='NOT_RECEIVED',verified=False,decision='NO_TRADE')]
    items=payload.get('items')
    if type(items) is not list or not 1<=len(items)<=500:
        return [dict(status='INVALID',verified=False,decision='NO_TRADE')]
    rows=[]; seen=set()
    for item in items:
        try:
            c=item['contract']; ident=c['id']
            if not isinstance(ident,str) or not 1<=len(ident)<=128 or ident in seen: raise ValueError()
            seen.add(ident)
            r=inspect_market(c,item.get('book'),now,item['quantity'])
            r['liquidity']=book_metrics(item.get('book'),now) if r['status']=='UNVERIFIED' else {'status':'UNKNOWN','verified':False}
            r['depth_dynamics']=depth_change(item.get('previous_book'),item.get('book'),now) if r['status']=='UNVERIFIED' else {'status':'UNKNOWN'}
            rows.append(dict(id=ident,quantity=item['quantity'] if type(item['quantity']) is int else None,**r))
        except (TypeError,KeyError,ValueError,AttributeError):
            return [dict(status='INVALID',verified=False,decision='NO_TRADE')]
    return rows

def attach_market_status(data,payload,now):
    data['options_market']=market_rows(payload,now)
    # This feed has no verified source mapping; it cannot authorize entry review.
    data['entries']=[]
    data['summary'][0]['review']=0
    data['summary'][0]['market_evidence_gate']='UNVERIFIED'
    data['risk'].append(dict(kind='options',status='BLOCKED',reason='LIVE_MARKET_EVIDENCE_UNVERIFIED',decision='NO_TRADE'))
