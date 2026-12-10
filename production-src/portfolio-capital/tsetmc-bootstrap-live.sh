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
[[ -d "$BASE" && ! -L "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
for d in "$RUN" "$STATE" "$RUN/code"; do
 [[ -d "$d" && ! -L "$d" && $(stat -c '%u:%a' "$d") == 0:700 ]]
done
[[ -f "$STATE/queue.db" && ! -L "$STATE/queue.db" && $(stat -c '%u:%a' "$STATE/queue.db") == 0:600 ]]
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
git diff --exit-code b420a0a09e03a3ececedab3eca12694200140fa5 HEAD -- production-src/mofid-agent production-src/portfolio-mcp production-src/portfolio-status production-src/portfolio-research database control-center "$SRC/tsetmc_collector.py" "$SRC/tsetmc_daily_pilot.py" "$SRC/tsetmc_catalog_pilot.py" "$SRC/tsetmc_catalog_replay.py"
for name in tsetmc_daily_pilot tsetmc_catalog_pilot tsetmc_catalog_replay tsetmc_collector; do
 [[ -f "$RUN/code/$name.py" && ! -L "$RUN/code/$name.py" ]]
 cmp "$SRC/$name.py" "$RUN/code/$name.py"
done
for name in daily_pilot reconcile catalog_pilot catalog_replay collector bootstrap; do
 python3 -B "tests/test_capital_tsetmc_$name.py" -v
done
for x in "$STATE/bootstrap-enabled.json" "$STATE/bootstrap-hold.json" "$RUN/code/tsetmc_bootstrap.py" "/etc/systemd/system/$SERVICE" "/etc/systemd/system/$TIMER"; do
 [[ ! -e "$x" && ! -L "$x" ]] || { echo "EXISTING_BOOTSTRAP_DEPLOYMENT_REVIEW";exit 2; }
done
for u in "$SERVICE" "$TIMER"; do
 [[ $(systemctl show "$u" -p LoadState --value) == not-found ]]
done
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
read -rp 'Type YES to run two controlled bootstrap cycles and enable the bounded timer: ' consent
[[ $consent == YES ]]
# Do not install while the worker is in use. No existing source files replaced.
(
 flock -n 9
 install -m 644 "$SRC/tsetmc_bootstrap.py" "$RUN/code/tsetmc_bootstrap.py"
 install -m 644 "$SRC/$SERVICE" "/etc/systemd/system/$SERVICE"
 install -m 644 "$SRC/$TIMER" "/etc/systemd/system/$TIMER"
 python3 -B - "$STATE" <<'PY'
import os,sys,json,datetime
from pathlib import Path
p=Path(sys.argv[1])
fd=os.open(p/"bootstrap-enabled.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
with os.fdopen(fd,"w") as f:
    json.dump({"created_at":datetime.datetime.now(datetime.timezone.utc).isoformat(),"initial_queue_only":True},f)
    f.flush();os.fsync(f.fileno())
fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY)
try:os.fsync(fd)
finally:os.close(fd)
PY
) 9<>"$STATE/collector.lock"
systemd-analyze verify "/etc/systemd/system/$SERVICE" "/etc/systemd/system/$TIMER"
systemctl daemon-reload
# The timer is not enabled until both controlled starts have succeeded.
for cycle in 1 2; do
 echo "========== CONTROLLED BOOTSTRAP $cycle =========="
 systemctl start "$SERVICE"
 [[ ! -e "$STATE/bootstrap-hold.json" && ! -L "$STATE/bootstrap-hold.json" ]]
 systemctl show "$SERVICE" -p Result -p ExecMainStatus
 journalctl -u "$SERVICE" -n 35 --no-pager -o cat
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
