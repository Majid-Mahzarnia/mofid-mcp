#!/usr/bin/env bash
# Install only on a dedicated, fresh Ubuntu systemd host.
set -Eeuo pipefail
umask 077
export SYSTEMD_PAGER=cat GIT_PAGER=cat
trap 'echo "INSTALL FAILED at line $LINENO; inspect logs, do not blindly rerun." >&2' ERR
die(){ echo "ERROR: $*" >&2; exit 1; }
[[ $EUID -eq 0 ]] || die "Run using sudo."
cd "$(dirname "$(readlink -f "$0")")"
[[ -f production-src/portfolio-mcp/server.py ]] || die "Clone the whole repository first."
source /etc/os-release
[[ $ID == ubuntu && $(ps -p 1 -o comm=) == systemd ]] || die "Ubuntu with systemd required."
components=(mofid-agent mofid-auth-web portfolio-mcp portfolio-cli portfolio-research portfolio-status)
units=(mofid-browser mofid-market mofid-refresh portfolio-mcp portfolio-status portfolio-wal-keeper portfolio-research portfolio-universe portfolio-fundamental portfolio-quality portfolio-validation portfolio-backup portfolio-backtest)
timers=(mofid-market mofid-refresh portfolio-status portfolio-research portfolio-universe portfolio-fundamental portfolio-quality portfolio-backup portfolio-validation portfolio-backtest)
agent_run(){
  local uid
  uid=$(id -u mofid-agent)
  runuser -u mofid-agent -- env HOME=/home/mofid-agent XDG_RUNTIME_DIR="/run/user/$uid" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" /opt/mofid-agent/venv/bin/python "$@"
}
login(){
  [[ -x /opt/mofid-agent/venv/bin/python && -t 0 ]] || die "Install first; interactive terminal required."
  systemctl stop mofid-market.timer mofid-refresh.timer
  for u in mofid-market mofid-refresh; do
    [[ $(systemctl show -p ActiveState --value "$u.service") == inactive ]] || die "$u not inactive; retry when finished."
  done
  systemctl stop portfolio-mcp.service mofid-browser.service
  trap 'systemctl start mofid-browser.service portfolio-mcp.service || true' EXIT
  agent_run /opt/mofid-agent/authenticate.py
  for f in portfolio_final.py export_history.py build_report.py validate_report.py; do
    agent_run "/opt/mofid-agent/$f"
  done
  systemctl start mofid-browser.service portfolio-mcp.service
  trap - EXIT
  for i in $(seq 1 30); do
    if [[ -S /run/mofid-browser/browser.sock ]] && [[ $(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:8000/mcp || true) == 406 ]]; then break; fi
    sleep 1
  done
  portfolio report | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d.get("status")=="OK" and d.get("mode")=="REAL_CACHED_REPORT", "Real report unavailable"'
  systemctl enable --now mofid-market.timer mofid-refresh.timer
  echo "BROKER_REPORT: VERIFIED; COLLECTION_TIMERS: ENABLED"
}
credentials(){
  [[ -x /opt/mofid-agent/venv/bin/python && -t 0 ]] || die "Install first; interactive terminal required."
  install -d -m 700 /etc/credstore.encrypted
  for n in mofid-username mofid-password; do [[ ! -e /etc/credstore.encrypted/$n ]] || die "Existing credential: $n"; done
  tmp=$(mktemp -d /etc/credstore.encrypted/.mofid-XXXXXX)
  trap 'rm -rf -- "$tmp"' EXIT
  for n in mofid-username mofid-password; do
    read -rsp "$n: " secret; echo
    [[ -n $secret ]] || die "Empty credential."
    printf '%s' "$secret" | systemd-creds encrypt --name="$n" - "$tmp/$n"
    unset secret
  done
  for n in mofid-username mofid-password; do mv "$tmp/$n" "/etc/credstore.encrypted/$n"; done
  install -d -m 755 /etc/systemd/system/mofid-browser.service.d
  cat >/etc/systemd/system/mofid-browser.service.d/credentials.conf <<'EOF'
[Service]
LoadCredentialEncrypted=mofid-username:/etc/credstore.encrypted/mofid-username
LoadCredentialEncrypted=mofid-password:/etc/credstore.encrypted/mofid-password
EOF
  systemctl daemon-reload
  systemctl restart mofid-browser.service portfolio-mcp.service
  echo "ENCRYPTED_CREDENTIALS: CONFIGURED"
}
authweb(){
  [[ -x /opt/mofid-agent/venv/bin/python && -t 0 ]] || die "Install first; interactive terminal required."
  [[ ! -e /etc/portfolio/auth-url.env && ! -e /etc/mofid-auth-web ]] || die "Existing authentication configuration."
  read -rp "Trusted HTTPS origin (https://your-private-host/): " origin
  read -rp "Trusted full-chain TLS certificate path: " cert
  read -rp "TLS private key path: " key
  [[ -f $cert && -f $key ]] || die "TLS files missing."
  host=$(python3 - "$origin" <<'PY'
import sys
from urllib.parse import urlsplit
p=urlsplit(sys.argv[1])
assert p.scheme=="https" and p.hostname and not p.username and not p.password
assert p.port in (None,443) and p.path in ("","/") and not p.query and not p.fragment
assert all(c.isascii() and (c.isalnum() or c in ".-") for c in p.hostname)
assert not any(c.isspace() for c in sys.argv[1])
print(p.hostname)
PY
)
  openssl x509 -in "$cert" -checkend 0 -noout
  if [[ $host =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    openssl x509 -in "$cert" -noout -checkip "$host"
  else
    openssl x509 -in "$cert" -noout -checkhost "$host"
  fi
  [[ $(openssl x509 -in "$cert" -pubkey -noout) == "$(openssl pkey -in "$key" -pubout)" ]] || die "TLS key mismatch."
  [[ -z $(ss -H -ltn 'sport = :443') ]] || die "TCP 443 already in use."
  echo "Auth Web binds all IPv4 interfaces. Restrict 443 via your firewall/VPN before enabling."
  read -rp "Confirm trusted TLS and restricted network access (YES): " answer
  [[ $answer == YES ]] || die "Cancelled."
  install -d -m 750 -o root -g mofid-auth-web /etc/mofid-auth-web /etc/mofid-auth-web/ssl
  install -m 640 -o root -g mofid-auth-web "$cert" /etc/mofid-auth-web/ssl/server.crt
  install -m 640 -o root -g mofid-auth-web "$key" /etc/mofid-auth-web/ssl/server.key
  python3 - <<'PY'
import getpass,hashlib,secrets,json,os,grp
with open("/dev/tty","r") as tty:
    print("Separate Auth Web username: ",end="",flush=True)
    u=tty.readline().strip()
p=getpass.getpass("Unique Auth Web password (16+ characters): ")
assert u and ":" not in u and len(p)>=16 and p==getpass.getpass("Repeat password: ")
s=secrets.token_bytes(32); n=600000
fd=os.open("/etc/mofid-auth-web/basic-auth.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o640)
with os.fdopen(fd,"w") as f:
    json.dump(dict(username=u,salt=s.hex(),iterations=n,digest=hashlib.pbkdf2_hmac("sha256",p.encode(),s,n).hex()),f)
os.chown("/etc/mofid-auth-web/basic-auth.json",0,grp.getgrnam("mofid-auth-web").gr_gid)
PY
  install -d -m 700 /etc/portfolio
  printf 'PORTFOLIO_AUTH_URL=%s\n' "$origin" >/etc/portfolio/auth-url.env
  chmod 600 /etc/portfolio/auth-url.env
  systemctl restart portfolio-mcp.service
  systemctl enable --now mofid-auth-web.service
  echo "AUTH_WEB: ENABLED; verify trusted TLS from client before entering credentials."
}
case "$*" in
  --login) login; exit;;
  --credentials) credentials; exit;;
  --auth-web) authweb; exit;;
  --help) echo "sudo bash install.sh [--login|--credentials|--auth-web]"; exit;;
  "") ;;
  *) die "Unknown option.";;
