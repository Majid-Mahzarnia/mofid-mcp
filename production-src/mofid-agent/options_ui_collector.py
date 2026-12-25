"""Read-only adapter for an already opened Mofid options tab (sync Playwright).
No navigation, authentication, requests, persistence or order actions.
"""
TRADES = dict(zip('نماد|نوع|مبدا|حجم انجام شده|قیمت|زمان|کپی'.split('|'), 'symbol trade_type origin quantity_raw price_raw time_raw copy'.split()))
POSITIONS = dict(zip('قرارداد|نوع موقعیت|تعداد موقعیت باز|قیمت میانگین|تعداد موقعیت توثیق نشده|تعداد موقعیت توثیق شده|بلوکه وجه تضمین|تاریخ سررسید|مانده تا سررسید|تسویه نقدی|وضعیت تسویه نقدی|تسویه فیزیکی|وضعیت تسویه فیزیکی'.split('|'), 'contract position_type open_quantity_raw average_price_raw unpledged_raw pledged_raw margin_raw expiry_raw remaining_raw cash_settlement_raw cash_status physical_settlement_raw physical_status'.split()))
GRIDS = {'trades': ('TODAY_TRADES-mofid-grid', TRADES), 'positions': ('ORDER_POSITION-mofid-grid', POSITIONS)}
EMPTY = 'اطلاعاتی برای نمایش وجود ندارد'
def norm(s):
    return ' '.join(s.replace('ي','ی').replace('ك','ک').replace('\u200c',' ').split())
def normalize_grid(kind, snapshot):
    _, mapping = GRIDS[kind]
    result = dict(status='NOT_RECEIVED', source_status='UNKNOWN', rows=None, complete=False)
    if not snapshot or not snapshot.get('visible') or snapshot.get('busy'):
        return result
    headers = [norm(h) for h in snapshot.get('headers', [])]
    expected = {norm(k):v for k,v in mapping.items()}
    # Observed DIV grid can show an empty message without semantic headers.
    if snapshot.get('empty') and not headers and snapshot.get('rows') == []:
        return dict(result, status='UI_EMPTY')
    if len(headers)!=len(expected) or set(headers)!=set(expected):
        return dict(result, status='SCHEMA_UNKNOWN')
    rows = snapshot.get('rows')
    if not isinstance(rows,list): return result
    if snapshot.get('empty'):
        return dict(result,status='UI_EMPTY' if not rows else 'UI_CONFLICT')
    if not rows: return result
    out=[]
    for row in rows:
        if not isinstance(row,list) or len(row)!=len(headers) or not all(isinstance(v,str) for v in row):
            return dict(result,status='SCHEMA_UNKNOWN')
        item={expected[h]:v.strip() for h,v in zip(headers,row) if expected[h]!='copy'}
        if kind=='trades': item.update(execution_id='UNKNOWN',order_id=None)
        out.append(item)
    return dict(result,status='UI_ROWS_UNVERIFIED',rows=out)

# Generic DOM selectors are provisional until real DOM markup is observed.
DOM = '''el => {
 const visible = x => !!x.getClientRects().length && getComputedStyle(x).visibility !== 'hidden';
 const all = (root,sel) => Array.from(root.querySelectorAll(sel)).filter(visible);
 const headers = all(el,'th,[role=columnheader]').map(x=>x.innerText.trim());
 const empty = all(el,'*').some(x=>x.innerText && x.innerText.trim()==='اطلاعاتی برای نمایش وجود ندارد');
 const rows = all(el,'tbody tr,[role=row]').map(r=>all(r,'td,[role=gridcell]').map(c=>c.innerText.trim())).filter(r=>r.length && !r.includes('اطلاعاتی برای نمایش وجود ندارد'));
 return {visible:visible(el),busy:el.getAttribute('aria-busy')==='true'||all(el,'[aria-busy=true],[role=progressbar]').length>0,headers,rows,empty};
}'''
def collect_open_tab(page, kind):
    grid_id,_=GRIDS[kind]
    from urllib.parse import urlsplit
    url=urlsplit(page.url)
    if url.scheme!='https' or url.hostname!='tg.mofidonline.com' or url.port not in (None,443):
        return normalize_grid(kind,None)
    try:
        grid=page.locator('#'+grid_id)
        if grid.count()!=1: return normalize_grid(kind,None)
        return normalize_grid(kind,grid.evaluate(DOM,timeout=3000))
    except Exception:
        return normalize_grid(kind,None)
