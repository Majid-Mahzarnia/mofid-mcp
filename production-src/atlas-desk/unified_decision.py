"""Read-only decision projection after all Desk safety gates."""
def project(data, session):
    if session.get('active') is not True:
        return []
    root=data['summary'][0]
    entries={r['id']:r for r in data.get('entries',[]) if 'id' in r}
    exits={r['id']:r for r in data.get('exits',[]) if 'id' in r}
    assets={r['id']:r for r in data.get('market',[])+data.get('options',[]) if 'id' in r}
    anomalies={r['id']:r for r in data.get('anomalies',[]) if 'id' in r}
    held={r['id'] for r in data.get('positions',[]) if r.get('quantity') and 'id' in r}
    out=[]
    for ident in sorted(set(assets)|set(entries)|set(exits)|held):
        a=assets.get(ident,{}); e=entries.get(ident,{}); x=exits.get(ident,{})
        evidence=anomalies.get(a.get('underlying',ident),{})
        warnings=list(evidence.get('warnings',[]))+list(a.get('warnings',[]))
        status='INSUFFICIENT_DATA'; reason='NO_VERIFIED_DECISION'
        if root.get('feed')=='FRESH' and root.get('market_status')=='FRESH':
            if ident in held and x.get('status') in ('REVIEW_EXIT','REVIEW_PROFIT','REVIEW_RISK','HOLD'):
                status=x['status'];reason='EXISTING_POSITION_REVIEW'
                if status=='HOLD' and warnings:status='REVIEW_RISK';reason='ANOMALY_REVIEW'
            elif warnings:status='REVIEW_RISK';reason='ANOMALY_REVIEW'
            elif e.get('status')=='BLOCKED':status='NOT_APPROVED';reason=e.get('reason','BLOCKED')
            elif e.get('status')=='REVIEW_ONLY' and root.get('market_evidence_gate')!='UNVERIFIED':
                status='REVIEW_INCREASE' if ident in held else 'REVIEW_BUY';reason=e.get('reason','DRAFT_REVIEW')
        elif root.get('feed') in ('CONFLICT','INVALID','STALE','UNVERIFIED'):
            status='NOT_APPROVED';reason='FEED_'+root['feed']
        row=dict(id=ident,symbol=a.get('symbol',x.get('symbol',e.get('symbol'))),status=status,reason=reason,asof=x.get('asof') or e.get('asof') or a.get('asof'),warnings=warnings,confidence='REVIEW_ONLY' if status.startswith('REVIEW') else 'UNKNOWN',decision='NO_TRADE',cost=None,quantity=None,limit=None,reserve=None)
        if status in ('REVIEW_BUY','REVIEW_INCREASE'):
            row.update({k:e.get(k) for k in ('cost','quantity','limit','reserve')})
        elif status in ('REVIEW_EXIT','REVIEW_PROFIT','REVIEW_RISK','HOLD') and x:
            row.update(cost=x.get('cost'),quantity=x.get('quantity'),estimated=x.get('estimated'))
        out.append(row)
    return out