esac
echo "========== 01 - PREFLIGHT =========="
[[ -t 0 ]] || die "Interactive terminal required."
for c in "${components[@]}"; do [[ ! -e /opt/$c ]] || die "Existing /opt/$c"; done
for u in mofid-agent portfolio-mcp mofid-auth-web; do ! id "$u" >/dev/null 2>&1 || die "Existing user $u"; done
for g in mofid-agent portfolio-mcp mofid-auth-web mofid-browser mofid-auth-ipc; do ! getent group "$g" >/dev/null || die "Existing group $g"; done
for p in /home/mofid-agent /etc/portfolio /etc/mofid-auth-web /var/log/portfolio-agent /var/backups/portfolio /usr/local/bin/portfolio /etc/tmpfiles.d/mofid-auth.conf; do [[ ! -e $p ]] || die "Existing $p"; done
for d in research universe fundamental quality validation status; do [[ ! -e /var/lib/portfolio-$d ]] || die "Existing state $d"; done
for u in "${units[@]}" mofid-auth-web portfolio-tunnel; do
  for ext in service timer; do [[ ! -e /etc/systemd/system/$u.$ext && ! -e /etc/systemd/system/$u.$ext.d ]] || die "Existing unit $u.$ext"; done
done
[[ -z $(ss -H -ltn 'sport = :8000') ]] || die "TCP 8000 already in use."
echo "This installs packages, service users, local databases and timers. It does not expose MCP or enroll a tunnel."
read -rp "Dedicated fresh host? Type YES to install: " consent
[[ $consent == YES ]] || die "Cancelled."
echo "========== 02 - DEPENDENCIES =========="
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y python3 python3-venv python3-pip git ca-certificates curl snapd sqlite3 openssl iproute2 dbus-user-session logrotate
systemctl enable --now snapd.socket
snap wait system seed.loaded
snap list chromium >/dev/null 2>&1 || snap install chromium
echo "========== 03 - IDENTITIES AND SOURCE =========="
groupadd --system mofid-browser
groupadd --system mofid-auth-ipc
useradd --system --user-group --create-home --home-dir /home/mofid-agent --shell /usr/sbin/nologin mofid-agent
useradd --system --user-group --no-create-home --shell /usr/sbin/nologin portfolio-mcp
useradd --system --user-group --no-create-home --shell /usr/sbin/nologin mofid-auth-web
usermod -aG mofid-browser,mofid-auth-ipc mofid-agent
usermod -aG mofid-browser portfolio-mcp
usermod -aG mofid-auth-ipc mofid-auth-web
chmod 700 /home/mofid-agent
for d in reports reports/history refresh market market/control database auth; do install -d -m 700 -o mofid-agent -g mofid-agent "/home/mofid-agent/$d"; done
for c in "${components[@]}"; do
  install -d -m 755 "/opt/$c"
  cp -R "production-src/$c/." "/opt/$c/"
  chown -R root:root "/opt/$c"
  chmod -R u=rwX,go=rX "/opt/$c"
