#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 && -t 0 ]]
ROOT=$(cd -- "$(dirname -- "$0")/../.." && pwd -P)
cd "$ROOT"
BASE=/var/lib/portfolio-capital-audit
RUN="$BASE/tsetmc-collector-v1"
STATE="$RUN/state"
SRC=production-src/portfolio-capital
SERVICE=portfolio-tsetmc-bootstrap.service
TIMER=portfolio-tsetmc-bootstrap.timer
OLD=76f9d68945590bfe5a039aa29a4db7f1e863d44e
[[ -d "$BASE" && ! -L "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
for d in "$RUN" "$STATE" "$RUN/code"; do
 [[ -d "$d" && ! -L "$d" && $(stat -c '%u:%a' "$d") == 0:700 ]]
done
for f in queue.db collector.lock bootstrap-enabled.json; do
 [[ -f "$STATE/$f" && ! -L "$STATE/$f" && $(stat -c '%u:%a' "$STATE/$f") == 0:600 ]]
done
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
git diff --exit-code "$OLD" HEAD -- production-src/mofid-agent production-src/portfolio-mcp production-src/portfolio-status production-src/portfolio-research database control-center "$SRC/tsetmc_collector.py" "$SRC/tsetmc_bootstrap.py" "$SRC/portfolio-tsetmc-bootstrap.timer"
for f in tsetmc_collector tsetmc_bootstrap tsetmc_daily_pilot tsetmc_catalog_pilot tsetmc_catalog_replay; do
 cmp "$SRC/$f.py" "$RUN/code/$f.py"
done
git show "$OLD:$SRC/$SERVICE" | cmp - "/etc/systemd/system/$SERVICE"
cmp "$SRC/$TIMER" "/etc/systemd/system/$TIMER"
for f in tsetmc_flow_queue tsetmc_combined_bootstrap tsetmc_flow_pilot tsetmc_multi_flow_pilot tsetmc_evidence_audit; do
 [[ ! -e "$RUN/code/$f.py" && ! -L "$RUN/code/$f.py" ]]
done
[[ ! -e "$RUN/portfolio-research" && ! -L "$RUN/portfolio-research" ]]
[[ ! -e "$STATE/flow-v1" && ! -L "$STATE/flow-v1" ]]
for name in daily_pilot reconcile catalog_pilot catalog_replay collector bootstrap flow_pilot evidence_audit multi_flow_pilot flow_queue; do
 python3 -B "tests/test_capital_tsetmc_$name.py" -v
done
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
read -rp 'Type YES to seed 3 flow histories and install combined price/flow collection: ' consent
[[ $consent == YES ]]
(
 flock -w 90 9
 [[ $(systemctl show "$TIMER" -p ActiveState --value) == active ]]
 [[ ! -e "$STATE/bootstrap-hold.json" && ! -L "$STATE/bootstrap-hold.json" ]] || { echo "EXISTING_HOLD: NO_DEPLOY";exit 2; }
 # Refuse stale catalog before changes. No network here.
 PYTHONPATH="$RUN/code" python3 -B -c 'from contextlib import closing; import tsetmc_collector as w; exec("with closing(w.connect(w.ROOT / \"queue.db\")) as db:\n w.gate(db)")'
 BACKUP=$(mktemp -d "$BASE/tsetmc-combined-backup-XXXXXX")
 cp -p "/etc/systemd/system/$SERVICE" "$BACKUP/"
 sync -f "$BACKUP"
 echo "BACKUP: $BACKUP"
 PYTHONPATH="$RUN/code" python3 -B -c 'import tsetmc_bootstrap as b; b.hold(b.w.ROOT,"COMBINED_DEPLOYMENT_IN_PROGRESS")'
 systemctl stop "$TIMER"
 # The lock plus marker prevents a concurrent worker from making requests.
 install -d -m 700 "$RUN/portfolio-research"
 install -m 644 production-src/portfolio-research/engine.py "$RUN/portfolio-research/"
 install -m 644 "$SRC"/{tsetmc_flow_queue,tsetmc_combined_bootstrap,tsetmc_flow_pilot,tsetmc_multi_flow_pilot,tsetmc_evidence_audit}.py "$RUN/code/"
 sync -f "$RUN/code"
 sync -f "$RUN/portfolio-research"
 # Offline initialization, retaining the original pilot source archives.
 python3 -B "$RUN/code/tsetmc_flow_queue.py" seed
 install -m 644 "$SRC/$SERVICE" "/etc/systemd/system/$SERVICE.new"
 mv -T "/etc/systemd/system/$SERVICE.new" "/etc/systemd/system/$SERVICE"
 sync -f /etc/systemd/system
 systemd-analyze verify "/etc/systemd/system/$SERVICE" "/etc/systemd/system/$TIMER"
 systemctl daemon-reload
 PYTHONPATH="$RUN/code" python3 -B -c 'import tsetmc_bootstrap as b; import json; p=b.w.ROOT/b.HOLD; assert json.loads(p.read_text())["reason"]=="COMBINED_DEPLOYMENT_IN_PROGRESS"; p.unlink(); b.fsync_dir(b.w.ROOT)'
) 9<>"$STATE/collector.lock"
for cycle in 1 2; do
 echo "========== CONTROLLED COMBINED $cycle =========="
 systemctl start "$SERVICE"
 [[ ! -e "$STATE/bootstrap-hold.json" && ! -L "$STATE/bootstrap-hold.json" ]]
 systemctl show "$SERVICE" -p Result -p ExecMainStatus
 journalctl -u "$SERVICE" -n 100 --no-pager -o cat | grep -E 'COMBINED_PROGRESS:|FLOW_LEDGER:|COLLECTOR_REQUEST:|FLOW_REQUEST:|SYMBOL_CAPTURED:|SYMBOL_QUARANTINED:' | tail -n 20
done
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
systemctl enable --now "$TIMER"
systemctl is-active "$TIMER"
systemctl is-enabled "$TIMER"
systemctl list-timers "$TIMER" --all --no-pager
echo "COMBINED_TIMER: ENABLED"
echo "PRODUCTION_DATABASE: NOT_MODIFIED"
echo "STATISTICAL_RANKING: UNCHANGED"
echo "TRADING_DECISION: NO_TRADE"
)
