#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 && $# -eq 1 ]] || { echo "Run as root with prior Codal discovery directory"; exit 1; }
ROOT=$(cd -- "$(dirname -- "$0")/../../.." && pwd -P)
BASE=/var/lib/portfolio-capital-audit
[[ ! -L "$BASE" && -d "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
[[ -z $(git -C "$ROOT" status --porcelain --untracked-files=no) ]]
[[ $(git -C "$ROOT" hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
PRIOR=$(realpath -e -- "$1")
[[ "$PRIOR" =~ ^/var/lib/portfolio-capital-audit/codal-[A-Za-z0-9]+$ && ! -L "$1" && -d "$PRIOR" && ! -L "$PRIOR/results" && $(stat -c '%u:%a' "$PRIOR") == 0:755 ]]
RUN=$(mktemp -d "$BASE/codal-market-map-XXXXXX")
chmod 755 "$RUN"
install -m 644 "$ROOT/production-src/portfolio-capital/codal/"{discovery,statements,multisheet,normalization_preflight,market_map}.py "$RUN/"
install -d -m 700 -o mofid-agent -g mofid-agent "$RUN/export"
install -d -m 700 -o nobody -g nogroup "$RUN/results"
echo "SOURCE_COMMIT: $(git -C "$ROOT" rev-parse HEAD)"
echo "MARKET_MAP_DIR: $RUN"
echo "OFFLINE ONLY: public identities, no new Codal requests, no changes to existing databases or services"
common=(-p Type=oneshot -p NoNewPrivileges=yes -p PrivateTmp=yes -p PrivateDevices=yes
 -p ProtectSystem=strict -p ProtectKernelTunables=yes -p ProtectKernelModules=yes
 -p ProtectControlGroups=yes -p RestrictSUIDSGID=yes -p CapabilityBoundingSet=
 -p PrivateNetwork=yes -p RestrictAddressFamilies=AF_UNIX
 -p CPUQuota=50% -p Nice=15 -p MemoryMax=384M -p LimitFSIZE=32M)
systemd-run --unit="capital-codal-map-export-$$" --wait --collect --pipe "${common[@]}" \
 -p User=mofid-agent -p Group=mofid-agent -p ProtectHome=read-only \
 -p "ReadWritePaths=$RUN/export" -p TimeoutStartSec=30s \
 /usr/bin/python3 -B "$RUN/market_map.py" --export-universe "$RUN/export/universe.json"
python3 -B - "$RUN/export/universe.json" "$RUN/universe.json" <<'PY'
import os,sys,stat,pwd
src,dst=sys.argv[1:]
fd=os.open(src,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
with os.fdopen(fd,"rb") as f:
    st=os.fstat(f.fileno())
    assert stat.S_ISREG(st.st_mode) and st.st_uid==pwd.getpwnam("mofid-agent").pw_uid and 0<st.st_size<=4*1024*1024
    raw=f.read(4*1024*1024+1)
assert len(raw)<=4*1024*1024
fd=os.open(dst,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o644)
with os.fdopen(fd,"wb") as f:
    os.fchmod(f.fileno(),0o644)
    f.write(raw)
PY
runuser -u nobody -- test -r "$RUN/universe.json"
for f in codal-discovery.json response-01.json response-02.json; do
 runuser -u nobody -- test -r "$PRIOR/results/$f"
done
systemd-run --unit="capital-codal-market-map-$$" --wait --collect --pipe "${common[@]}" \
 -p User=nobody -p Group=nogroup -p ProtectHome=yes \
 -p "ReadWritePaths=$RUN/results" \
 -p "InaccessiblePaths=/var/lib/portfolio-capital-engine /var/lib/portfolio-control-center /etc/portfolio /opt/mofid-agent /run/mofid-browser" \
 -p TimeoutStartSec=90s \
 /usr/bin/python3 -B "$RUN/market_map.py" --source "$PRIOR/results" --universe "$RUN/universe.json" --output-dir "$RUN/results"
echo "RESULT: $RUN/results/market-map.json"
echo "SQLITE: $RUN/results/market-collection-research.sqlite3"
echo "Queue is offline and has not issued requests; send console summary."
)
