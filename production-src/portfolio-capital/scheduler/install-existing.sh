#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 && -t 0 ]] || { echo "Run as root in interactive SSH"; exit 1; }
[[ $# -eq 1 ]] || { echo "Usage: install-existing.sh /var/lib/portfolio-capital-audit/run-XXXXXX/results/capital-latest.json"; exit 1; }
ROOT=$(cd -- "$(dirname -- "$0")/../../.." && pwd -P)
CAP="$ROOT/production-src/portfolio-capital"
REPORT=$(realpath -e -- "$1")
[[ "$REPORT" =~ ^/var/lib/portfolio-capital-audit/run-[A-Za-z0-9]+/results/capital-latest\.json$ && ! -L "$1" && -f "$REPORT" ]] || { echo "Invalid audit report path"; exit 1; }
[[ -z $(git -C "$ROOT" status --porcelain --untracked-files=no) ]] || exit 1
[[ $(git -C "$ROOT" hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]] || { echo "Legacy ranking differs"; exit 1; }
for u in mofid-browser portfolio-mcp portfolio-tunnel portfolio-control-center portfolio-control-broker portfolio-auth-bridge portfolio-control-gateway; do systemctl is-active --quiet "$u.service"; done
APP=/opt/portfolio-capital-engine
STATE=/var/lib/portfolio-capital-engine
PUBLIC=/var/lib/portfolio-capital-public
UNITS=(portfolio-capital-engine.service portfolio-capital-publish.service portfolio-capital-invalidate.service portfolio-capital-engine.timer)
for path in "$APP" "$STATE" "$PUBLIC"; do
 [[ ! -e "$path" && ! -L "$path" ]] || { echo "Existing independent path: $path; inspect before retrying"; exit 1; }
done
for u in "${UNITS[@]}"; do
 [[ $(systemctl show -p LoadState --value "$u") == not-found && ! -e "/etc/systemd/system/$u" && ! -L "/etc/systemd/system/$u" ]] || { echo "Unit already exists: $u"; exit 1; }
done
W=$(mktemp -d /root/atlas-capital-overlay-XXXXXX)
CAND="$W/atlas-capital.sh"
python3 "$CAP/dashboard/build.py" --base "$ROOT/control-center/one-click-install.sh" --output "$CAND"
bash -n "$CAND"
bash "$CAND" --self-test
bash "$ROOT/control-center/one-click-install.sh" --extract "$W/baseline"
for f in server.py broker.py bridge.py admin.py index.html style.css app.js test.py; do
 [[ ! -L "/opt/portfolio-control-center/$f" ]] && cmp -s "$W/baseline/$f" "/opt/portfolio-control-center/$f" || { echo "Installed UI differs from pinned ATLAS: $f; no overwrite"; exit 1; }
done
python3 -B - "$CAP" "$REPORT" <<'PY'
import sys,json,hashlib,datetime,importlib.util
from pathlib import Path
p,r=map(Path,sys.argv[1:])
spec=importlib.util.spec_from_file_location('publisher',p/'dashboard/publish.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
d=m.secure_read(r)
expected=hashlib.sha256(b''.join((p/n).read_bytes() for n in ('engine.py','policy.py','validation.py','cross_sectional.py','opportunities.py'))).hexdigest()
assert d['model_source_sha256']==expected,'AUDIT_SOURCE_MISMATCH'
s=m.summary(d,datetime.datetime.now(datetime.timezone.utc))
assert s['universe']==d['data_quality']['universe']
print('REAL_AUDIT_INPUT: PASS',s['universe'])
PY
systemd-analyze verify "$CAP/scheduler/"*.service "$CAP/scheduler/"*.timer
echo "NEW: $APP, $STATE, $PUBLIC and four portfolio-capital units"
echo "UI UPGRADE: /opt/portfolio-control-center and existing admin command; installer backs up and rolls back"
echo "No changes to market DB, core ranking, browser, MCP, tunnel, TLS or existing timers"
read -rp 'Type YES to install independent research and prepare UI upgrade: ' ok
[[ "$ok" == YES ]] || exit 1
failed(){
 rc=$1
 trap - ERR INT TERM
 set +e
 systemctl disable --now portfolio-capital-engine.timer
 systemctl stop portfolio-capital-engine.service portfolio-capital-publish.service portfolio-capital-invalidate.service
 if [[ -f "$APP/production-src/portfolio-capital/dashboard/publish.py" ]]; then
  python3 -B "$APP/production-src/portfolio-capital/dashboard/publish.py" --invalidate
 fi
 echo "CAPITAL_INSTALL_FAILED: rc=$rc; new scheduler disabled; independent files retained for diagnostics"
 echo "UI upgrade uses its existing backup/rollback. Check its acceptance output; do not rerun blindly."
 exit "$rc"
}
trap 'failed $?' ERR
trap 'failed 130' INT TERM
S="$APP/production-src"
install -d -m 755 -o root -g root "$APP" "$S" "$S/portfolio-capital" "$S/portfolio-capital/dashboard" "$S/portfolio-research"
install -m 644 "$CAP/"*.py "$S/portfolio-capital/"
install -m 644 "$CAP/dashboard/publish.py" "$S/portfolio-capital/dashboard/publish.py"
install -m 644 "$ROOT/production-src/portfolio-research/engine.py" "$S/portfolio-research/engine.py"
for u in "${UNITS[@]}"; do install -m 644 "$CAP/scheduler/$u" "/etc/systemd/system/$u"; done
systemctl daemon-reload
systemctl start portfolio-capital-engine.service
systemctl start portfolio-capital-publish.service
runuser -u portfolio-ui -- python3 -B - <<'PY'
import json
from pathlib import Path
p=Path('/var/lib/portfolio-capital-public/latest.json')
assert p.stat().st_uid==0
d=json.loads(p.read_text())
assert d['schema_version']=='capital.dashboard.1' and d['status']=='RESEARCH_ONLY' and d['decision']=='NO_TRADE'
print('UI_READ_ONLY_SUMMARY: PASS',d['universe'])
PY
bash "$CAND" --upgrade
systemctl enable --now portfolio-capital-engine.timer
systemctl is-active --quiet portfolio-capital-engine.timer
for u in mofid-browser portfolio-mcp portfolio-tunnel portfolio-control-center portfolio-control-gateway; do systemctl is-active --quiet "$u.service"; done
trap - ERR INT TERM
echo "CAPITAL_ENGINE_SCHEDULER_AND_DASHBOARD_INSTALL: PASS"
echo "TIMER: independent 5 minutes after completed cycle"
echo "RESEARCH_ONLY / NO_TRADE; no strategy approval"
echo "SOURCE AND BACKUP WORKDIR: $W"
echo "Reload the existing HTTPS panel"
)
