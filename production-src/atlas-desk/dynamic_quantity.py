"""Reduce existing drafts using verified book and fee; never enlarge."""
from ledger import fee, walk, fresh, IR
from evidence_fusion import number

def resize(row, contract, room, now):
    try:
        if contract.get('verified') is not True or not fresh(contract['asof'],now,30):return False
        q,size,tick=map(number,(row['quantity'],contract['size'],contract['tick']))
        if min(q,size,tick)<=0 or q!=int(q):return False
        buy,_=fee(contract['fee'],now.astimezone(IR).date())
        bids,asks=contract['bids'],contract['asks']
        walk(bids,'bid',1);walk(asks,'ask',1)
        if not bids or not asks or bids[0][0]>=asks[0][0]:return False
        if any(p%tick for p,v in bids+asks):return False
        if (asks[0][0]-bids[0][0])*100>asks[0][0]*3:return False
        room=min(number(room),number(row['reserve']))
        depth=0;n=0
        for price,qty in asks:
            if price>number(row['limit']) or price*100>bids[0][0]*103:break
            depth+=qty;n=max(n,min(int(q),depth,int(room//(price*size*buy))))
        n=min(n,sum(v for p,v in bids if p*100>=asks[0][0]*97))
        if n<=0:return False
        w=walk(asks,'ask',n)
        reserve=w['limit']*size*buy*n
        if not w['complete'] or reserve>room:return False
        row.update(quantity=n,limit=w['limit'],cost=w['value']*size*buy,reserve=reserve,quantity_adjusted=n<q)
        return True
    except (ValueError,TypeError,KeyError,ArithmeticError,IndexError):return False
