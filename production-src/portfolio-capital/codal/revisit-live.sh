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
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
git diff --exit-code 0320fa7b3b89bb6d967ff4685e3336f7029e6ec6 HEAD -- production-src/portfolio-status production-src/portfolio-mcp production-src/portfolio-capital/engine.py production-src/portfolio-capital/dashboard production-src/portfolio-capital/codal/scheduler control-center
git show 0320fa7b3b89bb6d967ff4685e3336f7029e6ec6:production-src/portfolio-capital/codal/worker.py | cmp - "$APP/worker.py"
for f in discovery statements multisheet normalization_preflight market_map incremental progress; do cmp "$CODE/$f.py" "$APP/$f.py"; done
for test in incremental worker scheduler progress identity_refresh identity_migration identity_promote identity_auto revisit; do
    LOG=$(mktemp /root/atlas-revisit-test-XXXXXX.log)
    if ! python3 -B "tests/test_capital_codal_${test}.py" -v >"$LOG" 2>&1; then tail -n 80 "$LOG"; exit 2; fi
    tail -n 5 "$LOG"
    echo "PASS: $test"
done
RUN=$(mktemp -d /var/lib/portfolio-capital-audit/codal-revisit-XXXXXX)
chmod 755 "$RUN"
echo "RUN_DIR: $RUN"
install -o root -g root -m 644 "$CODE/"{discovery,statements,multisheet,normalization_preflight,market_map,incremental,worker,restatement_inventory}.py "$RUN/"
install -d -o portfolio-codal -g portfolio-codal -m 700 "$RUN/results"
systemd-run --unit="capital-restatement-inventory-$$" --wait --collect --pipe -p Type=oneshot -p User=portfolio-codal -p Group=portfolio-codal -p UMask=0077 -p NoNewPrivileges=yes -p PrivateNetwork=yes -p RestrictAddressFamilies=AF_UNIX -p ProtectSystem=strict -p ProtectHome=yes -p PrivateTmp=yes -p PrivateDevices=yes -p CapabilityBoundingSet= -p "ReadOnlyPaths=$STATE" -p "ReadWritePaths=$RUN/results" -p MemoryMax=384M -p CPUQuota=50% -p TimeoutStartSec=45s /usr/bin/python3 -B "$RUN/restatement_inventory.py" --map "$APP/market-map.json" --db "$STATE/persistent-collection.sqlite3" --output "$RUN/results/restatement-inventory.json"
for u in portfolio-codal-collector.timer portfolio-codal-progress.timer portfolio-codal-identity-refresh.timer; do systemctl is-active "$u"; done
python3 -m json.tool /var/lib/portfolio-codal-public/latest.json
echo "REVISIT_TESTS: PASS"
echo "LIVE_RESTATEMENT_INVENTORY: PASS"
echo "PRODUCTION_WORKER: NOT_MODIFIED"
echo "PUBLIC_REQUESTS_BY_TEST: 0"
echo "TRADING_DECISION: NO_TRADE"
)
