#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 ]]
ROOT=$(cd -- "$(dirname -- "$0")/../../.." && pwd -P)
cd "$ROOT"
CODE="$ROOT/production-src/portfolio-capital/codal"
APP=/opt/portfolio-codal-collector
STATE=/var/lib/portfolio-codal-collector
BASE=/var/lib/portfolio-capital-audit
CT=portfolio-codal-collector.timer
PT=portfolio-codal-progress.timer
IT=portfolio-codal-identity-refresh.timer
CS=portfolio-codal-collector.service
PS=portfolio-codal-progress.service
IS=portfolio-codal-identity-refresh.service
DROP=/etc/systemd/system/$CS.d
CONF=$DROP/90-revisit.conf
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
git diff --exit-code 0320fa7b3b89bb6d967ff4685e3336f7029e6ec6 HEAD -- production-src/portfolio-status production-src/portfolio-mcp production-src/portfolio-capital/engine.py production-src/portfolio-capital/dashboard production-src/portfolio-capital/codal/scheduler control-center
git show 0320fa7b3b89bb6d967ff4685e3336f7029e6ec6:production-src/portfolio-capital/codal/worker.py | cmp - "$APP/worker.py"
for f in discovery statements multisheet normalization_preflight market_map incremental progress identity_refresh identity_migration identity_promote identity_auto; do cmp "$CODE/$f.py" "$APP/$f.py"; done
cmp "$CODE/scheduler/$CS" "/etc/systemd/system/$CS"
[[ ! -e "$DROP" && ! -L "$DROP" ]]
for f in restatement_inventory.py statement_plan.py; do [[ ! -e "$APP/$f" && ! -L "$APP/$f" ]]; done
for u in "$CT" "$PT" "$IT"; do systemctl is-active --quiet "$u"; systemctl is-enabled --quiet "$u"; done
for test in incremental worker scheduler progress identity_refresh identity_migration identity_promote identity_auto revisit statement_plan; do
    LOG=$(mktemp /root/atlas-statement-test-XXXXXX.log)
    if ! python3 -B "tests/test_capital_codal_${test}.py" -v >"$LOG" 2>&1; then tail -n 80 "$LOG"; exit 2; fi
    echo "PASS: $test"
done
RUN=$(mktemp -d "$BASE/codal-statement-plan-XXXXXX")
chmod 755 "$RUN"
echo "RUN_DIR: $RUN"
install -o root -g root -m 644 "$CODE/"{discovery,statements,multisheet,normalization_preflight,market_map,incremental,worker,restatement_inventory,statement_plan}.py "$RUN/"
install -d -o portfolio-codal -g portfolio-codal -m 700 "$RUN/results"
systemd-run --unit="capital-statement-plan-$$" --wait --collect --pipe -p Type=oneshot -p User=portfolio-codal -p Group=portfolio-codal -p UMask=0077 -p NoNewPrivileges=yes -p PrivateNetwork=yes -p RestrictAddressFamilies=AF_UNIX -p ProtectSystem=strict -p ProtectHome=yes -p PrivateTmp=yes -p PrivateDevices=yes -p CapabilityBoundingSet= -p "ReadOnlyPaths=$STATE" -p "ReadWritePaths=$RUN/results" -p MemoryMax=384M -p CPUQuota=50% -p TimeoutStartSec=45s /usr/bin/python3 -B "$RUN/statement_plan.py" --map "$APP/market-map.json" --db "$STATE/persistent-collection.sqlite3" --output "$RUN/results/statement-plan.json"
echo "LIVE_STATEMENT_PLAN: PASS"
BACK=$(mktemp -d "$BASE/codal-revisit-deploy-XXXXXX")
echo "DEPLOYMENT_BACKUP: $BACK"
cp -a "$APP/worker.py" "$BACK/worker.py"
sha256sum "$APP/worker.py" "$APP/progress.py" "/etc/systemd/system/$CS" /opt/portfolio-status/statistical_ranking.py >"$BACK/before.sha256"
SAFE=0
EDITED=0
COMMITTED=0
finish(){
    rc=$?
    trap - EXIT
    if [[ $COMMITTED == 1 ]]; then
        exit "$rc"
    fi
    if [[ $EDITED == 1 ]]; then
        set +e
        systemctl stop "$CT" "$PT" "$IT"
        install -o root -g root -m 644 "$BACK/worker.py" "$APP/worker.py" &&
        rm -f -- "$CONF" "$APP/restatement_inventory.py" "$APP/statement_plan.py" &&
        rmdir -- "$DROP" &&
        systemctl daemon-reload &&
        cmp "$BACK/worker.py" "$APP/worker.py" &&
        sha256sum -c "$BACK/before.sha256" && SAFE=1 || SAFE=0
    fi
    if [[ $SAFE == 1 ]]; then
        systemctl start "$CT" "$PT" "$IT" || { echo "TIMER_RESTART_FAILED"; exit 3; }
        echo "OLD_WORKER_RESTORED"
    else
        echo "REVIEW_REQUIRED: timers remain stopped; backup=$BACK"
    fi
    exit "$rc"
}
trap finish EXIT
systemctl stop "$IT" "$CT" "$PT"
for ((i=0;i<240;i++)); do
    a=$(systemctl show "$CS" -p ActiveState --value)
    b=$(systemctl show "$PS" -p ActiveState --value)
    c=$(systemctl show "$IS" -p ActiveState --value)
    if [[ "$a" == inactive && "$b" == inactive && "$c" == inactive ]]; then break; fi
    if [[ "$a" == failed || "$b" == failed || "$c" == failed ]]; then echo "SERVICE_REVIEW_REQUIRED"; exit 2; fi
    sleep 1
