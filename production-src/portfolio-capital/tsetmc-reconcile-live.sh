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
git diff --exit-code a6c3d8b11406115eb8f6a50948eefd3a78e2d392 HEAD -- production-src/mofid-agent production-src/portfolio-mcp production-src/portfolio-status production-src/portfolio-research production-src/portfolio-capital/pipeline database control-center
python3 -B tests/test_capital_tsetmc_daily_pilot.py -v
python3 -B tests/test_capital_tsetmc_reconcile.py -v
RUN=$(mktemp -d "$BASE/tsetmc-reconciliation-XXXXXX")
chmod 700 "$RUN"
install -d -m 700 "$RUN/portfolio-capital" "$RUN/portfolio-research" "$RUN/results"
install -m 644 production-src/portfolio-capital/{tsetmc_daily_pilot,tsetmc_reconcile}.py "$RUN/portfolio-capital/"
install -m 644 production-src/portfolio-research/engine.py "$RUN/portfolio-research/"
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
echo "RUN_DIR: $RUN"
systemd-run --unit="capital-tsetmc-reconcile-$$" --wait --collect --pipe \
-p Type=oneshot -p User=root -p Group=root -p UMask=0077 \
-p NoNewPrivileges=yes -p PrivateTmp=yes -p PrivateDevices=yes \
-p ProtectSystem=strict -p ProtectHome=read-only -p PrivateNetwork=yes \
-p ProtectKernelTunables=yes -p ProtectKernelModules=yes -p ProtectControlGroups=yes \
-p CapabilityBoundingSet=CAP_DAC_READ_SEARCH -p RestrictAddressFamilies=AF_UNIX \
-p "ReadWritePaths=$RUN/results" \
-p "InaccessiblePaths=/home/mofid-agent/reports /home/mofid-agent/snap /etc/portfolio /var/lib/portfolio-control-center /var/lib/portfolio-codal-collector /var/lib/portfolio-capital-engine /var/lib/portfolio-final-market /var/lib/portfolio-final-publisher /var/lib/portfolio-capital-public /opt/mofid-agent /run/mofid-browser" \
-p MemoryMax=128M -p CPUQuota=50% -p LimitFSIZE=4M -p TimeoutStartSec=90s \
/usr/bin/python3 -B "$RUN/portfolio-capital/tsetmc_reconcile.py" --output "$RUN/results/tsetmc-reconciliation.json"
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
echo "RESULT: $RUN/results/tsetmc-reconciliation.json"
echo "PRODUCTION_DATABASE: NOT_MODIFIED"
echo "STATISTICAL_RANKING: UNCHANGED"
echo "PUBLIC_REQUESTS: 0"
echo "TRADING_DECISION: NO_TRADE"
)
