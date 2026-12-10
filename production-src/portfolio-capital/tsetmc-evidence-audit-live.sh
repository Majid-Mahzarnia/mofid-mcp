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
git diff --exit-code 2ddde05f784f15456c8c274f347d7d4d9c339593 HEAD -- production-src/mofid-agent production-src/portfolio-mcp production-src/portfolio-status production-src/portfolio-research database control-center "$SRC/tsetmc_collector.py" "$SRC/tsetmc_bootstrap.py"
for name in daily_pilot reconcile catalog_pilot catalog_replay collector bootstrap flow_pilot evidence_audit; do
 python3 -B "tests/test_capital_tsetmc_$name.py" -v
done
RUN=$(mktemp -d "$BASE/tsetmc-evidence-audit-XXXXXX")
install -d -m 700 "$RUN/portfolio-capital" "$RUN/portfolio-research" "$RUN/results"
install -m 644 "$SRC"/{tsetmc_daily_pilot,tsetmc_catalog_pilot,tsetmc_catalog_replay,tsetmc_collector,tsetmc_evidence_audit}.py "$RUN/portfolio-capital/"
install -m 644 production-src/portfolio-research/engine.py "$RUN/portfolio-research/"
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
echo "RUN_DIR: $RUN"
rc=0
systemd-run --unit="capital-tsetmc-evidence-audit-$$" --wait --collect --pipe \
-p Type=oneshot -p User=root -p Group=root -p UMask=0077 \
-p NoNewPrivileges=yes -p PrivateTmp=yes -p PrivateDevices=yes \
-p ProtectSystem=strict -p ProtectHome=read-only -p PrivateNetwork=yes \
-p ProtectKernelTunables=yes -p ProtectKernelModules=yes -p ProtectControlGroups=yes \
-p CapabilityBoundingSet=CAP_DAC_READ_SEARCH -p RestrictAddressFamilies=AF_UNIX \
-p "ReadWritePaths=$RUN/results" \
-p "InaccessiblePaths=-/home/mofid-agent/reports -/home/mofid-agent/snap -/etc/portfolio -/var/lib/portfolio-control-center -/var/lib/portfolio-codal-collector -/var/lib/portfolio-final-market -/var/lib/portfolio-final-publisher -/opt/mofid-agent -/run/mofid-browser" \
-p MemoryMax=256M -p CPUQuota=50% -p LimitFSIZE=4M -p TimeoutStartSec=180s \
/usr/bin/python3 -B "$RUN/portfolio-capital/tsetmc_evidence_audit.py" --output "$RUN/results/tsetmc-evidence-audit.json" || rc=$?
echo "RESULT: $RUN/results/tsetmc-evidence-audit.json"
systemctl show portfolio-tsetmc-bootstrap.timer -p ActiveState -p UnitFileState
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
echo "PRODUCTION_DATABASE: NOT_MODIFIED"
echo "STATISTICAL_RANKING: UNCHANGED"
echo "PUBLIC_REQUESTS: 0"
echo "TRADING_DECISION: NO_TRADE"
exit "$rc"
)
