#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
export SYSTEMD_PAGER=cat
[[ $EUID -eq 0 && -t 0 ]]
ROOT=$(cd -- "$(dirname -- "$0")/../.." && pwd -P)
cd "$ROOT"
CAP="$ROOT/production-src/portfolio-capital"
APP=/opt/portfolio-mcp
PUB=/var/lib/portfolio-capital-public
SOURCE=/var/lib/portfolio-capital-audit/final-decision-slMFHb/results/final-decision.json
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
[[ -d "$PUB" && ! -L "$PUB" && $(stat -c '%u:%a' "$PUB") == 0:755 ]]
[[ ! -e "$PUB/final-decision.json" && ! -L "$PUB/final-decision.json" ]]
[[ -d "$APP" && ! -L "$APP" && -f "$APP/server.py" && ! -L "$APP/server.py" ]]
[[ $(systemctl show -p User --value portfolio-mcp.service) == portfolio-mcp ]]
for u in portfolio-mcp.service portfolio-control-center.service portfolio-control-broker.service portfolio-control-gateway.service portfolio-auth-bridge.service mofid-browser.service portfolio-capital-engine.timer portfolio-codal-collector.timer portfolio-codal-progress.timer portfolio-codal-identity-refresh.timer; do systemctl is-active --quiet "$u"; done
BBASE=/var/backups/portfolio-capital-mcp
[[ ! -L "$BBASE" ]]
if [[ ! -d "$BBASE" ]]; then install -d -m 700 "$BBASE"; fi
[[ $(stat -c '%u:%a' "$BBASE") == 0:700 ]]
B=$(mktemp -d "$BBASE/final-integration-XXXXXX")
echo "BACKUP: $B"
cp -a "$APP/server.py" "$B/server.py"
timeout 125 /usr/local/bin/portfolio tools --output "$B/tools-before.json"
COUNT=$(python3 -B - "$B/tools-before.json" <<'PY'
import json,sys
d=json.load(open(sys.argv[1]));n=d["count"];assert n in (31,42) and len({x["name"] for x in d["tools"]})==n
print(n)
PY
)
if [[ $COUNT == 42 ]]; then
 [[ -f "$APP/capital_tools.py" && ! -L "$APP/capital_tools.py" ]]
 git show 767ff4985650a6a9d2104966ef14290c1624bee7:production-src/portfolio-capital/mcp/capital_tools.py > "$B/expected-old.py"
 cmp "$B/expected-old.py" "$APP/capital_tools.py"
 grep -q ATLAS_CAPITAL_MCP_EXTENSION_V1 "$APP/server.py"
 cp -a "$APP/capital_tools.py" "$B/capital_tools.py"
else
 [[ ! -e "$APP/capital_tools.py" && ! -L "$APP/capital_tools.py" ]]
 python3 -B "$CAP/mcp/patch_server.py" --source "$B/server.py" --output "$B/server.candidate.py"
fi
echo "MCP_TOOLS_BEFORE: $COUNT"
python3 -B tests/test_capital_final_snapshot.py -v
python3 -B tests/test_capital_codal_dashboard.py -v
"$APP/venv/bin/python" -B tests/test_capital_mcp.py -v
python3 -B "$CAP/dashboard/final_snapshot.py" --source "$SOURCE" --output "$B/final-decision.json"
python3 -B "$CAP/codal/dashboard/build.py" --base control-center/one-click-install.sh --output "$B/atlas-install.sh"
# Include the final snapshot in the existing HTTPS acceptance/rollback transaction.
python3 -B - "$B/atlas-install.sh" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1]);s=p.read_text()
a=" assert req('GET','/api/overview',cookie=cookie)[0]==200"
assert s.count(a)==1
b="""
 status,final,_=req('GET','/api/capital-dashboard?compact=1',cookie=cookie)
 f=final.get('final_decision',{})
 assert status==200 and f.get('status')=='RESEARCH_ONLY' and f.get('decision')=='NO_TRADE' and f.get('validated_candidates')==0 and f.get('universe',0)>0 and f.get('blocking_reasons') and 'symbols' not in f and 'portfolio' not in f
 print('ATLAS_FINAL_DECISION_HTTPS_RBAC: PASS',f['universe'],len(f['blocking_reasons']))
"""
p.write_text(s.replace(a,a+b))
PY
bash -n "$B/atlas-install.sh"
bash "$B/atlas-install.sh" --extract "$B/candidate"
# Avoid overwriting unrelated local customizations.
for f in broker.py bridge.py admin.py index.html style.css test.py; do
 cmp "$B/candidate/$f" "/opt/portfolio-control-center/$f"
done
PYTHONPATH="$CAP/mcp" python3 -B - <<'PY'
import capital_tools as c
d,s=c.read_summary();assert d is not None,s
print("EXISTING_MARKET_SUMMARY: PASS",d["universe"])
PY
echo "CHANGE: $PUB/final-decision.json; /opt/portfolio-control-center existing UI; $APP/capital_tools.py"
if [[ $COUNT == 31 ]]; then echo "CHANGE ALSO: $APP/server.py registration only"; fi
echo "RESTART: UI and restricted broker, then portfolio-mcp only"
read -rp 'Type YES to publish and upgrade: ' consent
[[ $consent == YES ]]
# Exclusive destination: no overwrite of a concurrent publication.
python3 -B - "$B/final-decision.json" "$PUB/final-decision.json" <<'PY'
import os,sys
from pathlib import Path
src,dst=map(Path,sys.argv[1:])
raw=src.read_bytes();assert 0<len(raw)<=65536
tmp=dst.parent/(".final-decision-"+str(os.getpid()))
fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644)
try:
 with os.fdopen(fd,"wb") as f:os.fchmod(f.fileno(),0o644);f.write(raw);f.flush();os.fsync(f.fileno())
 os.link(tmp,dst)
 dfd=os.open(dst.parent,os.O_DIRECTORY)
 try:os.fsync(dfd)
 finally:os.close(dfd)
