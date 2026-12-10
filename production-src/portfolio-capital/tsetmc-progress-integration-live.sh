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
UI=/opt/portfolio-control-center
OLD=e9890c3e99493c2c08eabd05387f9b99af86ec1b
STAGED=/var/lib/portfolio-capital-audit/tsetmc-ui-stage-y9UHyd/candidate
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
for d in "$APP" "$UI" "$STAGED"; do [[ -d "$d" && ! -L "$d" ]]; done
for u in portfolio-mcp.service portfolio-control-center.service portfolio-control-broker.service portfolio-control-gateway.service portfolio-auth-bridge.service mofid-browser.service portfolio-tsetmc-bootstrap.timer portfolio-tsetmc-progress.timer; do
 systemctl is-active --quiet "$u"
done
[[ $(systemctl show -p User --value portfolio-mcp.service) == portfolio-mcp ]]
git diff --exit-code "$OLD" HEAD -- production-src/mofid-agent production-src/portfolio-mcp production-src/portfolio-status production-src/portfolio-research database control-center "$CAP/tsetmc_collector.py" "$CAP/tsetmc_combined_bootstrap.py"
git show "$OLD:production-src/portfolio-capital/mcp/capital_tools.py" | cmp - "$APP/capital_tools.py"
BBASE=/var/backups/portfolio-capital-mcp
[[ -d "$BBASE" && ! -L "$BBASE" && $(stat -c '%u:%a' "$BBASE") == 0:700 ]]
B=$(mktemp -d "$BBASE/tsetmc-progress-XXXXXX")
echo "BACKUP_AND_STAGE: $B"
cp -a "$APP/server.py" "$APP/capital_tools.py" "$B/"
timeout 125 /usr/local/bin/portfolio tools --output "$B/tools-before.json"
python3 -B tests/test_capital_tsetmc_progress_integration.py -v
python3 -B tests/test_capital_final_snapshot.py -v
python3 -B tests/test_capital_codal_dashboard.py -v
"$APP/venv/bin/python" -B tests/test_capital_mcp.py -v
# Build the previous UI from its pinned source, not from assumptions about live files.
install -d -m 700 "$B/old-source"
git archive "$OLD" control-center/one-click-install.sh production-src/portfolio-capital/dashboard production-src/portfolio-capital/codal/dashboard | tar -xf - -C "$B/old-source"
python3 -B "$B/old-source/production-src/portfolio-capital/codal/dashboard/build.py" \
 --base "$B/old-source/control-center/one-click-install.sh" --output "$B/old-install.sh"
bash "$B/old-install.sh" --extract "$B/old-ui"
python3 -B "$CAP/codal/dashboard/build.py" --base control-center/one-click-install.sh --output "$B/candidate-install.sh"
bash "$B/candidate-install.sh" --extract "$B/candidate"
for f in server.py app.js broker.py bridge.py admin.py index.html style.css test.py; do
 cmp "$B/old-ui/$f" "$UI/$f"
 cmp "$B/candidate/$f" "$STAGED/$f"
done
for f in broker.py bridge.py admin.py index.html style.css test.py; do
 cmp "$B/candidate/$f" "$UI/$f"
done
# Use an existing Node binary only. Run as the unprivileged user, with
# source supplied over stdin, not by opening the private staging directory.
NODE=$(command -v node || true)
if [[ -z "$NODE" ]]; then
 for d in /opt/mofid-agent /home/mofid-agent/venv /home/mofid-agent/.venv /opt/portfolio-mcp/venv; do
  [[ -d "$d" ]] || continue
  NODE=$(find "$d" -maxdepth 9 -type f -path '*/playwright/driver/node' -print -quit 2>/dev/null || true)
  [[ -z "$NODE" ]] || break
 done
fi
if [[ -z "$NODE" || ! -x "$NODE" ]]; then
 echo "JS_SYNTAX: NOT_TESTED_NO_EXISTING_NODE; NO_DEPLOY"
 exit 2
