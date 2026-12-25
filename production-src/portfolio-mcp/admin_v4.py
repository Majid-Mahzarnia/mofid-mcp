"""FastMCP registration: return JSON strings for connector compatibility."""
import json,socket

def _call(action,params):
    try:
        if len(params)>260000: raise ValueError("REQUEST_LIMIT")
        p=json.loads(params)
        if not isinstance(p,dict): raise ValueError("PARAMS_OBJECT_REQUIRED")
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(25)
            s.connect("/run/atlas-admin-v4/control.sock")
            s.sendall(json.dumps({"action":action,"params":p},ensure_ascii=False).encode()+b"\n")
            data=s.makefile("rb").readline(110001)
        return json.dumps(json.loads(data),ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status":"ERROR","error_type":type(e).__name__})

def register_admin_v4(mcp,audited):
    @mcp.tool()
    @audited
    def admin_v4_capabilities() -> str:
        """Get installed v4 capabilities and explicit security boundaries."""
        return _call("capabilities","{}")
    @mcp.tool()
    @audited
    def admin_v4_inventory(section: str="system",offset: int=0,limit: int=30,package: str="") -> str:
        """Inventory: system, services, packages, updates, package_policy (package), processes, projects. For text sections limit <=3000; list <=100."""
        return _call("inventory",json.dumps(locals()))
    @mcp.tool()
    @audited
    def admin_v4_network(section: str="interfaces",offset: int=0,limit: int=3000) -> str:
        """Read interfaces, routing, routing6, listeners, connections, dns. No network changes."""
        return _call("network",json.dumps(locals()))
    @mcp.tool()
    @audited
    def admin_v4_service(service: str,op: str="status",kind: str="service") -> str:
        """Status/dependencies or start, stop, restart, reload, reset-failed of existing allowlisted project units."""
        return _call("service",json.dumps(locals()))
    @mcp.tool()
    @audited
    def admin_v4_workspace(params: str) -> str:
        """Transactional workspace. JSON op: list/read/search/mkdir/prepare/patch/apply/rollback/backup/restore_prepare/move_prepare/backups/integrity. Relative path, expected_sha256 (null for create), content, or id. No system paths."""
        return _call("workspace",params)
    @mcp.tool()
    @audited
    def admin_v4_git(path: str,op: str="status",offset: int=0,limit: int=3000,message: str="",paths: list[str] | None=None,name: str="") -> str:
        """Local workspace git: init/status/log/branches/tags/diffstat/commit (message and explicit paths)/branch_create/tag_create (name). No remote or fetch."""
        return _call("git",json.dumps(locals()))
    @mcp.tool()
    @audited
    def admin_v4_logs(service: str,minutes: int=60,kind: str="service") -> str:
        """Read aggregate journal error counts; raw log lines never disclosed."""
        return _call("log",json.dumps(locals()))
    @mcp.tool()
    @audited
    def admin_v4_audit(offset: int=0,limit: int=20) -> str:
        """Paginated administration audit metadata."""
        return _call("audit",json.dumps(locals()))
    @mcp.tool()
    @audited
    def admin_v4_job(params: str) -> str:
        """Job JSON op submit/status/cancel; submit action inventory/network/log plus params object; status/cancel id."""
        return _call("job",params)
    @mcp.tool()
    @audited
    def admin_v4_update(params: str) -> str:
        """Owner-signed update JSON op baseline/begin/chunk/seal/status/approve/cancel. Approval signature must be signed offline by owner."""
        return _call("update",params)