finally:tmp.unlink(missing_ok=True)
PY
# The UI installer owns its backup/rollback. Do not remove a changed file.
if ! bash "$B/atlas-install.sh" --upgrade; then
 if cmp -s "$B/final-decision.json" "$PUB/final-decision.json"; then rm -f -- "$PUB/final-decision.json"; fi
 echo "UI_UPGRADE_FAILED: MCP_NOT_MODIFIED"
 exit 1
fi
echo "UI_AND_FINAL_SNAPSHOT: ACCEPTED"
cmp "$B/server.py" "$APP/server.py"
if [[ $COUNT == 42 ]]; then cmp "$B/capital_tools.py" "$APP/capital_tools.py"; fi
TMP="$APP/.final-capital-tools-$$.py"
TMPS="$APP/.final-server-$$.py"
[[ ! -e "$TMP" && ! -L "$TMP" && ! -e "$TMPS" && ! -L "$TMPS" ]]
restore(){
 local rc=$1
 trap - ERR INT TERM
 set +e
 echo "MCP_UPGRADE_FAILED: restoring prior MCP; accepted UI and snapshot retained"
 systemctl stop portfolio-mcp.service
 rm -f -- "$TMP" "$TMPS"
 cp -a "$B/server.py" "$TMPS" && mv -fT "$TMPS" "$APP/server.py"
 if [[ $COUNT == 42 ]]; then
  cp -a "$B/capital_tools.py" "$TMP" && mv -fT "$TMP" "$APP/capital_tools.py"
 else rm -f "$APP/capital_tools.py"; fi
 systemctl start portfolio-mcp.service
 if systemctl is-active --quiet portfolio-mcp.service && cmp -s "$B/server.py" "$APP/server.py"; then
  echo "MCP_ROLLBACK: SERVICE_ACTIVE_SERVER_RESTORED"
 else echo "MCP_ROLLBACK: CHECK_REQUIRED"; fi
 echo "BACKUP: $B"
 exit "$rc"
}
trap 'restore $?' ERR
trap 'restore 130' INT TERM
install -m 644 -o root -g root "$CAP/mcp/capital_tools.py" "$TMP"
if [[ $COUNT == 31 ]]; then
 install -m "$(stat -c %a "$APP/server.py")" -o "$(stat -c %u "$APP/server.py")" -g "$(stat -c %g "$APP/server.py")" "$B/server.candidate.py" "$TMPS"
fi
systemctl stop portfolio-mcp.service
mv -T "$TMP" "$APP/capital_tools.py"
if [[ $COUNT == 31 ]]; then mv -T "$TMPS" "$APP/server.py"; fi
systemctl start portfolio-mcp.service
ready=0
for i in $(seq 1 30); do
 if [[ $(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:8000/mcp || true) == 406 ]]; then ready=1;break;fi
 sleep 1
done
[[ $ready == 1 ]]
timeout 125 /usr/local/bin/portfolio tools --output "$B/tools-after.json"
PYTHONPATH="$CAP/mcp" python3 -B - "$B" "$COUNT" <<'PY'
import json,sys
from pathlib import Path
import verify_live as v
b=Path(sys.argv[1])
before=json.loads((b/"tools-before.json").read_text());after=json.loads((b/"tools-after.json").read_text())
if sys.argv[2]=="31":v.compare(before,after)
else:
 assert v.inventory(before)==v.inventory(after) and len(v.inventory(after))==42
 print("EXISTING_42_MCP_SCHEMAS_UNCHANGED: PASS")
for tool in ("get_capital_status","get_capital_validation"):
 r=v.call(tool);f=r["final_decision"]
 assert f["status"]=="RESEARCH_ONLY" and f["decision"]=="NO_TRADE" and f["validated_candidates"]==0 and f["universe"]>0
 assert "symbols" not in f and "portfolio" not in f
 print(tool+": FINAL_DECISION PASS",f["universe"],len(f["blocking_reasons"]))
assert v.call("test_connection").get("status")=="OK"
print("LEGACY_CONNECTIVITY: PASS")
PY
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
for u in portfolio-mcp.service portfolio-control-center.service portfolio-control-broker.service portfolio-control-gateway.service portfolio-auth-bridge.service mofid-browser.service portfolio-capital-engine.timer portfolio-codal-collector.timer portfolio-codal-progress.timer portfolio-codal-identity-refresh.timer; do systemctl is-active --quiet "$u"; done
trap - ERR INT TERM
echo "FINAL_INTEGRATION_DEPLOYMENT: PASS"
echo "BACKUP: $B"
echo "STATISTICAL_RANKING: UNCHANGED"
echo "AUTOMATED_REFRESH: NOT_INSTALLED"
echo "TRADING_DECISION: NO_TRADE"
)