fi
timeout 30 runuser -u mofid-agent -- env -i PATH=/usr/bin:/bin HOME=/tmp "$NODE" --check < "$B/candidate/app.js"
echo "JS_SYNTAX: PASS"
# Isolated rendering-logic smoke test; no provider browser, login or network.
python3 -B - "$B/candidate/app.js" "$B/js-smoke.js" <<'PY'
from pathlib import Path
import sys
s=Path(sys.argv[1]).read_text()
a=s.index("function capTsetmcProgress(root,d){")
z=s.index("\nfunction capTop(root,d){",a)
assert a<z
test="""
const assert=require('node:assert/strict');
let calls=[];
const t=(fa,en)=>en, fmt=v=>String(v);
const panel=(...args)=>({c:{dataset:{}}});
const tag=(p,v)=>calls.push(['tag',v]);
const add=(p,k,v)=>calls.push(['text',v]);
const empty=(p,v)=>calls.push(['empty',v]);
const coverage=(p,k,v,n)=>calls.push(['coverage',v,n]);
"""
test+=s[a:z]+"""
const x={status:'PENDING',generated_at:new Date().toISOString(),expires_at:new Date(Date.now()+180000).toISOString(),
 mapped:600,missing_mapping:9,price:{completed:15,quarantined:2,pending:583,blocked:0,candidate_days:1920,requests_captured:61},
 flow:{completed:6,review:0,pending:9,matched_days:656},catalog:{fresh:true,captured_at:'2026-12-10T22:31:02Z'}};
capTsetmcProgress({}, {tsetmc_progress:x});
assert(calls.some(v=>v[0]==='coverage'&&v[1]===17&&v[2]===600));
assert(calls.some(v=>v[0]==='coverage'&&v[1]===6&&v[2]===15));
calls=[];capTsetmcProgress({}, {tsetmc_progress:{...x,flow:null}});
assert(calls.some(v=>v[0]==='text'&&v[1].includes('not zero')));
calls=[];capTsetmcProgress({}, {tsetmc_progress:{...x,expires_at:'2000-01-01T00:00:00Z'}});
assert(calls.some(v=>v[0]==='empty'));
assert(!calls.some(v=>v[0]==='coverage'));
console.log('JS_PROGRESS_RENDER_LOGIC: PASS');
"""
Path(sys.argv[2]).write_text(test)
PY
timeout 30 runuser -u mofid-agent -- env -i PATH=/usr/bin:/bin HOME=/tmp "$NODE" < "$B/js-smoke.js"
# Retain the previous final-decision acceptance and add the progress check
# inside the existing authenticated upgrade/rollback transaction.
python3 -B - "$B/candidate-install.sh" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1]);s=p.read_text()
a=" assert req('GET','/api/overview',cookie=cookie)[0]==200"
assert s.count(a)==1
b="""
 status,cap,_=req('GET','/api/capital-dashboard?compact=1',cookie=cookie)
 f=cap.get('final_decision',{})
 assert status==200 and f.get('status')=='RESEARCH_ONLY' and f.get('decision')=='NO_TRADE' and f.get('validated_candidates')==0 and f.get('universe',0)>0 and f.get('blocking_reasons') and 'symbols' not in f and 'portfolio' not in f
 print('ATLAS_FINAL_DECISION_HTTPS_RBAC: PASS',f['universe'],len(f['blocking_reasons']))
 progress=cap.get('tsetmc_progress',{})
 assert progress.get('schema_version')=='capital.tsetmc.progress.1' and progress.get('status') not in ('STALE','UNAVAILABLE')
 assert progress.get('decision')=='NO_TRADE' and progress.get('ranking_eligible') is False and progress.get('trade_actions_available') is False
 assert 'symbols' not in progress and 'portfolio' not in progress and 'raw' not in progress
 print('ATLAS_TSETMC_PROGRESS_HTTPS_RBAC: PASS',progress['status'])
 assert b'capTsetmcProgress' in req('GET','/app.js')[1]
"""
p.write_text(s.replace(a,a+b))
PY
bash -n "$B/candidate-install.sh"
PYTHONPATH="$CAP/mcp" python3 -B - "$B" <<'PY'
from pathlib import Path
import json,sys
import capital_tools as c,verify_live as v
b=Path(sys.argv[1])
assert len(v.inventory(json.loads((b/"tools-before.json").read_text())))==42
d,status=c.read_summary();assert d is not None,status
assert c.read_final_decision()["status"]=="RESEARCH_ONLY"
p=c.read_tsetmc_progress();assert p["status"] not in ("STALE","UNAVAILABLE")
print("LIVE_PREFLIGHT: PASS",p["status"])
PY
echo "CHANGE: $UI/server.py; $UI/app.js; $APP/capital_tools.py"
echo "Existing UI installer also recopies byte-identical assets and backs up users.db."
echo "RESTART: UI and restricted broker, then MCP only. Collector timers remain active."
read -rp 'Type YES to deploy verified TSETMC progress integration: ' consent
[[ $consent == YES ]]
# Existing installer asks for its own confirmation and rolls back UI on failure.
bash "$B/candidate-install.sh" --upgrade
echo "UI_PROGRESS_INTEGRATION: PASS"
cmp "$B/server.py" "$APP/server.py"
cmp "$B/capital_tools.py" "$APP/capital_tools.py"
TMP="$APP/.tsetmc-progress-tools-$$.py"
[[ ! -e "$TMP" && ! -L "$TMP" ]]
restore(){
 local rc=$1
 trap - ERR INT TERM
 set +e
 echo "MCP_UPGRADE_FAILED: restoring prior MCP; accepted UI retained"
 systemctl stop portfolio-mcp.service
 rm -f -- "$TMP"
 cp -a "$B/capital_tools.py" "$TMP" && mv -fT "$TMP" "$APP/capital_tools.py"
 systemctl start portfolio-mcp.service
 if systemctl is-active --quiet portfolio-mcp.service && cmp -s "$B/capital_tools.py" "$APP/capital_tools.py"; then
  echo "MCP_ROLLBACK: PASS"
 else echo "MCP_ROLLBACK: CHECK_REQUIRED";fi
 echo "BACKUP: $B"
 exit "$rc"
}
trap 'restore $?' ERR
trap 'restore 130' INT TERM
install -m 644 -o root -g root "$CAP/mcp/capital_tools.py" "$TMP"
systemctl stop portfolio-mcp.service
mv -T "$TMP" "$APP/capital_tools.py"
systemctl start portfolio-mcp.service
ready=0
for i in $(seq 1 30); do
 if [[ $(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:8000/mcp || true) == 406 ]]; then ready=1;break;fi
 sleep 1
