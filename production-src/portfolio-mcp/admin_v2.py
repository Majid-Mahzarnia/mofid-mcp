import socket
import json

def request(action, **fields):
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(30)
            s.connect("/run/atlas-admin/control.sock")

            s.sendall(json.dumps({
                "action": action,
                **fields
            }).encode() + b"\n")

            with s.makefile("rb") as f:
                return json.loads(f.readline(1048576))

    except Exception as exc:
        return {
            "status": "ERROR",
            "error_type": type(exc).__name__
        }

def register_admin_v2(mcp, audited):

    @mcp.tool()
    @audited
    def admin_broker_capabilities() -> dict:
        """Return ATLAS administration broker capabilities."""
        return request("capabilities")

    @mcp.tool()
    @audited
    def admin_source_inventory() -> dict:
        """List allowlisted TSETMC collector source files."""
        return request("source_inventory")

    @mcp.tool()
    @audited
    def admin_source_read(
        name: str,
        offset: int = 0,
        limit: int = 3000
    ) -> str:
        """Read a paginated allowlisted ATLAS source file."""

        result = request(
            "source_read",
            name=name,
            offset=offset,
            limit=limit
        )

        return json.dumps(
            result,
            ensure_ascii=False
        )

    @mcp.tool()
    @audited
    def admin_journal_summary(service: str) -> dict:
        """Return sanitized service error category counts."""
        return request(
            "journal_summary",
            service=service
        )

    @mcp.tool()
    @audited
    def admin_change_prepare(
        service: str,
        operation: str
    ) -> dict:
        """Prepare service operation requiring local root approval."""
        return request(
            "prepare",
            service=service,
            operation=operation
        )

    @mcp.tool()
    @audited
    def admin_change_status(request_id: str) -> dict:
        """Read status of a prepared administration request."""
        return request(
            "change_status",
            id=request_id
        )


    @mcp.tool()
    @audited
    def admin_unit_manage(
        service: str,
        operation: str,
        kind: str = "service"
    ) -> str:
        """Manage an allowlisted ATLAS service or timer.
        Operations: start, stop, restart, reset-failed.
        No arbitrary commands or protected infrastructure changes.
        """
        return json.dumps(
            request(
                "unit_manage",
                service=service,
                operation=operation,
                kind=kind
            ),
            ensure_ascii=False
        )


    @mcp.tool()
    @audited
    def admin_file_inventory() -> str:
        """List allowlisted source files and SHA256 hashes."""
        return json.dumps(request("file_inventory"), ensure_ascii=False)

    @mcp.tool()
    @audited
    def admin_backup_create(name: str) -> str:
        """Create an immutable backup of an allowlisted source file."""
        return json.dumps(request(
            "backup_create", name=name
        ), ensure_ascii=False)

    @mcp.tool()
    @audited
    def admin_backup_list() -> str:
        """List source backups and patch transaction records."""
        return json.dumps(request("backup_list"), ensure_ascii=False)

    @mcp.tool()
    @audited
    def admin_patch_prepare(
        name: str,
        expected_sha256: str,
        old: str,
        new: str
    ) -> str:
        """Prepare a unique exact-match source replacement.
        Does not modify the active source file.
        """
        return json.dumps(request(
            "patch_prepare",
            name=name,
            expected_sha256=expected_sha256,
            old=old,
            new=new
        ), ensure_ascii=False)

    @mcp.tool()
    @audited
    def admin_patch_apply(
        patch_id: str,
        expected_sha256: str
    ) -> str:
        """Apply a prepared patch after explicit approval.
        Does not restart services.
        """
        return json.dumps(request(
            "patch_apply",
            id=patch_id,
            expected_sha256=expected_sha256
        ), ensure_ascii=False)

    @mcp.tool()
    @audited
    def admin_patch_rollback(
        patch_id: str,
        expected_sha256: str
    ) -> str:
        """Restore the verified pre-patch source version."""
        return json.dumps(request(
            "patch_rollback",
            id=patch_id,
            expected_sha256=expected_sha256
        ), ensure_ascii=False)

    from admin_v4 import register_admin_v4
    register_admin_v4(mcp, audited)

    from admin_file_discovery import register_file_discovery
    register_file_discovery(mcp, audited)
