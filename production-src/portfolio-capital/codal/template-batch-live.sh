#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 && $# -eq 1 ]]
ROOT=$(cd -- "$(dirname -- "$0")/../../.." && pwd -P)
cd "$ROOT"
CODE="$ROOT/production-src/portfolio-capital/codal"
APP=/opt/portfolio-codal-collector
STATE=/var/lib/portfolio-codal-collector
BASE=/var/lib/portfolio-capital-audit
PRIOR=$(realpath -e -- "$1")
[[ "$PRIOR" =~ ^/var/lib/portfolio-capital-audit/codal-financial-evidence-[A-Za-z0-9]+/results$ ]]
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
git diff --exit-code d827518c4ac63dc064a3337ce80fb66d34c5bd36 HEAD -- production-src/portfolio-status production-src/portfolio-mcp production-src/portfolio-capital/engine.py production-src/portfolio-capital/codal/worker.py production-src/portfolio-capital/codal/scheduler control-center
for f in discovery statements multisheet normalization_preflight market_map incremental worker progress restatement_inventory statement_plan; do cmp "$CODE/$f.py" "$APP/$f.py"; done
for test in accounting multisheet normalization statement_plan financial_evidence template_batch; do
    LOG=$(mktemp /root/atlas-template-test-XXXXXX.log)
    if ! python3 -B "tests/test_capital_codal_${test}.py" -v >"$LOG" 2>&1; then tail -n 80 "$LOG"; exit 2; fi
    echo "PASS: $test"
done
RUN=$(mktemp -d "$BASE/codal-template-batch-XXXXXX")
chmod 755 "$RUN"
echo "RUN_DIR: $RUN"
install -o root -g root -m 644 "$CODE/"{discovery,statements,multisheet,normalization_preflight,market_map,incremental,worker,restatement_inventory,statement_plan,accounting,template_batch}.py "$RUN/"
install -d -o portfolio-codal -g portfolio-codal -m 700 "$RUN/results"
RC=0
systemd-run --unit="capital-template-batch-$$" --wait --collect --pipe -p Type=oneshot -p User=portfolio-codal -p Group=portfolio-codal -p UMask=0077 -p NoNewPrivileges=yes -p ProtectSystem=strict -p ProtectHome=yes -p PrivateTmp=yes -p PrivateDevices=yes -p ProtectKernelTunables=yes -p ProtectKernelModules=yes -p ProtectControlGroups=yes -p RestrictSUIDSGID=yes -p CapabilityBoundingSet= -p RestrictAddressFamilies="AF_INET AF_INET6 AF_UNIX" -p "ReadOnlyPaths=$STATE $PRIOR" -p "ReadWritePaths=$RUN/results" -p "InaccessiblePaths=/var/lib/portfolio-capital-engine /var/lib/portfolio-control-center /etc/portfolio /opt/mofid-agent /run/mofid-browser" -p CPUQuota=50% -p Nice=15 -p MemoryMax=384M -p LimitFSIZE=32M -p TimeoutStartSec=220s /usr/bin/python3 -B "$RUN/template_batch.py" --map "$APP/market-map.json" --db "$STATE/persistent-collection.sqlite3" --output-dir "$RUN/results" --replay-source "$PRIOR" || RC=$?
echo "TEMPLATE_BATCH_EXIT: $RC"
for u in portfolio-codal-collector.timer portfolio-codal-progress.timer portfolio-codal-identity-refresh.timer; do systemctl is-active "$u"; done
echo "PRODUCTION_FILES: NOT_MODIFIED"
echo "AUTOMATIC_RETRY: DISABLED"
echo "RESULT: $RUN/results/template-batch.json"
echo "TRADING_DECISION: NO_TRADE"
exit "$RC"
)