done
[[ $ready == 1 ]]
timeout 125 /usr/local/bin/portfolio tools --output "$B/tools-after.json"
PYTHONPATH="$CAP/mcp" python3 -B - "$B" <<'PY'
import json,sys
from pathlib import Path
import verify_live as v
b=Path(sys.argv[1])
before=json.loads((b/"tools-before.json").read_text());after=json.loads((b/"tools-after.json").read_text())
assert v.inventory(before)==v.inventory(after) and len(v.inventory(after))==42
print("EXISTING_42_MCP_SCHEMAS_UNCHANGED: PASS")
for tool in ("get_capital_status","get_capital_validation"):
 r=v.call(tool);p=r["tsetmc_progress"];f=r["final_decision"]
 assert p["schema_version"]=="capital.tsetmc.progress.1" and p["status"] not in ("STALE","UNAVAILABLE")
 assert p["decision"]=="NO_TRADE" and p["ranking_eligible"] is False and p["trade_actions_available"] is False
 assert f["status"]=="RESEARCH_ONLY" and f["validated_candidates"]==0 and f["decision"]=="NO_TRADE"
 print(tool+": TSETMC_PROGRESS PASS",p["status"])
assert v.call("test_connection").get("status")=="OK"
print("LEGACY_CONNECTIVITY: PASS")
PY
cmp "$B/server.py" "$APP/server.py"
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
for u in portfolio-mcp.service portfolio-control-center.service portfolio-control-broker.service portfolio-control-gateway.service portfolio-auth-bridge.service mofid-browser.service portfolio-tsetmc-bootstrap.timer portfolio-tsetmc-progress.timer; do systemctl is-active --quiet "$u"; done
trap - ERR INT TERM
echo "TSETMC_PROGRESS_INTEGRATION_DEPLOYMENT: PASS"
echo "BACKUP: $B"
echo "STATISTICAL_RANKING: UNCHANGED"
echo "COLLECTOR_TIMERS: ACTIVE"
echo "TRADING_DECISION: NO_TRADE"
)
