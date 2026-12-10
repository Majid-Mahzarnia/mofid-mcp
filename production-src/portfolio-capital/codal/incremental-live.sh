#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 && $# -eq 1 ]] || { echo "Run as root with prior market map directory"; exit 1; }
ROOT=$(cd -- "$(dirname -- "$0")/../../.." && pwd -P)
BASE=/var/lib/portfolio-capital-audit
[[ ! -L "$BASE" && -d "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
[[ -z $(git -C "$ROOT" status --porcelain --untracked-files=no) ]]
[[ $(git -C "$ROOT" hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
PRIOR=$(realpath -e -- "$1")
[[ "$PRIOR" =~ ^/var/lib/portfolio-capital-audit/codal-market-map-[A-Za-z0-9]+$ && ! -L "$1" && -d "$PRIOR" && ! -L "$PRIOR/results" && $(stat -c '%u:%a' "$PRIOR") == 0:755 ]]
RUN=$(mktemp -d "$BASE/codal-incremental-XXXXXX")
chmod 755 "$RUN"
install -m 644 "$ROOT/production-src/portfolio-capital/codal/"{discovery,statements,multisheet,normalization_preflight,market_map,incremental}.py "$RUN/"
install -d -m 700 -o nobody -g nogroup "$RUN/results"
runuser -u nobody -- test -r "$PRIOR/results/market-map.json"
echo "SOURCE_COMMIT: $(git -C "$ROOT" rev-parse HEAD)"
echo "INCREMENTAL_DIR: $RUN"
echo "PILOT ONLY: 1 queued issuer, at most 4 public requests; no automatic retry or existing database changes"
rc=0
systemd-run --unit="capital-codal-incremental-$$" --wait --collect --pipe \
 -p Type=oneshot -p User=nobody -p Group=nogroup -p NoNewPrivileges=yes \
 -p PrivateTmp=yes -p PrivateDevices=yes -p ProtectSystem=strict -p ProtectHome=yes \
 -p ProtectKernelTunables=yes -p ProtectKernelModules=yes -p ProtectControlGroups=yes \
 -p RestrictSUIDSGID=yes -p CapabilityBoundingSet= -p RestrictAddressFamilies="AF_INET AF_INET6 AF_UNIX" \
 -p "ReadWritePaths=$RUN/results" \
 -p "InaccessiblePaths=/var/lib/portfolio-capital-engine /var/lib/portfolio-control-center /etc/portfolio /opt/mofid-agent /run/mofid-browser" \
 -p CPUQuota=50% -p Nice=15 -p MemoryMax=384M -p LimitFSIZE=32M -p TimeoutStartSec=150s \
 /usr/bin/python3 -B "$RUN/incremental.py" --map "$PRIOR/results/market-map.json" --output-dir "$RUN/results" || rc=$?
echo "INCREMENTAL_EXIT: $rc"
echo "RESULT: $RUN/results/incremental-pilot.json"
echo "SQLITE: $RUN/results/incremental-collection.sqlite3"
echo "No automatic resume or retry; send console summary."
exit "$rc"
)
