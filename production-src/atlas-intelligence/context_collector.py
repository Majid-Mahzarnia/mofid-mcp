import datetime as dt, json, os, tempfile, urllib.request, xml.etree.ElementTree as ET
from pathlib import Path
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**k):return None
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
SOURCES={'supervisor':('https://cdn.tsetmc.com/api/Msg/GetMsg','json'),'options':('https://cdn.tsetmc.com/api/Instrument/GetInstrumentOptionMarketWatch','json'),'news':('https://www.sena.ir/rss','rss'),'fx':('https://www.ice.ir/','html')}
def fetch(url,kind):
    with opener.open(urllib.request.Request(url,headers={'User-Agent':'ATLAS-Context/1.0','Accept':'application/json, application/xml, text/xml, text/html'}),timeout=12) as r:
        b=r.read(2000001)
    if len(b)>2000000:raise ValueError('SIZE_LIMIT')
    if kind=='json':
        obj=json.loads(b)
        if not isinstance(obj,(dict,list)):raise ValueError('SCHEMA')
        # Do not publish unverified fields or infer contract units.
        return {'status':'SCHEMA_REVIEW','keys':list(obj)[:30] if isinstance(obj,dict) else [],'records':len(obj) if isinstance(obj,list) else None}
    if kind=='rss':
        if b'<!DOCTYPE' in b.upper() or b'<!ENTITY' in b.upper():raise ValueError('XML_POLICY')
        root=ET.fromstring(b);items=root.findall('./channel/item')
        if not items:raise ValueError('RSS_EMPTY')
        return {'status':'HEADLINES_ONLY','items':[{'title':(x.findtext('title') or '')[:300],'published':(x.findtext('pubDate') or '')[:100]} for x in items[:25]]}
    return {'status':'PAGE_REACHABLE_RATE_UNVERIFIED'}
def main():
    d={'schema':'atlas.context.1','observed_at':dt.datetime.now(dt.timezone.utc).isoformat(),'status':'RESEARCH_ONLY','sources':{}}
    for name,(url,kind) in SOURCES.items():
        try: result=fetch(url,kind)
        except Exception as e:result={'status':'UNAVAILABLE','error':type(e).__name__}
        d['sources'][name]={'url':url,**result}
    p=Path('/var/lib/atlas-context/latest.json');fd,tmp=tempfile.mkstemp(dir=p.parent)
    try:
        with os.fdopen(fd,'w') as f:json.dump(d,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
        os.chmod(tmp,0o640);os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
if __name__=='__main__':main()
