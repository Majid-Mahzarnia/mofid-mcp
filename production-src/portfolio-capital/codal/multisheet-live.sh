#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 && $# -eq 1 ]] || { echo "Run as root with prior statement pilot directory"; exit 1; }
ROOT=$(cd -- "$(dirname -- "$0")/../../.." && pwd -P)
BASE=/var/lib/portfolio-capital-audit
[[ ! -L "$BASE" && -d "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
[[ -z $(git -C "$ROOT" status --porcelain --untracked-files=no) ]]
[[ $(git -C "$ROOT" hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
PRIOR=$(realpath -e -- "$1")
[[ "$PRIOR" =~ ^/var/lib/portfolio-capital-audit/codal-statements-[A-Za-z0-9]+$ && ! -L "$1" && -d "$PRIOR" && ! -L "$PRIOR/results" && $(stat -c '%u:%a' "$PRIOR") == 0:755 ]]
RUN=$(mktemp -d "$BASE/codal-multisheet-XXXXXX")
chmod 755 "$RUN"
install -m 644 "$ROOT/production-src/portfolio-capital/codal/"{discovery,statements,multisheet}.py "$RUN/"
install -d -m 755 -o root -g root "$RUN/source"
install -d -m 700 -o nobody -g nogroup "$RUN/results"
python3 -B - "$PRIOR/results" "$RUN/source" <<'PY'
import os,sys,stat,pwd
from pathlib import Path
src,dst=map(Path,sys.argv[1:])
uid=pwd.getpwnam("nobody").pw_uid
for name in ("statement-pilot.json","statement-1650595.html","statement-1650044.html","statement-1650540.html"):
    fd=os.open(src/name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        info=os.fstat(f.fileno())
        assert stat.S_ISREG(info.st_mode) and info.st_uid==uid and 0<info.st_size<=16*1024*1024
        data=f.read(16*1024*1024+1)
    assert len(data)<=16*1024*1024
    fd=os.open(dst/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o644)
    with os.fdopen(fd,"wb") as f:
        os.fchmod(f.fileno(),0o644)
        f.write(data)
print("PUBLIC_STATEMENT_INPUTS: PASS 4")
PY
for name in statement-pilot.json statement-{1650595,1650044,1650540}.html; do
 runuser -u nobody -- test -r "$RUN/source/$name"
done
echo "PUBLIC_INPUT_READ_AS_NOBODY: PASS"
echo "SOURCE_COMMIT: $(git -C "$ROOT" rev-parse HEAD)"
echo "MULTISHEET_PILOT_DIR: $RUN"
echo "At most nine requests, five seconds between starts, no redirects or automatic retries"
rc=0
systemd-run --unit="capital-codal-multisheet-$$" --wait --collect --pipe \
 -p Type=oneshot -p User=nobody -p Group=nogroup -p NoNewPrivileges=yes \
 -p PrivateTmp=yes -p PrivateDevices=yes -p ProtectSystem=strict -p ProtectHome=yes \
 -p ProtectKernelTunables=yes -p ProtectKernelModules=yes -p ProtectControlGroups=yes \
 -p RestrictSUIDSGID=yes -p CapabilityBoundingSet= -p RestrictAddressFamilies="AF_INET AF_INET6 AF_UNIX" \
 -p "ReadWritePaths=$RUN/results" \
 -p "InaccessiblePaths=/var/lib/portfolio-capital-engine /var/lib/portfolio-control-center /etc/portfolio /opt/mofid-agent /run/mofid-browser" \
 -p CPUQuota=50% -p Nice=15 -p MemoryMax=512M -p LimitFSIZE=32M -p TimeoutStartSec=300s \
 /usr/bin/python3 -B "$RUN/multisheet.py" --source "$RUN/source" --output-dir "$RUN/results" || rc=$?
echo "MULTISHEET_PILOT_EXIT: $rc"
echo "RESULT: $RUN/results/multisheet-pilot.json"
echo "No existing database or service changes; send console summary only."
exit "$rc"
)
