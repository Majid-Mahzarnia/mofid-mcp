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
OLD=3042a1efbfe11060c77384a4168cd3664f401460
for d in "$RUN" "$STATE" "$RUN/code"; do
 [[ -d "$d" && ! -L "$d" && $(stat -c '%u:%a' "$d") == 0:700 ]]
done
for f in queue.db collector.lock bootstrap-enabled.json; do
 [[ -f "$STATE/$f" && ! -L "$STATE/$f" && $(stat -c '%u:%a' "$STATE/$f") == 0:600 ]]
done
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
git diff --exit-code "$OLD" HEAD -- production-src/mofid-agent production-src/portfolio-mcp production-src/portfolio-status production-src/portfolio-research database control-center "$SRC/portfolio-tsetmc-bootstrap.service" "$SRC/portfolio-tsetmc-bootstrap.timer" "$SRC/tsetmc_collector.py" "$SRC/tsetmc_bootstrap.py" "$SRC/tsetmc_flow_queue.py"
for f in tsetmc_collector tsetmc_bootstrap tsetmc_flow_queue tsetmc_combined_bootstrap tsetmc_daily_pilot tsetmc_catalog_pilot tsetmc_catalog_replay tsetmc_evidence_audit tsetmc_flow_pilot tsetmc_multi_flow_pilot; do
 git show "$OLD:$SRC/$f.py" | cmp - "$RUN/code/$f.py"
done
for u in "$SERVICE" "$TIMER"; do cmp "$SRC/$u" "/etc/systemd/system/$u"; done
[[ ! -e "$RUN/code/tsetmc_catalog_refresh.py" && ! -L "$RUN/code/tsetmc_catalog_refresh.py" ]]
[[ ! -e "$STATE/catalog-refresh-v1" && ! -L "$STATE/catalog-refresh-v1" ]]
for name in daily_pilot reconcile catalog_pilot catalog_replay collector bootstrap flow_pilot evidence_audit multi_flow_pilot flow_queue catalog_refresh; do
 python3 -B "tests/test_capital_tsetmc_$name.py" -v
done
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
read -rp 'Type YES to install exact catalog revalidation and run one controlled refresh: ' consent
[[ $consent == YES ]]
(
 flock -w 120 9
 [[ $(systemctl show "$TIMER" -p ActiveState --value) == active ]]
 [[ ! -e "$STATE/bootstrap-hold.json" && ! -L "$STATE/bootstrap-hold.json" ]] || { echo "EXISTING_HOLD: NO_DEPLOY";exit 2; }
 [[ ! -e "$STATE/queue.db-journal" && ! -e "$STATE/queue.db-wal" && ! -e "$STATE/queue.db-shm" ]]
 PYTHONPATH="$RUN/code" python3 -B -c 'from contextlib import closing; import tsetmc_collector as w; exec("with closing(w.connect(w.ROOT / \"queue.db\")) as db:\n w.gate(db)")'
 BACKUP=$(mktemp -d "$BASE/tsetmc-refresh-backup-XXXXXX")
 cp -p "$STATE/queue.db" "$RUN/code/tsetmc_combined_bootstrap.py" "$BACKUP/"
 sync -f "$BACKUP"
 echo "BACKUP: $BACKUP"
 PYTHONPATH="$RUN/code" python3 -B -c 'import tsetmc_bootstrap as b; b.hold(b.w.ROOT,"CATALOG_REFRESH_DEPLOYMENT_IN_PROGRESS")'
 systemctl stop "$TIMER"
 install -m 644 "$SRC/tsetmc_catalog_refresh.py" "$RUN/code/tsetmc_catalog_refresh.py"
 install -m 644 "$SRC/tsetmc_combined_bootstrap.py" "$RUN/code/tsetmc_combined_bootstrap.py.new"
 mv -T "$RUN/code/tsetmc_combined_bootstrap.py.new" "$RUN/code/tsetmc_combined_bootstrap.py"
 sync -f "$RUN/code"
 PYTHONPATH="$RUN/code" python3 -B -c 'import tsetmc_catalog_refresh as r; import tsetmc_bootstrap as b; import json; from contextlib import closing; exec("with closing(b.w.connect(b.w.ROOT / \"queue.db\")) as db:\n meta=b.w.gate(db)\n assert r.proof(b.w.ROOT,db,meta)==0")'
 PYTHONPATH="$RUN/code" python3 -B -c 'import tsetmc_bootstrap as b; import json; p=b.w.ROOT/b.HOLD; assert json.loads(p.read_text())["reason"]=="CATALOG_REFRESH_DEPLOYMENT_IN_PROGRESS"; p.unlink(); b.fsync_dir(b.w.ROOT)'
) 9<>"$STATE/collector.lock"
echo "========== CONTROLLED CATALOG REFRESH =========="
systemctl start "$SERVICE"
[[ ! -e "$STATE/bootstrap-hold.json" && ! -L "$STATE/bootstrap-hold.json" ]]
systemctl show "$SERVICE" -p Result -p ExecMainStatus
journalctl -u "$SERVICE" -n 25 --no-pager -o cat
PYTHONPATH="$RUN/code" python3 -B -c 'from contextlib import closing; import tsetmc_catalog_refresh as r; import tsetmc_collector as w; exec("with closing(w.connect(w.ROOT / \"queue.db\")) as db:\n meta=w.gate(db)\n assert r.proof(w.ROOT,db,meta)==1\n print(\"CATALOG_AT:\",meta[\"catalog_at\"])\n print(\"CATALOG_REFRESH_PROOF: PASS\")")'
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
systemctl start "$TIMER"
systemctl is-active "$TIMER"
systemctl is-enabled "$TIMER"
systemctl list-timers "$TIMER" --all --no-pager
echo "CATALOG_REFRESH: ENABLED"
echo "PRODUCTION_DATABASE: NOT_MODIFIED"
echo "STATISTICAL_RANKING: UNCHANGED"
echo "TRADING_DECISION: NO_TRADE"
)
