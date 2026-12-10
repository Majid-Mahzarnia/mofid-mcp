#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
export SYSTEMD_PAGER=cat
[[ $EUID -eq 0 && -t 0 ]] || { echo "Run as root in interactive SSH"; exit 1; }
[[ $# -eq 0 ]] || exit 1
ROOT=$(cd -- "$(dirname -- "$0")/../../.." && pwd -P)
CAP="$ROOT/production-src/portfolio-capital/mcp"
APP=/opt/portfolio-mcp
SERVER="$APP/server.py"
MODULE="$APP/capital_tools.py"
PY="$APP/venv/bin/python"
[[ -z $(git -C "$ROOT" status --porcelain --untracked-files=no) ]]
[[ -d "$APP" && ! -L "$APP" && -f "$SERVER" && ! -L "$SERVER" && -x "$PY" ]]
[[ ! -e "$MODULE" && ! -L "$MODULE" ]] || { echo "Existing Capital MCP module; inspect before retrying"; exit 1; }
[[ $(systemctl show -p User --value portfolio-mcp.service) == portfolio-mcp ]]
[[ $(systemctl show -p ExecStart --value portfolio-mcp.service) == *"$PY $SERVER"* ]]
for u in portfolio-mcp portfolio-tunnel mofid-browser portfolio-control-center portfolio-control-gateway portfolio-capital-engine.timer; do
 if [[ "$u" == *.timer ]]; then systemctl is-active --quiet "$u"; else systemctl is-active --quiet "$u.service"; fi
done
# No direct read access to private engine/portfolio paths is granted.
runuser -u portfolio-mcp -- test -r /var/lib/portfolio-capital-public/latest.json
BASE=/var/backups/portfolio-capital-mcp
[[ ! -L "$BASE" ]]
if [[ ! -d "$BASE" ]]; then install -d -m 700 -o root -g root "$BASE"; fi
[[ $(stat -c '%u:%a' "$BASE") == 0:700 ]]
B=$(mktemp -d "$BASE/upgrade-XXXXXX")
cp -a -- "$SERVER" "$B/server.py"
echo "MCP_BACKUP: $B"
python3 -B "$CAP/patch_server.py" --source "$B/server.py" --output "$B/server.candidate.py"
# Syntax and source acceptance without running the live service or writing pyc files.
python3 -B - "$B/server.candidate.py" "$CAP/capital_tools.py" "$CAP/verify_live.py" <<'PYTEST'
import ast,sys
from pathlib import Path
for name in sys.argv[1:]:ast.parse(Path(name).read_bytes())
print("CAPITAL_MCP_SYNTAX: PASS")
PYTEST
runuser -u portfolio-mcp -- "$PY" -B -c 'from mcp.types import ToolAnnotations; assert ToolAnnotations(readOnlyHint=True).readOnlyHint'
timeout 125 /usr/local/bin/portfolio tools --output "$B/tools-before.json"
python3 -B - "$B/tools-before.json" <<'PYOLD'
import json,sys
d=json.load(open(sys.argv[1]));assert d["count"]==31 and len({x["name"] for x in d["tools"]})==31,"EXPECTED_LEGACY_31_TOOLS"
print("LIVE_LEGACY_TOOLS: PASS 31")
PYOLD
# Validate fresh root-owned published research before service restart.
PYTHONPATH="$CAP" python3 -B - <<'PYDATA'
import capital_tools as c
d,s=c.read_summary(c.SUMMARY)
assert d is not None,s
print("CAPITAL_SOURCE_PREFLIGHT: PASS",d["universe"])
PYDATA
echo "CHANGE: $SERVER (registration only), $MODULE (new)"
echo "RESTART: portfolio-mcp.service only"
echo "No permissions, market DB, scheduler, UI, Browser or Tunnel configuration changes"
read -rp 'Type YES to add 11 read-only Capital MCP tools: ' consent
[[ $consent == YES ]] || exit 1
# Detect a concurrent source change before applying the candidate.
cmp -s "$SERVER" "$B/server.py" || { echo "Live source changed; abort"; exit 1; }
OLD_MODE=$(stat -c '%a' "$SERVER"); OLD_UID=$(stat -c '%u' "$SERVER"); OLD_GID=$(stat -c '%g' "$SERVER")
TMP_SERVER="$APP/.capital-server-$$.py"
TMP_MODULE="$APP/.capital-tools-$$.py"
[[ ! -e "$TMP_SERVER" && ! -L "$TMP_SERVER" && ! -e "$TMP_MODULE" && ! -L "$TMP_MODULE" ]]
restore(){
 rc=$1
 trap - ERR INT TERM
 set +e
 echo "CAPITAL_MCP_UPGRADE_FAILED: rc=$rc; restoring original server"
 rm -f -- "$TMP_SERVER" "$TMP_MODULE"
 systemctl stop portfolio-mcp.service
 cp -a -- "$B/server.py" "$TMP_SERVER"
 if [[ -f "$TMP_SERVER" ]]; then mv -fT -- "$TMP_SERVER" "$SERVER"; fi
 rm -f -- "$MODULE"
 systemctl start portfolio-mcp.service
 if systemctl is-active --quiet portfolio-mcp.service && cmp -s "$SERVER" "$B/server.py"; then
   echo "MCP_ROLLBACK: SERVICE_ACTIVE_ORIGINAL_SOURCE_RESTORED"
 else
   echo "MCP_ROLLBACK: CHECK REQUIRED"
 fi
 echo "BACKUP: $B"
 exit "$rc"
}
trap 'restore $?' ERR
trap 'restore 130' INT TERM
install -m 644 -o root -g root "$CAP/capital_tools.py" "$TMP_MODULE"
install -m "$OLD_MODE" -o "$OLD_UID" -g "$OLD_GID" "$B/server.candidate.py" "$TMP_SERVER"
# Atomic same-directory replacements; only the MCP service restarts.
mv -T -- "$TMP_MODULE" "$MODULE"
mv -T -- "$TMP_SERVER" "$SERVER"
systemctl restart portfolio-mcp.service
ready=0
for i in $(seq 1 30); do
 if [[ $(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:8000/mcp || true) == 406 ]]; then ready=1; break; fi
 sleep 1
done
[[ "$ready" == 1 ]]
timeout 125 /usr/local/bin/portfolio tools --output "$B/tools-after.json"
python3 -B "$CAP/verify_live.py" --before "$B/tools-before.json" --after "$B/tools-after.json"
for u in portfolio-mcp portfolio-tunnel mofid-browser portfolio-control-center portfolio-control-gateway; do systemctl is-active --quiet "$u.service"; done
systemctl is-active --quiet portfolio-capital-engine.timer
trap - ERR INT TERM
echo "CAPITAL_MCP_EXTENSION_INSTALL: PASS"
echo "BACKUP: $B"
echo "31 legacy tools + 11 capital tools = 42 (local MCP discovery)"
echo "External connector discovery/refresh is a separate acceptance check."
)