done
install -m 755 production-src/portfolio-command /usr/local/bin/portfolio
for c in mofid-agent portfolio-mcp; do
  python3 -m venv "/opt/$c/venv"
  "/opt/$c/venv/bin/python" -m pip install --disable-pip-version-check -r "/opt/$c/requirements.txt"
  "/opt/$c/venv/bin/python" -m pip check
done
for d in research fundamental quality validation; do install -d -m 700 -o mofid-agent -g mofid-agent "/var/lib/portfolio-$d"; done
install -d -m 700 /var/lib/portfolio-universe /var/backups/portfolio
install -d -m 750 -o root -g portfolio-mcp /var/lib/portfolio-status
install -d -m 755 /var/log/portfolio-agent
install -m 600 -o portfolio-mcp -g portfolio-mcp /dev/null /var/log/portfolio-agent/audit.log
for f in browser mcp refresh tunnel; do install -m 600 /dev/null "/var/log/portfolio-agent/$f.log"; done
echo "========== 04 - INITIALIZE EMPTY DATABASES =========="
python3 - <<'PY'
import os,sqlite3,pwd,grp
from pathlib import Path
uid=pwd.getpwnam("mofid-agent").pw_uid
gid=grp.getgrnam("mofid-agent").gr_gid
for name,target in (("market",Path("/home/mofid-agent/database/market.db")),("research",Path("/var/lib/portfolio-research/research.db"))):
    assert not target.exists()
    sql=Path("database",name+"-schema.sql").read_text()
    statements=[]; pending=""
    for line in sql.splitlines(keepends=True):
        pending+=line
        if sqlite3.complete_statement(pending):
            statements.append(pending); pending=""
    assert not pending.strip(), "Incomplete schema"
    def order(s):
        s=s.lstrip().upper()
        if s.startswith("CREATE TABLE"): return 0
        if s.startswith(("CREATE INDEX","CREATE UNIQUE INDEX")): return 1
        return 2
    db=sqlite3.connect(target)
    try:
        db.execute("PRAGMA journal_mode=WAL")
        with db:
            for stmt in sorted(statements,key=order): db.execute(stmt)
            assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
    finally:
        db.close()
    os.chown(target,uid,gid); target.chmod(0o600)
    print("SCHEMA_READY:",name)
