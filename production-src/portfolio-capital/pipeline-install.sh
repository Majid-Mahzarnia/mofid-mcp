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
APP=/opt/portfolio-final-pipeline
PUB=/var/lib/portfolio-capital-public
SNAP="$PUB/final-decision.json"
UNITDIR=/etc/systemd/system
UNITS=(portfolio-final-market.service portfolio-final-publish.service portfolio-final-invalidate.service portfolio-final-publish.timer)
KEEP=(portfolio-capital-engine.timer portfolio-codal-collector.timer portfolio-codal-progress.timer portfolio-codal-identity-refresh.timer portfolio-mcp.service portfolio-control-center.service portfolio-control-broker.service portfolio-control-gateway.service mofid-browser.service)
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
git diff --exit-code 85a0fdb137b8718c031525dd39dcf5fba1b50ca2 HEAD -- production-src/portfolio-status production-src/portfolio-mcp production-src/portfolio-research production-src/portfolio-capital/engine.py production-src/portfolio-capital/scheduler production-src/portfolio-capital/codal production-src/portfolio-capital/mcp production-src/portfolio-capital/dashboard control-center database
for u in "${KEEP[@]}"; do systemctl is-active --quiet "$u"; done
for path in "$APP" /var/lib/portfolio-final-market /var/lib/portfolio-final-publisher; do [[ ! -e "$path" && ! -L "$path" ]]; done
for u in "${UNITS[@]}"; do
 [[ $(systemctl show -p LoadState --value "$u") == not-found && ! -e "$UNITDIR/$u" && ! -L "$UNITDIR/$u" ]]
done
[[ -d "$PUB" && ! -L "$PUB" && $(stat -c '%u:%a' "$PUB") == 0:755 ]]
[[ -f "$SNAP" && ! -L "$SNAP" && $(stat -c '%u:%a' "$SNAP") == 0:644 ]]
[[ -f /opt/portfolio-mcp/capital_tools.py && ! -L /opt/portfolio-mcp/capital_tools.py ]]
cmp "$CAP/mcp/capital_tools.py" /opt/portfolio-mcp/capital_tools.py
for test in downside_research market_context source_readiness entry_geometry profit_protection portfolio_replay final_decision final_snapshot pipeline; do
 python3 -B "tests/test_capital_${test}.py" -v
done
# Read-only disk preflight; actual backup limits are enforced inside the service.
runuser -u mofid-agent -- python3 -B - <<'PY'
import sqlite3,shutil
from contextlib import closing
with closing(sqlite3.connect("file:/home/mofid-agent/database/market.db?mode=ro",uri=True,timeout=5)) as db:
 size=db.execute("PRAGMA page_count").fetchone()[0]*db.execute("PRAGMA page_size").fetchone()[0]
 assert 0<size<=1024**3,"DATABASE_SIZE_LIMIT"
 assert shutil.disk_usage("/var/lib").free>=2*1024**3,"DISK_RESERVE"
 print("DATABASE_SNAPSHOT_PREFLIGHT: PASS",size)
