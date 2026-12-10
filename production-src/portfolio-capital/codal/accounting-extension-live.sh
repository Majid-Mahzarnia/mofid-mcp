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
BASE=/var/lib/portfolio-capital-audit
PRIOR=$(realpath -e -- "$1")
[[ "$PRIOR" =~ ^/var/lib/portfolio-capital-audit/codal-template-batch-[A-Za-z0-9]+/results$ ]]
[[ -d "$BASE" && ! -L "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
git diff --exit-code e9b1c7493f00f3ebeaae7a230750ab471809f1ed HEAD -- production-src/portfolio-status production-src/portfolio-mcp production-src/portfolio-capital/engine.py production-src/portfolio-capital/codal/worker.py production-src/portfolio-capital/codal/scheduler control-center
for f in discovery statements multisheet normalization_preflight market_map incremental worker progress restatement_inventory statement_plan; do cmp "$CODE/$f.py" "$APP/$f.py"; done
for test in accounting multisheet normalization statement_plan financial_evidence template_batch accounting_extension; do
    LOG=$(mktemp /root/atlas-accounting-extension-test-XXXXXX.log)
    if ! python3 -B "tests/test_capital_codal_${test}.py" -v >"$LOG" 2>&1; then tail -n 80 "$LOG"; exit 2; fi
    echo "PASS: $test"
done
RUN=$(mktemp -d "$BASE/codal-accounting-extension-XXXXXX")
chmod 755 "$RUN"
echo "RUN_DIR: $RUN"
install -o root -g root -m 644 "$CODE/"{discovery,statements,multisheet,normalization_preflight,market_map,incremental,worker,restatement_inventory,statement_plan,accounting,template_batch,accounting_extension}.py "$RUN/"
install -d -o portfolio-codal -g portfolio-codal -m 700 "$RUN/results"
systemd-run --unit="capital-accounting-extension-$$" --wait --collect --pipe -p Type=oneshot -p User=portfolio-codal -p Group=portfolio-codal -p UMask=0077 -p NoNewPrivileges=yes -p PrivateNetwork=yes -p RestrictAddressFamilies=AF_UNIX -p ProtectSystem=strict -p ProtectHome=yes -p PrivateTmp=yes -p PrivateDevices=yes -p CapabilityBoundingSet= -p "ReadOnlyPaths=$PRIOR" -p "ReadWritePaths=$RUN/results" -p "InaccessiblePaths=/var/lib/portfolio-codal-collector /var/lib/portfolio-capital-engine /var/lib/portfolio-control-center /etc/portfolio /opt/mofid-agent /run/mofid-browser" -p MemoryMax=384M -p CPUQuota=50% -p LimitFSIZE=32M -p TimeoutStartSec=90s /usr/bin/python3 -B "$RUN/accounting_extension.py" --source "$PRIOR" --output-dir "$RUN/results"
for u in portfolio-codal-collector.timer portfolio-codal-progress.timer portfolio-codal-identity-refresh.timer; do systemctl is-active "$u"; done
echo "PRODUCTION_FILES: NOT_MODIFIED"
echo "PUBLIC_REQUESTS_BY_TEST: 0"
echo "RESULT: $RUN/results/accounting-extension.json"
echo "TRADING_DECISION: NO_TRADE"
)
