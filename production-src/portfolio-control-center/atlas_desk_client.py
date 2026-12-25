import socket,json
SOCKET='/run/atlas-desk.sock'
def query(payload):
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(6)
            s.connect(SOCKET)
            s.sendall(json.dumps(payload,allow_nan=False).encode()+b'\n')
            raw=s.makefile('rb').readline(1000001)
            data=json.loads(raw)
            if data.get('schema')=='atlas.desk.1' and data.get('decision')=='NO_TRADE':return data
            return {'error':'INVALID_OR_DENIED'}
    except Exception:return {'error':'DESK_UNAVAILABLE'}
def register_desk(mcp,audited):
    @mcp.tool()
    @audited
    def get_atlas_desk(section:str='summary',q:str='',offset:int=0,limit:int=50)->dict:
        """Read only. summary includes session. Sections options_exposure allocation financial_trend summary stock_research decisions market unified sources portfolio options options_market options_ui entries exits protection credit predictions learning history similar news rates fundamental sensitivity risk anomalies daily positions fills orders unmatched operations services sectors timeline alerts. Prices IRR unless explicitly labeled otherwise. Requires panel permission."""
        return query(dict(section=section,q=q,offset=offset,limit=limit))
    @mcp.tool()
    @audited
    def atlas_desk_session(action:str,rev:int,budget:int|None=None,market:str|None=None,risk:str|None=None,alerts:bool|None=None,filters:dict|None=None)->dict:
        """Change research session only, with panel permission. start/update/mute/stop. Stop for بسه برای امروز. Use latest rev. Budget in toman. No trade operations."""
        if action not in ('start','update','mute','stop'):return {'error':'DENIED'}
        return query({k:v for k,v in locals().items() if v is not None})

