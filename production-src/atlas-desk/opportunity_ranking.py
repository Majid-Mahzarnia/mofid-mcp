"""Rank existing review drafts only; no order creation or quantity expansion."""
from collections import Counter
from datetime import date
from evidence_fusion import number, apply
from ledger import IR, fresh
from concentration import audit
from dynamic_quantity import resize

ENTRY=('REVIEW_BUY','REVIEW_INCREASE')

def reject(row,reason):
    row.update(status='NOT_APPROVED',reason=reason,cost=None,quantity=None,limit=None,reserve=None,confidence='UNKNOWN')

def rank_and_allocate(rows,data,session,now):
    opts={x['id']:x for x in data.get('options',[]) if 'id' in x}
    counts=Counter(x['id'] for x in data.get('options',[]) if 'id' in x)
    today=now.astimezone(IR).date()
    candidates=[]; other=[]
    row_counts=Counter(r["id"] for r in rows)
    for r in rows:
        if r['status'] not in ENTRY:
            other.append(r);continue
        try:
            o=opts[r['id']]
            score=number(o['score']); deadline=date.fromisoformat(o['deadline'])
            if row_counts[r['id']]!=1 or counts[r['id']]!=1 or not 0<=score<=100 or deadline<=today or not fresh(o.get('asof'),now,30):raise ValueError()
            if o.get('verified') is not True or not o.get('underlying') or o.get('kind') not in ('call','put'):raise ValueError()
            # Validate every candidate, not just those needing budget reduction.
            if not resize(r,o,r['reserve'],now):
                reject(r,'BOOK_OR_FEE_INVALID');other.append(r);continue
            r.update(ranking_score=score,ranking_basis='EXISTING_OPTION_SCORE',days_to_exit=(deadline-today).days,underlying=o['underlying'])
            candidates.append(r)
        except (ValueError,ArithmeticError,KeyError,TypeError):
            reject(r,'RANKING_EVIDENCE_UNKNOWN');other.append(r)
    candidates.sort(key=lambda r:(-r['ranking_score'],-r['days_to_exit'],r['id']))
    for i,r in enumerate(candidates,1):r['opportunity_rank']=i
    # Reserve only after both audits succeed; use copies for trial checks.
    accepted=[]
    for r in candidates:
        trial=[dict(x) for x in accepted]+[dict(r)]
        result=apply(trial,data,session,now)[-1]
        if result['status'] not in ENTRY and result.get('reason')=='CAPITAL_UNAVAILABLE':
            room=result.get('allocation_remaining')
            if room is not None and resize(r,opts[r['id']],room,now):
                result=apply([dict(x) for x in accepted]+[dict(r)],data,session,now)[-1]
        if result['status'] in ENTRY and session.get('concentration') is not None:
            result=audit([dict(x) for x in accepted]+[dict(result)],data,session)[-1]
            if result.get('reason')=='CONCENTRATION_LIMIT':
                room=result.get('concentration_room_irr')
                if room is not None and resize(r,opts[r['id']],room,now):
                    result=apply([dict(x) for x in accepted]+[dict(r)],data,session,now)[-1]
                    if result['status'] in ENTRY:result=audit([dict(x) for x in accepted]+[result],data,session)[-1]
        r.update(result)
        if r['status'] in ENTRY:accepted.append(r)
    return apply(candidates+other,data,session,now)
