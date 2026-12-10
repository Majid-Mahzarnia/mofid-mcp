#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 && $# -eq 3 ]] || { echo "Run as root with normalization, multisheet, statement directories"; exit 1; }
ROOT=$(cd -- "$(dirname -- "$0")/../../.." && pwd -P)
BASE=/var/lib/portfolio-capital-audit
[[ ! -L "$BASE" && -d "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
[[ -z $(git -C "$ROOT" status --porcelain --untracked-files=no) ]]
[[ $(git -C "$ROOT" hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
check_dir() {
 local arg="$1" type="$2" prior
 prior=$(realpath -e -- "$arg")
 [[ "$prior" =~ ^/var/lib/portfolio-capital-audit/codal-$type-[A-Za-z0-9]+$ && ! -L "$arg" && -d "$prior" && ! -L "$prior/results" && $(stat -c '%u:%a' "$prior") == 0:755 ]]
 printf '%s\n' "$prior/results"
}
PRE=$(check_dir "$1" normalization)
MULTI=$(check_dir "$2" multisheet)
STATEMENT=$(check_dir "$3" statements)
RUN=$(mktemp -d "$BASE/codal-accounting-XXXXXX")
chmod 755 "$RUN"
install -m 644 "$ROOT/production-src/portfolio-capital/codal/"{discovery,statements,multisheet,normalization_preflight,accounting}.py "$RUN/"
install -d -m 700 -o nobody -g nogroup "$RUN/results"
echo "SOURCE_COMMIT: $(git -C "$ROOT" rev-parse HEAD)"
echo "ACCOUNTING_DIR: $RUN"
echo "OFFLINE ONLY: rebuild hashed evidence; independent SQLite; existing services and databases unchanged"
rc=0
systemd-run --unit="capital-codal-accounting-$$" --wait --collect --pipe \
 -p Type=oneshot -p User=nobody -p Group=nogroup -p NoNewPrivileges=yes \
 -p PrivateTmp=yes -p PrivateDevices=yes -p ProtectSystem=strict -p ProtectHome=yes -p PrivateNetwork=yes \
 -p ProtectKernelTunables=yes -p ProtectKernelModules=yes -p ProtectControlGroups=yes \
 -p RestrictSUIDSGID=yes -p CapabilityBoundingSet= -p RestrictAddressFamilies=AF_UNIX \
 -p "ReadWritePaths=$RUN/results" \
 -p "InaccessiblePaths=/var/lib/portfolio-capital-engine /var/lib/portfolio-control-center /etc/portfolio /opt/mofid-agent /run/mofid-browser" \
 -p CPUQuota=50% -p Nice=15 -p MemoryMax=384M -p LimitFSIZE=32M -p TimeoutStartSec=90s \
 /usr/bin/python3 -B "$RUN/accounting.py" --preflight "$PRE" --multi "$MULTI" --statement "$STATEMENT" --output-dir "$RUN/results" || rc=$?
echo "ACCOUNTING_EXIT: $rc"
echo "RESULT: $RUN/results/accounting-pilot.json"
echo "SQLITE: $RUN/results/fundamental-research.sqlite3"
echo "Exit 2 indicates incomplete checks; send console summary."
exit "$rc"
)
