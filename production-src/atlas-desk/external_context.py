"""Conservative offline normalization; upstream verification is not independently established."""
from ledger import amount, label, instant, check, IR
from collections import defaultdict
import unicodedata

def norm(s):
    return ' '.join(unicodedata.normalize('NFKC',s).replace('ي','ی').replace('ك','ک').replace('\u200c',' ').split())

def context(src,now):
    groups=defaultdict(list); history={}; latest=[]; news={}; bad=0
    if not isinstance(src,dict):
        return [],[],{},1
    rate_rows, news_rows = src.get('rates',[]), src.get('news',[])
    if not isinstance(rate_rows,list):
        bad+=1; rate_rows=[]
    if not isinstance(news_rows,list):
        bad+=1; news_rows=[]
    for x in rate_rows[:20000]:
        try:
            k=x['kind'];check(k in ('free_usd','transfer_usd','gold'))
            at,end=instant(x['asof']),instant(x['valid_to']);val=amount(x['price'])
            check(at<=now and end>=at and val>0 and x['verified'] is True)
            unit=label(x['unit']);name=label(x['source']);check(unit==('IRR/gram18' if k=='gold' else 'IRR/USD'))
            groups[k].append(dict(kind=k,source=name,price=val,unit=unit,asof=x['asof'],valid_to=x['valid_to'],status='FRESH' if now<=end else 'STALE',quality='UPSTREAM_ASSERTED'))
        except Exception:bad+=1
    for k,rows in groups.items():
        rows.sort(key=lambda r:(instant(r['asof']),r['source'],r['price']))
        current=[r for r in rows if r['status']=='FRESH']; chosen=dict((current or rows)[-1]); daily=defaultdict(list)
        for r in rows:daily[instant(r['asof']).astimezone(IR).date().isoformat()].append(r)
        series={}; conflict=False
        for day,rs in daily.items():
            by=defaultdict(list)
            for r in rs:by[r['source']].append(r)
            # Never splice differing source histories or conflicting same-time quotes.
            if len(by)!=1 or len({r['price'] for r in rs if instant(r['asof'])==instant(rs[-1]['asof'])})!=1:
                conflict=True;continue
            series[day]=float(rs[-1]['price'])
        if len({r['price'] for r in current})>1:chosen['status']='CONFLICT';conflict=True
        if len({r['source'] for r in rows})!=1:conflict=True
        chosen['history_quality']='CONFLICT' if conflict else 'SINGLE_SOURCE'
        if not conflict:history[k]=series
        latest.append(chosen)
    for x in news_rows[:2000]:
        try:
            name=label(x['source']);title=label(x['title'],400);at=instant(x['published'])
            check(x['verified'] is True and at<=now and type(x['symbols']) is list and len(x['symbols'])<=40)
            symbols={norm(label(v)) for v in x['symbols']};check(all(symbols))
            day=at.astimezone(IR).date();key=(norm(title),day)
            category=next((k for k in ('توقف','بازگشایی','حراج','دامنه') if k in title),'خبر')
            if key not in news:news[key]=dict(title=title,source=name,published=x['published'],category=category,status='TODAY' if day==now.astimezone(IR).date() else 'ARCHIVE',symbol_set=sorted(symbols),importance='REVIEW' if category!='خبر' else 'NEWS',quality='UPSTREAM_ASSERTED',impact='UNVERIFIED_ANALYSIS',sources=[name])
            else:
                r=news[key];r['symbol_set']=sorted(set(r['symbol_set'])|symbols);r['sources']=sorted(set(r['sources'])|{name})
                if at<instant(r['published']):r['published']=x['published'];r['source']=name
        except Exception:bad+=1
    for r in news.values():r['symbols']=', '.join(r['symbol_set'])
    return latest,list(news.values()),history,bad

def affects(row,*symbols):
    return any(norm(s) in row.get('symbol_set',[]) for s in symbols if isinstance(s,str) and s)