PY
BBASE=/var/backups/portfolio-final-pipeline
[[ ! -L "$BBASE" ]]
if [[ ! -d "$BBASE" ]]; then install -d -m 700 -o root -g root "$BBASE"; fi
[[ $(stat -c '%u:%a' "$BBASE") == 0:700 ]]
B=$(mktemp -d "$BBASE/install-XXXXXX")
cp -a "$SNAP" "$B/final-decision.json"
echo "BACKUP: $B"
echo "NEW: $APP; /var/lib/portfolio-final-market; /var/lib/portfolio-final-publisher; four portfolio-final units"
echo "ONLY EXISTING FILE CHANGED: $SNAP (atomic allowlisted replacement)"
echo "No restart of existing services or changes to existing timers"
echo "Archived fundamental replay only; no new financial filings or public requests"
read -rp 'Type YES to run first cycle and enable six-hour timer: ' consent
[[ $consent == YES ]]
failed(){
 local rc=$1
 trap - ERR INT TERM
 set +e
 systemctl disable --now portfolio-final-publish.timer
 systemctl stop portfolio-final-publish.service portfolio-final-market.service
 systemctl stop portfolio-final-invalidate.service
 python3 -B - "$B/final-decision.json" "$SNAP" <<'PY'
import os,sys,tempfile
from pathlib import Path
src,dst=map(Path,sys.argv[1:]);fd,tmp=tempfile.mkstemp(prefix=".rollback-final-",dir=dst.parent)
try:
 with os.fdopen(fd,"wb") as f:os.fchmod(f.fileno(),0o644);f.write(src.read_bytes());f.flush();os.fsync(f.fileno())
 os.replace(tmp,dst)
 dfd=os.open(dst.parent,os.O_DIRECTORY)
 try:os.fsync(dfd)
 finally:os.close(dfd)
finally:
 if os.path.exists(tmp):os.unlink(tmp)
PY
 if cmp -s "$B/final-decision.json" "$SNAP"; then echo "FINAL_SNAPSHOT_ROLLBACK: PASS"; else echo "FINAL_SNAPSHOT_ROLLBACK: CHECK_REQUIRED"; fi
 echo "PIPELINE_INSTALL_FAILED: rc=$rc; timer disabled; new files retained for diagnostics"
 echo "BACKUP: $B"
 exit "$rc"
}
trap 'failed $?' ERR
trap 'failed 130' INT TERM
S="$APP/production-src"
install -d -m 755 -o root -g root "$APP" "$S" "$S/portfolio-capital" "$S/portfolio-capital/dashboard" "$S/portfolio-capital/codal" "$S/portfolio-research"
install -m 644 "$CAP/"{engine,validation,policy,cross_sectional,opportunities,downside_research,market_context,source_readiness,entry_geometry,profit_protection,portfolio_replay,final_decision,pipeline_common,pipeline_market,pipeline_publish}.py "$S/portfolio-capital/"
install -m 644 "$CAP/dashboard/final_snapshot.py" "$S/portfolio-capital/dashboard/"
install -m 644 "$CAP/codal/"{discovery,statements,multisheet,normalization_preflight,market_map,incremental,worker,restatement_inventory,statement_plan,accounting,template_batch,accounting_extension,fundamental_quality}.py "$S/portfolio-capital/codal/"
install -m 644 "$ROOT/production-src/portfolio-research/engine.py" "$S/portfolio-research/"
for u in "${UNITS[@]}"; do install -m 644 "$CAP/pipeline/$u" "$UNITDIR/$u"; done
systemd-analyze verify "${UNITS[@]/#/$UNITDIR/}"
systemctl daemon-reload
START=$(date -u +%s)
systemctl start portfolio-final-publish.service
for u in portfolio-final-market.service portfolio-final-publish.service; do
 [[ $(systemctl show -p Result --value "$u") == success ]]
done
PYTHONPATH="$CAP/mcp" python3 -B - "$START" <<'PY'
import datetime as dt,sys
import capital_tools as c
import verify_live as v
d=c.read_final_decision()
assert d["status"]=="RESEARCH_ONLY" and d["decision"]=="NO_TRADE"
assert dt.datetime.fromisoformat(d["generated_at"]).timestamp()>=int(sys.argv[1])
assert d["validated_candidates"]==0 and d["universe"]>0
for tool in ("get_capital_status","get_capital_validation"):
 r=v.call(tool);assert r["final_decision"]==d,tool
 print(tool+": AUTOMATED_PUBLICATION PASS",d["universe"])
print("FIRST_AUTOMATED_CYCLE: PASS",d["generated_at"],len(d["blocking_reasons"]))
PY
runuser -u portfolio-ui -- python3 -B - <<'PY'
import json
from pathlib import Path
d=json.loads(Path("/var/lib/portfolio-capital-public/final-decision.json").read_text())
assert d["status"]=="RESEARCH_ONLY" and d["decision"]=="NO_TRADE" and "symbols" not in d and "portfolio" not in d
print("UI_PUBLIC_READ: PASS")
PY
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
for u in "${KEEP[@]}"; do systemctl is-active --quiet "$u"; done
systemctl enable --now portfolio-final-publish.timer
systemctl is-active --quiet portfolio-final-publish.timer
trap - ERR INT TERM
systemctl list-timers portfolio-final-publish.timer --no-pager
echo "AUTOMATED_RESEARCH_PIPELINE: PASS"
echo "BACKUP: $B"
echo "STATISTICAL_RANKING: UNCHANGED"
echo "PUBLIC_REQUESTS_BY_PIPELINE: 0"
echo "TRADING_DECISION: NO_TRADE"
)
