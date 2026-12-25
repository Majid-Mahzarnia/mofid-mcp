"""Offline normalized evidence validator; no broker mapping or trading authority."""
from datetime import datetime, date
from decimal import Decimal


def timestamp(value):
    t = datetime.fromisoformat(value)
    if t.utcoffset() is None:
        raise ValueError('timezone required')
    return t


def integer(v):
    if type(v) is not int or v <= 0:
        raise ValueError('positive integer required')
    return v


def inspect_market(contract, book, now, quantity, max_age=30):
    result = dict(status='UNKNOWN', decision='NO_TRADE', verified=False,
                  spread=None, bids=None, asks=None, missing=[], terms=None)
    if contract is None or book is None:
        result['missing'] = [k for k,v in [('contract',contract),('book',book)] if v is None]
        return result
    try:
        integer(quantity); integer(max_age)
        required = ('id','symbol','underlying','kind','strike','size','expiry','cash','physical')
        result['missing'] = [k for k in required if contract.get(k) is None]
        if result['missing']:
            return result
        for k in ('id','symbol','underlying'):
            if not isinstance(contract[k],str) or not contract[k].strip(): raise ValueError(k)
        if contract['kind'] not in ('call','put'): raise ValueError('kind')
        integer(contract['strike']); integer(contract['size'])
        for k in ('expiry','cash','physical'): date.fromisoformat(contract[k])
        if book['id'] != contract['id']: raise ValueError('contract mismatch')
        age = (now-timestamp(book['asof'])).total_seconds()
        if age < 0: raise ValueError('future')
        if age > max_age:
            result['status']='STALE'; return result
        sides={}
        for side in ('bids','asks'):
            rows=book.get(side)
            if rows is None:
                result['missing'].append(side); return result
            if type(rows) is not list or len(rows)>100: raise ValueError('levels')
            previous=None; depth=0; filled=0; value=0; count=0; counts_known=True
            for row in rows:
                p=integer(row['price']); q=integer(row['quantity'])
                n=row.get('orders')
                if n is None: counts_known=False
                else: count+=integer(n)
                if previous is not None and not (p<previous if side=='bids' else p>previous): raise ValueError('level order')
                previous=p; depth+=q; take=min(q,quantity-filled); filled+=take; value+=take*p
            sides[side]=dict(depth=depth,fillable=filled,complete=filled==quantity,
                             vwap=str(Decimal(value)/filled) if filled else None,
                             order_count=count if counts_known else None)
        if book['bids'] and book['asks']:
            spread=book['asks'][0]['price']-book['bids'][0]['price']
            if spread<=0: raise ValueError('locked or crossed')
            result['spread']=spread
        result.update(sides,terms={k:contract[k] for k in required},status='UNVERIFIED')
        return result
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
        result.update(status='INVALID',spread=None,bids=None,asks=None,terms=None)
        return result
