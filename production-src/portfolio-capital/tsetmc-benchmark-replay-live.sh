#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 ]]
ROOT=$(cd -- "$(dirname -- "$0")/../.." && pwd -P)
cd "$ROOT"
BASE=/var/lib/portfolio-capital-audit
SRC=production-src/portfolio-capital
[[ -d "$BASE" && ! -L "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
git diff --exit-code d06b9a78883ff5227f9625e5f4152e20c30a4f50 HEAD -- production-src/portfolio-status production-src/mofid-agent production-src/portfolio-mcp production-src/portfolio-research database control-center "$SRC/portfolio_replay.py" "$SRC/tsetmc_combined_bootstrap.py"
python3 -B tests/test_capital_tsetmc_index_pilot.py -v
python3 -B tests/test_capital_portfolio_replay.py -v
python3 -B tests/test_capital_tsetmc_benchmark_replay.py -v
RUN=$(mktemp -d "$BASE/tsetmc-benchmark-replay-XXXXXX")
install -m 644 "$SRC"/{tsetmc_daily_pilot,tsetmc_catalog_pilot,tsetmc_catalog_replay,tsetmc_index_pilot,tsetmc_benchmark_replay}.py "$RUN/"
install -d -m 700 "$RUN/results"
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
echo "RUN_DIR: $RUN"
systemd-run --unit="capital-benchmark-replay-$$" --wait --collect --pipe \
-p Type=oneshot -p User=root -p Group=root -p UMask=0077 \
-p NoNewPrivileges=yes -p PrivateTmp=yes -p PrivateDevices=yes \
-p ProtectSystem=strict -p ProtectHome=yes -p PrivateNetwork=yes \
-p ProtectKernelTunables=yes -p ProtectKernelModules=yes -p ProtectControlGroups=yes \
-p CapabilityBoundingSet=CAP_DAC_READ_SEARCH -p RestrictAddressFamilies=AF_UNIX \
-p "ReadWritePaths=$RUN/results" \
-p "InaccessiblePaths=-/etc/portfolio -/var/lib/portfolio-control-center -/var/lib/portfolio-codal-collector -/var/lib/portfolio-final-market -/var/lib/portfolio-final-publisher -/opt/mofid-agent -/run/mofid-browser -$BASE/tsetmc-collector-v1" \
-p MemoryMax=192M -p CPUQuota=50% -p LimitFSIZE=8M -p TimeoutStartSec=90s \
/usr/bin/python3 -B "$RUN/tsetmc_benchmark_replay.py" --output "$RUN/results/benchmark-replay.json"
systemctl show portfolio-tsetmc-bootstrap.timer -p ActiveState -p UnitFileState
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
echo "RESULT: $RUN/results/benchmark-replay.json"
echo "PRODUCTION_DATABASE: NOT_MODIFIED"
echo "STATISTICAL_RANKING: UNCHANGED"
echo "PUBLIC_REQUESTS: 0"
echo "TRADING_DECISION: NO_TRADE"
)
