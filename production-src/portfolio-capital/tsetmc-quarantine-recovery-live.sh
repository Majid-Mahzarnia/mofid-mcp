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
OLD=9565bec7d46469e4cdf4906c9fb6a0d140b395f5
[[ -d "$BASE" && ! -L "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
for d in "$RUN" "$STATE" "$RUN/code"; do
 [[ -d "$d" && ! -L "$d" && $(stat -c '%u:%a' "$d") == 0:700 ]]
done
for f in queue.db collector.lock bootstrap-hold.json bootstrap-enabled.json; do
 [[ -f "$STATE/$f" && ! -L "$STATE/$f" && $(stat -c '%u:%a' "$STATE/$f") == 0:600 ]]
done
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
git diff --exit-code "$OLD" HEAD -- production-src/mofid-agent production-src/portfolio-mcp production-src/portfolio-status production-src/portfolio-research database control-center "$SRC/portfolio-tsetmc-bootstrap.service" "$SRC/portfolio-tsetmc-bootstrap.timer"
for f in tsetmc_collector.py tsetmc_bootstrap.py tsetmc_daily_pilot.py tsetmc_catalog_pilot.py tsetmc_catalog_replay.py; do
 [[ -f "$RUN/code/$f" && ! -L "$RUN/code/$f" ]]
 git show "$OLD:$SRC/$f" | cmp - "$RUN/code/$f"
done
for u in "$SERVICE" "$TIMER"; do
 cmp "$SRC/$u" "/etc/systemd/system/$u"
done
[[ $(systemctl show "$TIMER" -p ActiveState --value) == inactive ]]
[[ $(systemctl show "$TIMER" -p UnitFileState --value) == disabled ]]
[[ $(systemctl show "$SERVICE" -p ActiveState --value) == failed ]]
for name in daily_pilot reconcile catalog_pilot catalog_replay collector bootstrap; do
 python3 -B "tests/test_capital_tsetmc_$name.py" -v
done
read -rp 'Type YES to quarantine ABAD using captured evidence, back up state, and resume the bounded timer: ' consent
[[ $consent == YES ]]
(
 flock -n 9
 [[ $(systemctl show "$TIMER" -p ActiveState --value) == inactive ]]
 [[ $(systemctl show "$SERVICE" -p ActiveState --value) == failed ]]
 [[ ! -e "$STATE/queue.db-journal" && ! -e "$STATE/queue.db-wal" && ! -e "$STATE/queue.db-shm" ]]
 BACKUP=$(mktemp -d "$BASE/tsetmc-quarantine-backup-XXXXXX")
 chmod 700 "$BACKUP"
 cp -p "$STATE/queue.db" "$STATE/bootstrap-hold.json" "$RUN/code/tsetmc_collector.py" "$RUN/code/tsetmc_bootstrap.py" "$BACKUP/"
 sync -f "$BACKUP"
 echo "BACKUP: $BACKUP"
 for f in tsetmc_collector.py tsetmc_bootstrap.py; do
  install -m 644 "$SRC/$f" "$RUN/code/$f.new"
  mv -T "$RUN/code/$f.new" "$RUN/code/$f"
 done
 install -m 644 "$SRC/tsetmc_quarantine_recovery.py" "$RUN/code/tsetmc_quarantine_recovery.py"
 sync -f "$RUN/code"
 /usr/bin/python3 -B "$RUN/code/tsetmc_quarantine_recovery.py"
 mv -T "$STATE/bootstrap-hold.json" "$BACKUP/released-hold.json"
 sync -f "$STATE"
 sync -f "$BACKUP"
) 9<>"$STATE/collector.lock"
for cycle in 1 2; do
 echo "========== CONTROLLED BOOTSTRAP $cycle =========="
 systemctl start "$SERVICE"
 [[ ! -e "$STATE/bootstrap-hold.json" && ! -L "$STATE/bootstrap-hold.json" ]]
 systemctl show "$SERVICE" -p Result -p ExecMainStatus
 journalctl -u "$SERVICE" -n 50 --no-pager -o cat
done
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
systemctl enable --now "$TIMER"
systemctl is-active "$TIMER"
systemctl is-enabled "$TIMER"
systemctl list-timers "$TIMER" --all --no-pager
echo "PRODUCTION_DATABASE: NOT_MODIFIED"
echo "STATISTICAL_RANKING: UNCHANGED"
echo "BOOTSTRAP_TIMER: ENABLED"
echo "TRADING_DECISION: NO_TRADE"
)
