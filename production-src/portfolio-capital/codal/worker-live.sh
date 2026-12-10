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
RUN=$(mktemp -d "$BASE/codal-worker-XXXXXX")
chmod 755 "$RUN"
install -m 644 "$ROOT/production-src/portfolio-capital/codal/"{discovery,statements,multisheet,normalization_preflight,market_map,incremental,worker}.py "$RUN/"
install -d -m 700 -o nobody -g nogroup "$RUN/state"
runuser -u nobody -- test -r "$PRIOR/results/market-map.json"
echo "SOURCE_COMMIT: $(git -C "$ROOT" rev-parse HEAD)"
echo "WORKER_DIR: $RUN"
echo "Two controlled invocations, first budget 2, second budget 6; max 8 requests; no timer or automatic retry"
run_worker() {
 local seq="$1" budget="$2"
 systemd-run --unit="capital-codal-worker-$seq-$$" --wait --collect --pipe \
 -p Type=oneshot -p User=nobody -p Group=nogroup -p UMask=0077 -p NoNewPrivileges=yes \
 -p PrivateTmp=yes -p PrivateDevices=yes -p ProtectSystem=strict -p ProtectHome=yes \
 -p ProtectKernelTunables=yes -p ProtectKernelModules=yes -p ProtectControlGroups=yes \
 -p RestrictSUIDSGID=yes -p CapabilityBoundingSet= -p RestrictAddressFamilies="AF_INET AF_INET6 AF_UNIX" \
 -p "ReadWritePaths=$RUN/state" \
 -p "InaccessiblePaths=/var/lib/portfolio-capital-engine /var/lib/portfolio-control-center /etc/portfolio /opt/mofid-agent /run/mofid-browser" \
 -p CPUQuota=50% -p Nice=15 -p MemoryMax=384M -p LimitFSIZE=32M -p TimeoutStartSec=210s \
 /usr/bin/python3 -B "$RUN/worker.py" --map "$PRIOR/results/market-map.json" --state-dir "$RUN/state" --isin IRO1FOLD0001 --budget "$budget"
}
rc=0
run_worker 1 2 || rc=$?
echo "WORKER_FIRST_EXIT: $rc"
if [[ $rc -eq 0 ]]; then
 # Separate process after deliberate budget checkpoint, not a retry of an error.
 sleep 5
 run_worker 2 6 || rc=$?
 echo "WORKER_SECOND_EXIT: $rc"
fi
echo "WORKER_STATE: $RUN/state/persistent-collection.sqlite3"
echo "WORKER_EXIT: $rc"
exit "$rc"
)
