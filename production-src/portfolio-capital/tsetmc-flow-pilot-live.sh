#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 && -t 0 ]]
ROOT=$(cd -- "$(dirname -- "$0")/../.." && pwd -P)
cd "$ROOT"
BASE=/var/lib/portfolio-capital-audit
SRC=production-src/portfolio-capital
[[ -d "$BASE" && ! -L "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
git diff --exit-code b380585e7338ed2f5c5d5625827faae473cfca48 HEAD -- production-src/mofid-agent production-src/portfolio-mcp production-src/portfolio-status production-src/portfolio-research database control-center "$SRC/tsetmc_collector.py" "$SRC/tsetmc_bootstrap.py"
for name in daily_pilot reconcile catalog_pilot catalog_replay collector bootstrap flow_pilot; do
 python3 -B "tests/test_capital_tsetmc_$name.py" -v
done
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
echo "PRICE_TIMER_BEFORE:"
systemctl show portfolio-tsetmc-bootstrap.timer -p ActiveState -p UnitFileState
read -rp 'Type YES for two independent historical money-flow GETs: ' consent
[[ $consent == YES ]]
RUN=$(mktemp -d "$BASE/tsetmc-flow-pilot-XXXXXX")
chmod 700 "$RUN"
install -m 644 "$SRC/tsetmc_daily_pilot.py" "$SRC/tsetmc_flow_pilot.py" "$RUN/"
install -d -m 700 "$RUN/results"
echo "RUN_DIR: $RUN"
rc=0
systemd-run --unit="capital-tsetmc-flow-pilot-$$" --wait --collect --pipe \
-p Type=oneshot -p User=root -p Group=root -p UMask=0077 \
-p NoNewPrivileges=yes -p PrivateTmp=yes -p PrivateDevices=yes \
-p ProtectSystem=strict -p ProtectHome=yes -p ProtectKernelTunables=yes \
-p ProtectKernelModules=yes -p ProtectControlGroups=yes -p CapabilityBoundingSet= \
-p RestrictAddressFamilies="AF_UNIX AF_INET AF_INET6" \
-p "ReadWritePaths=$RUN/results" \
-p "InaccessiblePaths=-/etc/portfolio -/var/lib/portfolio-control-center -/var/lib/portfolio-codal-collector -/var/lib/portfolio-capital-engine -/var/lib/portfolio-final-market -/var/lib/portfolio-final-publisher -/var/lib/portfolio-capital-public -/opt/mofid-agent -/run/mofid-browser -$BASE/tsetmc-collector-v1" \
-p MemoryMax=192M -p CPUQuota=50% -p LimitFSIZE=8M -p TimeoutStartSec=90s \
/usr/bin/python3 -B "$RUN/tsetmc_flow_pilot.py" --output "$RUN/results" || rc=$?
echo "RESULT: $RUN/results/tsetmc-flow-pilot.json"
echo "PRICE_TIMER_AFTER:"
systemctl show portfolio-tsetmc-bootstrap.timer -p ActiveState -p UnitFileState
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
echo "PRODUCTION_DATABASE: NOT_MODIFIED"
echo "STATISTICAL_RANKING: UNCHANGED"
echo "TRADING_DECISION: NO_TRADE"
if [[ $rc != 0 ]]; then echo "FLOW_PILOT: SOURCE_REVIEW_REQUIRED";exit "$rc";fi
echo "FLOW_CANDIDATES: PASS"
)
