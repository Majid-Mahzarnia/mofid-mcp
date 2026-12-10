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
RUN=$(mktemp -d "$BASE/codal-XXXXXX")
chmod 755 "$RUN"
install -m 644 "$ROOT/production-src/portfolio-capital/codal/discovery.py" "$RUN/discovery.py"
install -d -m 700 -o mofid-agent -g mofid-agent "$RUN/export"
install -d -m 700 -o nobody -g nogroup "$RUN/results"
echo "SOURCE_COMMIT: $(git -C "$ROOT" rev-parse HEAD)"
echo "CODAL_AUDIT_DIR: $RUN"
echo "No existing service, database, routing or permission changes"
common=(-p Type=oneshot -p NoNewPrivileges=yes -p PrivateTmp=yes -p PrivateDevices=yes
 -p ProtectSystem=strict -p ProtectKernelTunables=yes -p ProtectKernelModules=yes
 -p ProtectControlGroups=yes -p RestrictSUIDSGID=yes -p CapabilityBoundingSet=
 -p CPUQuota=50% -p Nice=15 -p MemoryMax=384M -p LimitFSIZE=32M)
systemd-run --unit="capital-codal-export-$$" --wait --collect --pipe "${common[@]}" \
 -p User=mofid-agent -p Group=mofid-agent -p PrivateNetwork=yes -p ProtectHome=read-only \
 -p RestrictAddressFamilies=AF_UNIX -p "ReadWritePaths=$RUN/export" -p TimeoutStartSec=30s \
 /usr/bin/python3 -B "$RUN/discovery.py" --export-universe "$RUN/export/universe.json"
install -m 644 -o root -g root "$RUN/export/universe.json" "$RUN/universe.json"
echo "CODAL_NETWORK_PROBE: max 6 HTTPS GET requests; stop on first failure"
rc=0
systemd-run --unit="capital-codal-discovery-$$" --wait --collect --pipe "${common[@]}" \
 -p User=nobody -p Group=nogroup -p ProtectHome=yes -p PrivateNetwork=no \
 -p RestrictAddressFamilies="AF_INET AF_INET6 AF_UNIX" -p "ReadWritePaths=$RUN/results" \
 -p "InaccessiblePaths=/var/lib/portfolio-capital-engine /var/lib/portfolio-control-center /etc/portfolio /opt/mofid-agent /run/mofid-browser" \
 -p TimeoutStartSec=210s \
 /usr/bin/python3 -B "$RUN/discovery.py" --universe "$RUN/universe.json" --output-dir "$RUN/results" || rc=$?
echo "CODAL_PROBE_EXIT: $rc"
echo "RESULT: $RUN/results/codal-discovery.json"
echo "Send terminal output only; do not retry automatically on HTTP 403/429 or CAPTCHA."
exit "$rc"
)
