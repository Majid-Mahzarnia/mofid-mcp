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
BASE=/var/lib/portfolio-capital-audit
[[ -d "$BASE" && ! -L "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
git diff --exit-code 62c6c908016befda0b55f0fc20ddf53217274377 HEAD -- production-src/portfolio-status production-src/portfolio-mcp production-src/portfolio-capital/engine.py production-src/portfolio-capital/codal/worker.py production-src/portfolio-capital/codal/scheduler control-center
for f in discovery statements multisheet normalization_preflight market_map incremental worker progress restatement_inventory statement_plan; do cmp "$CODE/$f.py" "$APP/$f.py"; done
for test in accounting multisheet normalization statement_plan financial_evidence template_batch accounting_extension fundamental_quality; do
    LOG=$(mktemp /root/atlas-fundamental-quality-test-XXXXXX.log)
    if ! python3 -B "tests/test_capital_codal_${test}.py" -v >"$LOG" 2>&1; then tail -n 80 "$LOG"; exit 2; fi
    echo "PASS: $test"
done
RUN=$(mktemp -d "$BASE/codal-fundamental-quality-XXXXXX")
chmod 700 "$RUN"
echo "RUN_DIR: $RUN"
install -o root -g root -m 644 "$CODE/"{discovery,statements,multisheet,normalization_preflight,market_map,incremental,worker,restatement_inventory,statement_plan,accounting,template_batch,accounting_extension,fundamental_quality}.py "$RUN/"
install -d -o root -g root -m 700 "$RUN/results"
# Root is only needed to read the separate, private audit directories owned by different service accounts.
# The transient unit has no network and only its new result directory is writable.
systemd-run --unit="capital-fundamental-quality-$$" --wait --collect --pipe -p Type=oneshot -p User=root -p Group=root -p UMask=0077 -p NoNewPrivileges=yes -p PrivateNetwork=yes -p RestrictAddressFamilies=AF_UNIX -p ProtectSystem=strict -p ProtectHome=yes -p PrivateTmp=yes -p PrivateDevices=yes -p CapabilityBoundingSet=CAP_DAC_READ_SEARCH -p "ReadOnlyPaths=$BASE" -p "ReadWritePaths=$RUN/results" -p "InaccessiblePaths=/var/lib/portfolio-codal-collector /var/lib/portfolio-capital-engine /var/lib/portfolio-control-center /etc/portfolio /opt/mofid-agent /run/mofid-browser" -p MemoryMax=384M -p CPUQuota=50% -p LimitFSIZE=32M -p TimeoutStartSec=90s /usr/bin/python3 -B "$RUN/fundamental_quality.py" --fayra "$BASE/codal-financial-evidence-y2R35q/results" --extension "$BASE/codal-accounting-extension-3hQiZ9/results" --raw-batch "$BASE/codal-template-batch-MclqDG/results" --output-dir "$RUN/results"
for u in portfolio-codal-collector.timer portfolio-codal-progress.timer portfolio-codal-identity-refresh.timer; do systemctl is-active "$u"; done
echo "FUNDAMENTAL_QUALITY_LEDGER: PASS"
echo "PRODUCTION_FILES: NOT_MODIFIED"
echo "PUBLIC_REQUESTS_BY_TEST: 0"
echo "RESULT: $RUN/results/fundamental-quality.json"
echo "TRADING_DECISION: NO_TRADE"
)
