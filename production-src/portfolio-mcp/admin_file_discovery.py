import socket,json
def call(action,params):
    try:
        data=json.dumps({"action":action,"params":params}).encode()+b"\n"
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(20);s.connect("/run/atlas-file-discovery/control.sock");s.sendall(data)
            raw=s.makefile("rb").readline(64001)
        return json.dumps(json.loads(raw),ensure_ascii=False)
    except Exception as e:return json.dumps({"status":"ERROR","error_type":type(e).__name__})
def register_file_discovery(mcp,audited):
    @mcp.tool()
    @audited
    def admin_file_discovery_capabilities() -> str:
        """Read discovery capabilities and security boundaries."""
        return call("capabilities",{})
    @mcp.tool()
    @audited
    def admin_file_find_recent(path: str="/",minutes: int=60,query: str="",limit: int=30) -> str:
        """Read-only recent file metadata search, bounded to same filesystem; protected paths, large files and symlinks excluded. No file content read."""
        return call("find",{"path":path,"minutes":minutes,"query":query,"limit":limit})
    @mcp.tool()
    @audited
    def admin_file_read_approved(path: str,offset: int=0,limit: int=3000) -> str:
        """Read an exact existing file only after independent local root approval, with hash and expiry verification. No file movement."""
        return call("read",{"path":path,"offset":offset,"limit":limit})
