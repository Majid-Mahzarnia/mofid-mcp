#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 ]] || { echo "Run using sudo bash"; exit 1; }
ROOT=$(cd -- "$(dirname -- "$0")/../../.." && pwd -P)
BASE=/var/lib/portfolio-capital-audit
[[ ! -L "$BASE" && -d "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
[[ -z $(git -C "$ROOT" status --porcelain --untracked-files=no) ]]
[[ $(git -C "$ROOT" hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
for u in portfolio-mcp portfolio-capital-engine.timer portfolio-control-center; do
 if [[ "$u" == *.timer ]]; then systemctl is-active --quiet "$u"; else systemctl is-active --quiet "$u.service"; fi
done
RUN=$(mktemp -d "$BASE/fundamental-XXXXXX")
chmod 755 "$RUN"
install -m 644 "$ROOT/production-src/portfolio-capital/fundamental/audit.py" "$RUN/audit.py"
install -d -m 700 -o mofid-agent -g mofid-agent "$RUN/results"
echo "SOURCE_COMMIT: $(git -C "$ROOT" rev-parse HEAD)"
echo "FUNDAMENTAL_AUDIT_DIR: $RUN"
echo "No existing service, ranking, database or permissions changes"
systemd-run --unit="capital-fundamental-audit-$$" --wait --collect --pipe \
 -p Type=oneshot -p User=mofid-agent -p Group=mofid-agent \
 -p NoNewPrivileges=yes -p PrivateNetwork=yes -p PrivateTmp=yes \
 -p PrivateDevices=yes -p ProtectSystem=strict -p ProtectHome=read-only \
 -p ProtectKernelTunables=yes -p ProtectKernelModules=yes -p ProtectControlGroups=yes \
 -p RestrictSUIDSGID=yes -p CapabilityBoundingSet= -p RestrictAddressFamilies=AF_UNIX \
 -p "ReadWritePaths=$RUN/results" -p CPUQuota=100% -p Nice=15 -p IOWeight=20 \
 -p MemoryMax=768M -p TimeoutStartSec=180s -p LimitFSIZE=32M \
 /usr/bin/python3 -B "$RUN/audit.py" --output "$RUN/results/fundamental-audit.json"
echo "RESULT: $RUN/results/fundamental-audit.json"
echo "Send the aggregate terminal output only."
)
