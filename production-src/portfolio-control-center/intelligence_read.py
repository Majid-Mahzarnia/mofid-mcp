import json, os, stat, datetime as dt
P='/var/lib/atlas-intelligence/latest.json'
def read_intelligence():
    try:
        with os.fdopen(os.open(P,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'r') as f:
            s=os.fstat(f.fileno())
            if not stat.S_ISREG(s.st_mode) or s.st_mode&0o022 or s.st_size>16*1024*1024:raise ValueError('FILE_POLICY')
            d=json.load(f)
        if d['schema']!='atlas.intelligence.1' or d['decision']!='NO_TRADE':raise ValueError('CONTRACT')
        age=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(d['generated_at'])).total_seconds()
        d['status']='FRESH_RESEARCH' if 0<=age<=300 else 'STALE';d['age_seconds']=age
        return d
    except (OSError,ValueError,KeyError,TypeError):return {'status':'UNAVAILABLE','decision':'NO_TRADE'}
def register_intelligence(mcp):
    @mcp.tool()
    def get_atlas_intelligence(offset:int=0,limit:int=50)->dict:
        """Read cached research and portfolio alerts; no order actions."""
        d=read_intelligence();a=d.pop('assets',[]);d['assets']=a[max(0,offset):max(0,offset)+max(1,min(100,limit))];return d
