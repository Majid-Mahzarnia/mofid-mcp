"""Read-only local MCP discovery and health checks; no authentication material."""
import json,urllib.request,time,subprocess
from pathlib import Path
EXPECTED_V4={"admin_v4_capabilities","admin_v4_inventory","admin_v4_network","admin_v4_service","admin_v4_workspace","admin_v4_git","admin_v4_logs","admin_v4_audit","admin_v4_job","admin_v4_update"}
def active(unit):
    return subprocess.run(["/usr/bin/systemctl","is-active","--quiet",unit],timeout=10).returncode==0
def rpc(url,method,params=None):
    data=json.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":params or {}}).encode()
    req=urllib.request.Request(url,data=data,headers={"Content-Type":"application/json","Accept":"application/json, text/event-stream","MCP-Protocol-Version":"2025-03-26"})
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req,timeout=5) as res:
        raw=res.read(2*1024*1024).decode()
    if raw.lstrip().startswith("{"): obj=json.loads(raw)
    else:
        obj=next(json.loads(x[5:].strip()) for x in raw.splitlines() if x.startswith("data:") and '"id"' in x)
    if "error" in obj: raise RuntimeError("MCP_RPC_ERROR")
    return obj["result"]
def discover():
    for url in ("http://127.0.0.1:8000/mcp","http://127.0.0.1:8000/mcp/"):
        try:
            r=rpc(url,"tools/list"); names={x["name"] for x in r["tools"]}
            if names and not r.get("nextCursor"): return url,names
        except Exception: pass
    raise RuntimeError("MCP_TOOL_LIST_UNAVAILABLE")
def check(previous,require_v4=True,seconds=60):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        try:
            if not all(active(x) for x in ("portfolio-mcp.service","portfolio-tunnel.service","atlas-admin.service") + (("atlas-admin-v4.service",) if require_v4 else ())):
                raise RuntimeError("UNIT_NOT_ACTIVE")
            url,names=discover()
            if not previous<=names: raise RuntimeError("TOOL_REGRESSION")
            if require_v4:
                if not EXPECTED_V4<=names: raise RuntimeError("V4_TOOLS_MISSING")
                obj=rpc(url,"tools/call",{"name":"admin_v4_capabilities","arguments":{}})
                texts=[x["text"] for x in obj.get("content",[]) if x.get("type")=="text"]
                if not texts: raise RuntimeError("V4_CALL_FAILED")
                parsed=json.loads(texts[0])
                if parsed.get("status")!="OK" or not parsed.get("version"): raise RuntimeError("V4_CALL_FAILED")
            return names
        except Exception: time.sleep(2)
    raise RuntimeError("HEALTH_CHECK_FAILED")
if __name__=="__main__":
    import sys
    p=Path(sys.argv[2])
    if sys.argv[1]=="capture":
        _,names=discover()
        p.write_text(json.dumps(sorted(names)))
        print("BASELINE MCP TOOLS:",len(names))
    elif sys.argv[1]=="verify":
        names=check(set(json.loads(p.read_text())),sys.argv[3]=="v4")
        print("MCP TOOLS VERIFIED:",len(names))
