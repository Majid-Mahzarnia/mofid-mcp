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
git diff --exit-code 6e2bdd8e4fc406dbd4fe419c6c600f3c454371da HEAD -- production-src/mofid-agent production-src/portfolio-mcp production-src/portfolio-status production-src/portfolio-research database control-center
python3 -B tests/test_capital_tsetmc_daily_pilot.py -v
python3 -B tests/test_capital_tsetmc_reconcile.py -v
python3 -B tests/test_capital_tsetmc_catalog_pilot.py -v
python3 -B tests/test_capital_tsetmc_catalog_replay.py -v
python3 -B tests/test_capital_tsetmc_collector.py -v
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
RUN="$BASE/tsetmc-collector-v1"
[[ ! -e "$RUN" && ! -L "$RUN" ]] || { echo "EXISTING_COLLECTOR_STATE: REVIEW; no reinitialization";exit 2; }
read -rp 'Type YES to initialize a separate 609-symbol queue and capture two verified-identity samples (max 6 GETs): ' consent
[[ $consent == YES ]]
mkdir -m 700 "$RUN"
install -d -m 700 "$RUN/code" "$RUN/state"
install -m 644 production-src/portfolio-capital/{tsetmc_daily_pilot,tsetmc_catalog_pilot,tsetmc_catalog_replay,tsetmc_collector}.py "$RUN/code/"
echo "STATE_DIR: $RUN/state"
common=(-p Type=oneshot -p User=root -p Group=root -p UMask=0077
 -p NoNewPrivileges=yes -p PrivateTmp=yes -p PrivateDevices=yes -p ProtectSystem=strict
 -p ProtectKernelTunables=yes -p ProtectKernelModules=yes -p ProtectControlGroups=yes
 -p "ReadWritePaths=$RUN/state" -p MemoryMax=192M -p CPUQuota=50% -p LimitFSIZE=128M)
hidden="-/home/mofid-agent/reports -/home/mofid-agent/snap -/etc/portfolio -/var/lib/portfolio-control-center -/var/lib/portfolio-codal-collector -/var/lib/portfolio-capital-engine -/var/lib/portfolio-final-market -/var/lib/portfolio-final-publisher -/var/lib/portfolio-capital-public -/opt/mofid-agent -/run/mofid-browser"
systemd-run --unit="capital-tsetmc-queue-init-$$" --wait --collect --pipe "${common[@]}" \
 -p ProtectHome=read-only -p PrivateNetwork=yes -p CapabilityBoundingSet=CAP_DAC_READ_SEARCH \
 -p RestrictAddressFamilies=AF_UNIX -p "InaccessiblePaths=$hidden" -p TimeoutStartSec=90s \
 /usr/bin/python3 -B "$RUN/code/tsetmc_collector.py" init
rc=0
systemd-run --unit="capital-tsetmc-queue-pilot-$$" --wait --collect --pipe "${common[@]}" \
 -p ProtectHome=yes -p CapabilityBoundingSet= -p RestrictAddressFamilies="AF_UNIX AF_INET AF_INET6" \
 -p "InaccessiblePaths=$hidden -$BASE/tsetmc-daily-pilot-Q6ulzg -$BASE/tsetmc-catalog-pilot-l4tutA -$BASE/tsetmc-catalog-replay-hMHGpn" \
 -p TimeoutStartSec=210s /usr/bin/python3 -B "$RUN/code/tsetmc_collector.py" pilot || rc=$?
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
echo "PRODUCTION_DATABASE: NOT_MODIFIED"
echo "STATISTICAL_RANKING: UNCHANGED"
echo "TRADING_DECISION: NO_TRADE"
if [[ $rc != 0 ]]; then echo "COLLECTOR_PILOT: REVIEW_REQUIRED";exit "$rc";fi
echo "COLLECTOR_PILOT: PASS"
)
