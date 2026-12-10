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
git diff --exit-code ce235c7c3ba00810293617119e615503ca24b9c5 HEAD -- production-src/mofid-agent production-src/portfolio-mcp production-src/portfolio-status production-src/portfolio-research database control-center
python3 -B tests/test_capital_tsetmc_daily_pilot.py -v
python3 -B tests/test_capital_tsetmc_reconcile.py -v
python3 -B tests/test_capital_tsetmc_catalog_pilot.py -v
python3 -B tests/test_capital_tsetmc_catalog_replay.py -v
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
read -rp 'Type YES to replay the archived catalog and verify up to two identities: ' consent
[[ $consent == YES ]]
RUN=$(mktemp -d "$BASE/tsetmc-catalog-replay-XXXXXX")
chmod 700 "$RUN"
install -m 644 production-src/portfolio-capital/{tsetmc_daily_pilot,tsetmc_catalog_pilot,tsetmc_catalog_replay}.py "$RUN/"
install -d -m 700 "$RUN/results"
echo "RUN_DIR: $RUN"
rc=0
systemd-run --unit="capital-tsetmc-catalog-replay-$$" --wait --collect --pipe \
-p Type=oneshot -p User=root -p Group=root -p UMask=0077 \
-p NoNewPrivileges=yes -p PrivateTmp=yes -p PrivateDevices=yes \
-p ProtectSystem=strict -p ProtectHome=read-only -p ProtectKernelTunables=yes \
-p ProtectKernelModules=yes -p ProtectControlGroups=yes -p CapabilityBoundingSet=CAP_DAC_READ_SEARCH \
-p RestrictAddressFamilies="AF_UNIX AF_INET AF_INET6" \
-p "ReadWritePaths=$RUN/results" \
-p "InaccessiblePaths=/home/mofid-agent/reports /home/mofid-agent/snap /etc/portfolio /var/lib/portfolio-control-center /var/lib/portfolio-codal-collector /var/lib/portfolio-capital-engine /var/lib/portfolio-final-market /var/lib/portfolio-final-publisher /var/lib/portfolio-capital-public /opt/mofid-agent /run/mofid-browser" \
-p MemoryMax=192M -p CPUQuota=50% -p LimitFSIZE=16M -p TimeoutStartSec=100s \
/usr/bin/python3 -B "$RUN/tsetmc_catalog_replay.py" --output "$RUN/results" || rc=$?
echo "RESULT: $RUN/results/tsetmc-catalog-replay.json"
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
echo "PRODUCTION_DATABASE: NOT_MODIFIED"
echo "STATISTICAL_RANKING: UNCHANGED"
echo "TRADING_DECISION: NO_TRADE"
if [[ $rc != 0 ]]; then echo "CATALOG_REPLAY: SOURCE_REVIEW_REQUIRED"; exit "$rc"; fi
echo "CATALOG_MAPPING_CANDIDATES: PASS"
)
