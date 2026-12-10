#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 && -t 0 ]]
ROOT=$(cd -- "$(dirname -- "$0")/../.." && pwd -P)
cd "$ROOT"
BASE=/var/lib/portfolio-capital-audit
[[ -d "$BASE" && ! -L "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
git diff --exit-code 0bd51e51d27a8a1924f2c1a3a17ab34bb54118d2 HEAD -- production-src/mofid-agent production-src/portfolio-mcp production-src/portfolio-status production-src/portfolio-capital/pipeline database control-center
python3 -B tests/test_capital_tsetmc_daily_pilot.py -v
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
echo "PUBLIC SOURCE: https://cdn.tsetmc.com; four sequential GETs; no broker session"
read -rp 'Type YES to run one independent TSETMC pilot: ' consent
[[ $consent == YES ]]
RUN=$(mktemp -d "$BASE/tsetmc-daily-pilot-XXXXXX")
chmod 700 "$RUN"
install -m 644 production-src/portfolio-capital/tsetmc_daily_pilot.py "$RUN/"
install -d -m 700 "$RUN/results"
echo "RUN_DIR: $RUN"
rc=0
systemd-run --unit="capital-tsetmc-pilot-$$" --wait --collect --pipe \
-p Type=oneshot -p User=root -p Group=root -p UMask=0077 \
-p NoNewPrivileges=yes -p PrivateTmp=yes -p PrivateDevices=yes \
-p ProtectSystem=strict -p ProtectHome=yes -p ProtectKernelTunables=yes \
-p ProtectKernelModules=yes -p ProtectControlGroups=yes -p CapabilityBoundingSet= \
-p RestrictAddressFamilies="AF_UNIX AF_INET AF_INET6" \
-p "ReadWritePaths=$RUN/results" \
-p "InaccessiblePaths=/etc/portfolio /var/lib/portfolio-control-center /var/lib/portfolio-codal-collector /var/lib/portfolio-capital-engine /var/lib/portfolio-final-market /var/lib/portfolio-final-publisher /var/lib/portfolio-capital-public /opt/mofid-agent /run/mofid-browser" \
-p MemoryMax=128M -p CPUQuota=50% -p LimitFSIZE=4M -p TimeoutStartSec=180s \
/usr/bin/python3 -B "$RUN/tsetmc_daily_pilot.py" --output "$RUN/results" || rc=$?
echo "RESULT: $RUN/results/tsetmc-daily-pilot.json"
echo "PRODUCTION_DATABASE: NOT_MODIFIED"
echo "STATISTICAL_RANKING: UNCHANGED"
echo "TRADING_DECISION: NO_TRADE"
if [[ $rc != 0 ]]; then echo "TSETMC_PILOT: SOURCE_REVIEW_REQUIRED"; exit "$rc"; fi
echo "TSETMC_DAILY_CANDIDATES: PASS"
)