PY
echo "========== 05 - SYSTEMD =========="
uid=$(id -u mofid-agent)
loginctl enable-linger mofid-agent
systemctl start "user@$uid.service"
cat >/etc/tmpfiles.d/mofid-auth.conf <<'EOF'
d /run/mofid-auth 0750 mofid-agent mofid-auth-ipc -
EOF
systemd-tmpfiles --create /etc/tmpfiles.d/mofid-auth.conf
for u in "${units[@]}"; do
  sed "s/user@999\.service/user@$uid.service/g" "config/systemd/$u.service.example" >"/etc/systemd/system/$u.service"
  chmod 644 "/etc/systemd/system/$u.service"
done
for u in "${timers[@]}"; do install -m 644 "config/systemd/$u.timer.example" "/etc/systemd/system/$u.timer"; done
for u in mofid-browser mofid-market mofid-refresh; do
  install -d -m 755 "/etc/systemd/system/$u.service.d"
  cat >"/etc/systemd/system/$u.service.d/10-runtime.conf" <<EOF
[Service]
Environment=HOME=/home/mofid-agent
Environment=XDG_RUNTIME_DIR=/run/user/$uid
Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$uid/bus
Environment=PYTHONUNBUFFERED=1
EOF
done
cat >>/etc/systemd/system/mofid-browser.service.d/10-runtime.conf <<'EOF'
SupplementaryGroups=mofid-agent mofid-auth-ipc
EOF
for u in mofid-market mofid-refresh; do
  install -m 644 "config/systemd/$u.service.d/90-hardening.conf.example" "/etc/systemd/system/$u.service.d/90-hardening.conf"
done
for u in portfolio-research portfolio-universe portfolio-fundamental portfolio-quality portfolio-validation portfolio-backup portfolio-status; do
  install -d -m 755 "/etc/systemd/system/$u.service.d"
  install -m 644 "config/systemd/$u.service.d/90-wal-keeper.conf.example" "/etc/systemd/system/$u.service.d/90-wal-keeper.conf"
done
# Continuous research and backtest configuration.

