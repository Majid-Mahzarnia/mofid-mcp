#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 && $# -eq 1 ]] || { echo "Run as root with prior Codal audit directory"; exit 1; }
ROOT=$(cd -- "$(dirname -- "$0")/../../.." && pwd -P)
BASE=/var/lib/portfolio-capital-audit
[[ ! -L "$BASE" && -d "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
[[ -z $(git -C "$ROOT" status --porcelain --untracked-files=no) ]]
[[ $(git -C "$ROOT" hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
PRIOR=$(realpath -e -- "$1")
[[ "$PRIOR" =~ ^/var/lib/portfolio-capital-audit/codal-[A-Za-z0-9]+$ && ! -L "$1" && -d "$PRIOR" && ! -L "$PRIOR/results" && $(stat -c '%u:%a' "$PRIOR") == 0:755 ]]
RUN=$(mktemp -d "$BASE/codal-statements-XXXXXX")
chmod 755 "$RUN"
install -m 644 "$ROOT/production-src/portfolio-capital/codal/"{discovery,statements}.py "$RUN/"
install -d -m 755 -o root -g root "$RUN/source"
install -d -m 700 -o nobody -g nogroup "$RUN/results"
# Only fixed public discovery files; no database or account access.
python3 -B - "$PRIOR/results" "$RUN/source" <<'PY'
import os,sys,stat,pwd
from pathlib import Path
src,dst=map(Path,sys.argv[1:])
uid=pwd.getpwnam("nobody").pw_uid
for name in ["codal-discovery.json"]+[f"response-{n:02d}.json" for n in range(1,7)]:
    fd=os.open(src/name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        assert stat.S_ISREG(s.st_mode) and s.st_uid==uid and 0<s.st_size<=16*1024*1024,"INVALID_DISCOVERY_FILE"
        data=f.read(16*1024*1024+1)
    assert len(data)<=16*1024*1024
    fd=os.open(dst/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o644)
    with os.fdopen(fd,"wb") as f:
        os.fchmod(f.fileno(),0o644)
        f.write(data)
print("PUBLIC_DISCOVERY_INPUTS: PASS 7")
PY
for name in codal-discovery.json response-{01..06}.json; do
 runuser -u nobody -- test -r "$RUN/source/$name"
done
echo "PUBLIC_DISCOVERY_READ_AS_NOBODY: PASS 7"
echo "SOURCE_COMMIT: $(git -C "$ROOT" rev-parse HEAD)"
echo "STATEMENT_PILOT_DIR: $RUN"
echo "At most four reports and eight HTTPS requests including approved redirects; no existing services, database or routing changes"
rc=0
systemd-run --unit="capital-codal-statements-$$" --wait --collect --pipe \
 -p Type=oneshot -p User=nobody -p Group=nogroup -p NoNewPrivileges=yes \
 -p PrivateTmp=yes -p PrivateDevices=yes -p ProtectSystem=strict -p ProtectHome=yes \
 -p ProtectKernelTunables=yes -p ProtectKernelModules=yes -p ProtectControlGroups=yes \
 -p RestrictSUIDSGID=yes -p CapabilityBoundingSet= -p RestrictAddressFamilies="AF_INET AF_INET6 AF_UNIX" \
 -p "ReadWritePaths=$RUN/results" \
 -p "InaccessiblePaths=/var/lib/portfolio-capital-engine /var/lib/portfolio-control-center /etc/portfolio /opt/mofid-agent /run/mofid-browser" \
 -p CPUQuota=50% -p Nice=15 -p MemoryMax=512M -p LimitFSIZE=32M -p TimeoutStartSec=260s \
 /usr/bin/python3 -B "$RUN/statements.py" --source "$RUN/source" --output-dir "$RUN/results" || rc=$?
echo "STATEMENT_PILOT_EXIT: $rc"
echo "RESULT: $RUN/results/statement-pilot.json"
echo "Send terminal summary only. No accounting metric is verified."
exit "$rc"
)
