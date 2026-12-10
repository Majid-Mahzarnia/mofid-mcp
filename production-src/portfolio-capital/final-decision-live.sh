#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 ]]
ROOT=$(cd -- "$(dirname -- "$0")/../.." && pwd -P)
cd "$ROOT"
BASE=/var/lib/portfolio-capital-audit
[[ -d "$BASE" && ! -L "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
git diff --exit-code 85622d07911af22102f1df496c3c31367ce2ab56 HEAD -- production-src/portfolio-status production-src/portfolio-mcp production-src/portfolio-research production-src/portfolio-capital/engine.py production-src/portfolio-capital/dashboard production-src/portfolio-capital/mcp production-src/portfolio-capital/scheduler production-src/portfolio-capital/codal control-center database
for test in downside_research market_context source_readiness entry_geometry profit_protection portfolio_replay final_decision; do
 python3 -B "tests/test_capital_${test}.py" -v
done
RUN=$(mktemp -d "$BASE/final-decision-XXXXXX")
install -d -m 700 "$RUN/results"
install -m 644 production-src/portfolio-capital/final_decision.py "$RUN/"
echo "RUN_DIR: $RUN"
systemd-run --unit="capital-final-decision-$$" --wait --collect --pipe -p Type=oneshot -p User=root -p Group=root -p UMask=0077 -p NoNewPrivileges=yes -p PrivateNetwork=yes -p RestrictAddressFamilies=AF_UNIX -p ProtectSystem=strict -p ProtectHome=yes -p PrivateTmp=yes -p PrivateDevices=yes -p CapabilityBoundingSet=CAP_DAC_READ_SEARCH -p "ReadOnlyPaths=$BASE" -p "ReadWritePaths=$RUN/results" -p "InaccessiblePaths=/var/lib/portfolio-codal-collector /var/lib/portfolio-control-center /etc/portfolio /run/mofid-browser" -p MemoryMax=1024M -p CPUQuota=50% -p LimitFSIZE=32M -p TimeoutStartSec=120s /usr/bin/python3 -B "$RUN/final_decision.py" --downside "$BASE/downside-research-v1BHG2/results/downside-research.json" --context "$BASE/market-context-8mEJk2/results/market-context.json" --readiness "$BASE/source-readiness-YH00hJ/results/source-readiness.json" --entry "$BASE/entry-geometry-ioaxCx/results/entry-geometry.json" --replay "$BASE/portfolio-replay-MROfGL/results/portfolio-replay.json" --fundamental "$BASE/codal-fundamental-quality-Yoe4DI/results/fundamental-quality.json" --portfolio "$BASE/profit-protection-4M9jsQ/results/profit-protection.json" --output-dir "$RUN/results"
for u in portfolio-codal-collector.timer portfolio-codal-progress.timer portfolio-codal-identity-refresh.timer; do systemctl is-active "$u"; done
echo "PRODUCTION_FILES: NOT_MODIFIED"
echo "PUBLIC_REQUESTS_BY_TEST: 0"
echo "RESULT: $RUN/results/final-decision.json"
echo "TRADING_DECISION: NO_TRADE"
)
