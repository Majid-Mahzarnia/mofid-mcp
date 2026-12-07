# Deployment guide

[فارسی](INSTALL.md)

1. Prepare an AMD64 Ubuntu host with systemd, Python, venv, Git, Chromium Snap and network access to Mofid. The export records an existing installation, not a minimum supported version.
2. Create separate system identities `mofid-agent`, `portfolio-mcp` and group `mofid-browser`. Keep the account home and financial reports mode 0700. Grant MCP only the browser socket group.
3. Install `src/mofid` under `/opt/mofid-agent` and `src/mcp` under `/opt/portfolio-mcp`, with separate virtual environments. Run each venv's `python -m pip install -r requirements.txt` in the corresponding directory.
4. Install Chromium Snap. Enable linger for mofid-agent and use its actual UID in systemd user-session paths; never assume UID 999 on a new host.
5. Run `authenticate.py` interactively as mofid-agent using its own HOME and runtime session. Enter credentials only at the trusted login origin; complete challenges yourself. Run `check_auth.py` to verify.
6. Create private `reports`, `reports/history`, `refresh` and `market` directories in the agent home. Run `portfolio_final.py`, `export_history.py`, `build_report.py`, then `validate_report.py` with the mofid-agent venv. Do not start automatic refresh before a valid initial report exists.
7. Review the exported systemd configuration snapshots; split base units and drop-ins into separate files, replace host-specific UID references, and create `/var/log/portfolio-agent` with a writable private audit.log owned by portfolio-mcp. Review the permissions of all log files.
8. Run `systemctl daemon-reload`; start mofid-browser and portfolio-mcp; verify their logs and socket mode 0660. Enable the refresh timer only after initial report validation. Install the supplied logrotate configuration after checking paths and ownership.
9. MCP listens on loopback port 8000, using streamable HTTP. Use a supported authenticated private tunnel; register it yourself and keep its runtime configuration private. The included root tunnel unit is an operational snapshot, not a universally safe default. Verify client authorization before allowing access.
10. In a compatible MCP client, register the private MCP endpoint and test `test_connection`, `browser_status`, `get_mofid_report`, `refresh_mofid_report` and `get_mofid_refresh_status`. Never treat `get_portfolio` as actual holdings; it returns demo values.

Installation has not been independently reproduced on a clean server.