done
[[ "$a" == inactive && "$b" == inactive && "$c" == inactive ]]
# The identity coordinator may have restarted timers while draining; verify again.
for u in "$CT" "$PT" "$IT"; do [[ $(systemctl show "$u" -p ActiveState --value) == inactive ]]; done
SAFE=1
exec 8<"$STATE/worker.lock"
flock -xn 8
echo "SERVICES_QUIESCENT: PASS"
MAPHASH=$(sha256sum "$APP/market-map.json")
DBHASH=$(sha256sum "$STATE/persistent-collection.sqlite3")
EDITED=1
install -o root -g root -m 644 "$CODE/"{worker,restatement_inventory,statement_plan}.py "$APP/"
install -d -o root -g root -m 755 "$DROP"
cat > "$CONF" <<'UNIT'
[Service]
ExecStart=
ExecStart=/usr/bin/python3 -B /opt/portfolio-codal-collector/worker.py --map /opt/portfolio-codal-collector/market-map.json --state-dir /var/lib/portfolio-codal-collector --scheduled --budget 6 --revisit-completed
UNIT
chmod 644 "$CONF"
systemctl daemon-reload
systemd-analyze verify "$CS"
systemctl show "$CS" -p ExecStart --value | grep -q -- '--revisit-completed'
cmp "$CODE/worker.py" "$APP/worker.py"
[[ "$MAPHASH" == "$(sha256sum "$APP/market-map.json")" ]]
[[ "$DBHASH" == "$(sha256sum "$STATE/persistent-collection.sqlite3")" ]]
systemctl start "$PS"
python3 -B - <<'PY'
import json
from pathlib import Path
d=json.loads(Path("/var/lib/portfolio-codal-public/latest.json").read_text())
assert d["status"] not in ("UNAVAILABLE","MAP_STALE","BLOCKED_REVIEW")
assert d["decision"]=="NO_TRADE" and d["ranking_eligible"] is False
print("PUBLISHER_ACCEPTANCE: PASS",d["boundary_checked"],d["queue_total"])
PY
flock -u 8
# No rollback after timers restart, since the collector may commit new history.
COMMITTED=1
systemctl start "$CT" "$PT" "$IT"
for u in "$CT" "$PT" "$IT"; do systemctl is-active "$u"; done
echo "REVISIT_DEPLOYMENT: PASS"
echo "STATEMENT_PLAN: $RUN/results/statement-plan.json"
echo "PROTECTED_DATABASE: PRESERVED_AT_INSTALL"
echo "TRADING_DECISION: NO_TRADE"
)