for u in portfolio-research portfolio-universe portfolio-fundamental portfolio-quality portfolio-status portfolio-backtest; do

  install -d -m 755 "/etc/systemd/system/$u.timer.d"

  install -m 644 \
    "config/systemd/$u.timer.d/90-continuous.conf.example" \
    "/etc/systemd/system/$u.timer.d/90-continuous.conf"

done

install -m 644 \
  config/systemd/portfolio-research.service.d/90-resources.conf.example \
  /etc/systemd/system/portfolio-research.service.d/90-resources.conf

install -d -m 755 /etc/systemd/system/portfolio-backtest.service.d

install -m 644 \
  config/systemd/portfolio-backtest.service.d/90-full-market.conf.example \
  /etc/systemd/system/portfolio-backtest.service.d/90-full-market.conf

install -d -m 755 /etc/systemd/system/portfolio-mcp.service.d
install -m 644 config/systemd/portfolio-mcp.service.d/security.conf.example /etc/systemd/system/portfolio-mcp.service.d/90-security.conf
cat >/etc/systemd/system/portfolio-mcp.service.d/10-local.conf <<'EOF'
[Unit]
Requires=mofid-browser.service
After=mofid-browser.service
[Service]
Group=portfolio-mcp
SupplementaryGroups=mofid-browser
ReadWritePaths=/var/log/portfolio-agent
EnvironmentFile=-/etc/portfolio/auth-url.env
EOF
cat >/etc/systemd/system/mofid-auth-web.service <<'EOF'
[Unit]
Description=Mofid Private HTTPS Authentication
Requires=mofid-browser.service
After=mofid-browser.service
[Service]
User=mofid-auth-web
Group=mofid-auth-web
SupplementaryGroups=mofid-auth-ipc
WorkingDirectory=/opt/mofid-auth-web
EnvironmentFile=/etc/portfolio/auth-url.env
ExecStart=/usr/bin/python3 /opt/mofid-auth-web/auth_web.py
Restart=on-failure
UMask=0077
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
AmbientCapabilities=CAP_NET_BIND_SERVICE
RestrictAddressFamilies=AF_INET AF_UNIX
[Install]
WantedBy=multi-user.target
EOF
chmod 644 /etc/systemd/system/mofid-auth-web.service
if [[ -f deployment/logrotate/portfolio-agent ]]; then install -m 644 deployment/logrotate/portfolio-agent /etc/logrotate.d/portfolio-agent; fi
systemctl daemon-reload
verify=(mofid-auth-web.service)
for u in "${units[@]}"; do verify+=("$u.service"); done
for u in "${timers[@]}"; do verify+=("$u.timer"); done
systemd-analyze verify "${verify[@]}"
echo "========== 06 - LOCAL ACCEPTANCE =========="
systemctl enable --now portfolio-wal-keeper.service mofid-browser.service portfolio-mcp.service
ready=0
for i in $(seq 1 30); do
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:8000/mcp || true)
  if [[ -S /run/mofid-browser/browser.sock && $code == 406 ]]; then ready=1; break; fi
  sleep 1
done
[[ $ready == 1 ]] || die "Local MCP/browser socket not ready."
python3 -m unittest discover -s tests -p test_operational_release.py
portfolio verify
systemctl enable --now portfolio-research.timer portfolio-universe.timer portfolio-fundamental.timer portfolio-quality.timer portfolio-status.timer portfolio-backup.timer portfolio-validation.timer portfolio-backtest.timer
echo "LOCAL_INSTALL: PASS (broker data and optional integrations not yet verified)"
echo "Optional: sudo bash install.sh --credentials; sudo bash install.sh --auth-web"
echo "Optional ChatGPT tunnel: enroll using your own authorized account, see docs/CHATGPT.md."
echo "Historical validation and backtest timers are enabled. No automatic order submission."
read -rp "Perform initial broker login and report now? (y/N): " answer
if [[ $answer == y || $answer == Y ]]; then login; else echo "Later: sudo bash install.sh --login"; fi
