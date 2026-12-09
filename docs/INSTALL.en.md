# Deployment guide


> **Current snapshot (2026-12-09):** [live reconciliation](LIVE_SNAPSHOT_2026-12-09.md) and [16-tool contract](TOOL_CONTRACT.md). Canonical sanitized source is in production-src; src mirrors it. The earlier installation recipe alone does not cover all Auth Web and Scanner services; inspect config/systemd examples and restore private deployment configuration separately. Clean installation and integration tests remain unverified. No V2 upgrade or production deployment is part of this sync.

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

## Clean-host installation commands

The commands are a proposed recipe derived from the source, not a clean-host tested installer. Do not run against an existing production deployment. Stop on errors. A sudo-capable user is required.

### Step 1 — Install base packages

```bash
clear
sudo apt update
sudo apt install -y git python3 python3-venv snapd logrotate
sudo snap install chromium
git clone https://github.com/Majid-Mahzarnia/mofid-mcp.git
cd mofid-mcp
```

### Step 2 — Create identities and directories (fresh host)

```bash
clear
sudo groupadd --system mofid-browser
sudo useradd --system --user-group --create-home --home-dir /home/mofid-agent --shell /usr/sbin/nologin mofid-agent
sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin portfolio-mcp
sudo usermod -aG mofid-browser portfolio-mcp
sudo chmod 700 /home/mofid-agent
sudo install -d -m 755 /opt/mofid-agent /opt/portfolio-mcp
sudo install -d -o mofid-agent -g mofid-agent -m 700 /home/mofid-agent/reports /home/mofid-agent/reports/history /home/mofid-agent/refresh /home/mofid-agent/market
sudo loginctl enable-linger mofid-agent
sudo systemctl start "user@$(id -u mofid-agent).service"
```

### Step 3 — Copy source and install dependencies

```bash
clear
sudo cp -r src/mofid/. /opt/mofid-agent/
sudo cp -r src/mcp/. /opt/portfolio-mcp/
sudo python3 -m venv /opt/mofid-agent/venv
sudo python3 -m venv /opt/portfolio-mcp/venv
sudo /opt/mofid-agent/venv/bin/python -m pip install -r /opt/mofid-agent/requirements.txt
sudo /opt/portfolio-mcp/venv/bin/python -m pip install -r /opt/portfolio-mcp/requirements.txt
sudo chown -R root:root /opt/mofid-agent /opt/portfolio-mcp
```

### Step 4 — Authenticate and create the initial report

```bash
clear
agent_uid=$(id -u mofid-agent)
agent_run() {
  sudo -u mofid-agent -H env XDG_RUNTIME_DIR="/run/user/$agent_uid" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$agent_uid/bus" /opt/mofid-agent/venv/bin/python "/opt/mofid-agent/$1"
}
agent_run authenticate.py
agent_run check_auth.py
# Continue only after verifying successful authentication.
agent_run portfolio_final.py &&
agent_run export_history.py &&
agent_run build_report.py &&
agent_run validate_report.py
```
Complete authentication and challenges yourself. Provide a secure compatible interactive environment if graphical access is required. Keep report output private.

### Step 5 — Prepare log storage

```bash
clear
sudo install -d -o root -g root -m 755 /var/log/portfolio-agent
for name in mcp browser refresh tunnel; do
  sudo touch "/var/log/portfolio-agent/$name.log"
  sudo chown root:root "/var/log/portfolio-agent/$name.log"
  sudo chmod 600 "/var/log/portfolio-agent/$name.log"
done
sudo touch /var/log/portfolio-agent/audit.log
sudo chown portfolio-mcp:portfolio-mcp /var/log/portfolio-agent/audit.log
sudo chmod 600 /var/log/portfolio-agent/audit.log
```
Systemd opens service output files; only audit.log is written directly by portfolio-mcp.

### Step 6 — Install systemd configuration

```bash
clear
# Run from the repository root, on a fresh host only.
agent_uid=$(id -u mofid-agent)
for unit in mofid-browser.service mofid-refresh.service mofid-refresh.timer portfolio-mcp.service; do
  sed "s/user@999/user@$agent_uid/g; s@/run/user/999@/run/user/$agent_uid@g" "deployment/systemd/$unit.txt" |
  sudo awk '/^# \/etc\/systemd\/system\// {f=substr($0,3); sub(/\/[^/]+$/, "", d=f); system("mkdir -p " d); next} f {print > f}'
done
sudo systemctl daemon-reload
sudo systemd-analyze verify mofid-browser.service mofid-refresh.service mofid-refresh.timer portfolio-mcp.service
```

### Step 7 — Start and check services

```bash
clear
sudo systemctl enable --now mofid-browser.service
sudo systemctl enable --now portfolio-mcp.service
sudo systemctl status mofid-browser.service portfolio-mcp.service --no-pager
sudo stat -c '%a %U %G %n' /run/mofid-browser/browser.sock
sudo ss -ltnp | grep ':8000'
sudo tail -n 30 /var/log/portfolio-agent/browser.log
# Enable only after the initial report is validated.
sudo systemctl enable --now mofid-refresh.timer
sudo systemctl list-timers mofid-refresh.timer
sudo install -m 644 deployment/logrotate/portfolio-agent /etc/logrotate.d/portfolio-agent
sudo logrotate -d /etc/logrotate.d/portfolio-agent
```

### Step 8 — Private tunnel and ChatGPT connection

[Illustrated connection guide](CHATGPT.en.md)

### Step 9 — Monitoring and troubleshooting

[Log paths and examples](LOGS.en.md)
