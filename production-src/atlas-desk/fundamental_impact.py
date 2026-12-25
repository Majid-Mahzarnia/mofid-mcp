"""Conditional research scenarios, never trade signals or measured causal effects."""
from collections import Counter
from ledger import amount, label, instant, check
from external_context import affects

KINDS=('free_usd','transfer_usd','gold')

def impacts(market, external, rates, now):
    profiles=external.get('exposures',[])
    if not isinstance(profiles,list): profiles=[]
    profiles=[p for p in profiles[:10000] if isinstance(p,dict) and isinstance(p.get('id'),str) and p.get('kind') in KINDS]
    counts=Counter((p['id'],p['kind']) for p in profiles)
    lookup={(p['id'],p['kind']):p for p in profiles}
    fresh={r['kind'] for r in rates if r['status']=='FRESH'}
    result=[]
    for asset in market:
        for kind in KINDS:
            row=dict(id=asset['id'],symbol=asset.get('symbol'),sector=asset.get('sector'),kind=kind,status='UNKNOWN',rise='UNKNOWN',fall='UNKNOWN',basis='CONDITIONAL_FUNDAMENTAL',confidence='UNVERIFIED',reason='NO_DOCUMENTED_EXPOSURE')
            try:
                p=lookup[asset['id'],kind];check(counts[asset['id'],kind]==1 and p['verified'] is True)
                source=label(p['source'],400); evidence=label(p['evidence'],400)
                check(instant(p['asof'])<=now<=instant(p['valid_to']))
                check(kind in fresh)
                # Explicit comparable net exposure, not inferred from sector names.
                net=amount(p['net_exposure']);check(p['unit']==('gram18' if kind=='gold' else 'USD'))
                check(p['scope']=='NET_AFTER_HEDGES')
                row.update(status='CONDITIONAL',rise='POSITIVE' if net>0 else 'NEGATIVE' if net<0 else 'NEUTRAL',fall='NEGATIVE' if net>0 else 'POSITIVE' if net<0 else 'NEUTRAL',source=source,evidence=evidence,asof=p['asof'],valid_to=p['valid_to'],confidence='UPSTREAM_ASSERTED',reason='OTHER_FACTORS_HELD_CONSTANT')
            except Exception:pass
            result.append(row)
    return result

def annotate_news(news,market):
    for row in news:
        row['impact']='UNKNOWN'
        row['impact_basis']='NO_VERIFIED_DIRECTIONAL_EVIDENCE'
        row['confidence']='UNVERIFIED'
        row['affected_sectors']=', '.join(sorted({str(a['sector']) for a in market if a.get('sector') is not None and affects(row,a.get('symbol'))}))
        row['operational_effect']='REVIEW_TRADING_STATUS' if row['category']!='خبر' else 'UNKNOWN'
    return news
