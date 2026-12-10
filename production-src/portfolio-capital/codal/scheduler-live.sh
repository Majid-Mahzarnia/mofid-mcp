#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 && $# -eq 2 ]] || { echo "Run as root with market map and successful worker pilot directories"; exit 1; }
ROOT=$(cd -- "$(dirname -- "$0")/../../.." && pwd -P)
BASE=/var/lib/portfolio-capital-audit
[[ ! -L "$BASE" && -d "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
[[ -z $(git -C "$ROOT" status --porcelain --untracked-files=no) ]]
[[ $(git -C "$ROOT" hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
MAP=$(realpath -e -- "$1")
PREV=$(realpath -e -- "$2")
[[ "$MAP" =~ ^/var/lib/portfolio-capital-audit/codal-market-map-[A-Za-z0-9]+$ && ! -L "$1" && ! -L "$MAP/results" && $(stat -c '%u:%a' "$MAP") == 0:755 ]]
[[ "$PREV" =~ ^/var/lib/portfolio-capital-audit/codal-worker-[A-Za-z0-9]+$ && ! -L "$2" && ! -L "$PREV/state" && $(stat -c '%u:%a' "$PREV") == 0:755 ]]
RUN=$(mktemp -d "$BASE/codal-scheduler-XXXXXX")
chmod 755 "$RUN"
install -m 644 "$ROOT/production-src/portfolio-capital/codal/"{discovery,statements,multisheet,normalization_preflight,market_map,incremental,worker}.py "$RUN/"
install -d -m 755 "$RUN/units"
install -m 644 "$ROOT/production-src/portfolio-capital/codal/scheduler/"*.service "$ROOT/production-src/portfolio-capital/codal/scheduler/"*.timer "$RUN/units/"
install -d -m 700 -o nobody -g nogroup "$RUN/state"
systemd-analyze verify "$RUN/units/portfolio-codal-collector.service" "$RUN/units/portfolio-codal-collector.timer"
echo "SYSTEMD_UNIT_SYNTAX: PASS; NOT INSTALLED"
echo "SOURCE_COMMIT: $(git -C "$ROOT" rev-parse HEAD)"
echo "SCHEDULER_PILOT_DIR: $RUN"
echo "Copy validated pilot state offline as nobody; original preserved"
systemd-run --unit="capital-codal-scheduler-seed-$$" --wait --collect --pipe \
 -p Type=oneshot -p User=nobody -p Group=nogroup -p UMask=0077 -p NoNewPrivileges=yes \
 -p ProtectSystem=strict -p ProtectHome=yes -p PrivateNetwork=yes -p RestrictAddressFamilies=AF_UNIX \
 -p PrivateTmp=yes -p PrivateDevices=yes -p CapabilityBoundingSet= \
 -p "ReadWritePaths=$RUN/state" -p MemoryMax=128M -p TimeoutStartSec=30s \
 /usr/bin/python3 -B - "$PREV/state/persistent-collection.sqlite3" "$RUN/state/persistent-collection.sqlite3" "$MAP/results/market-map.json" <<'PY'
import os,sqlite3,sys,stat,hashlib
from pathlib import Path
src,dst,mp=map(Path,sys.argv[1:])
st=src.lstat()
assert stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o077 and st.st_size<=32*1024*1024
a=sqlite3.connect(src.resolve().as_uri()+"?mode=ro",uri=True)
a.execute("PRAGMA query_only=ON")
assert a.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
meta=dict(a.execute("SELECT key,value FROM meta"))
assert meta["map_sha256"]==hashlib.sha256(mp.read_bytes()).hexdigest()
assert a.execute("SELECT status FROM queue WHERE isin='IRO1FOLD0001'").fetchone()==("BOUNDARY_RECHECK_PASS",)
assert a.execute("SELECT COUNT(*) FROM queue").fetchone()==(464,)
assert a.execute("SELECT COUNT(*) FROM versions").fetchone()==(45,)
assert a.execute("SELECT COUNT(*) FROM runs WHERE status='RUNNING'").fetchone()==(0,)
fd=os.open(dst,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600);os.close(fd)
b=sqlite3.connect(dst)
a.backup(b)
assert b.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
assert not b.execute("PRAGMA foreign_key_check").fetchall()
b.close();a.close()
print("PILOT_STATE_SEED: PASS 464 QUEUE 45 VERSIONS")
PY
echo "Two controlled scheduled-mode invocations; max 12 public requests; no permanent timer"
run_worker() {
 local seq="$1"
 systemd-run --unit="capital-codal-scheduler-$seq-$$" --wait --collect --pipe \
 -p Type=oneshot -p User=nobody -p Group=nogroup -p UMask=0077 -p NoNewPrivileges=yes \
 -p PrivateTmp=yes -p PrivateDevices=yes -p ProtectSystem=strict -p ProtectHome=yes \
 -p ProtectKernelTunables=yes -p ProtectKernelModules=yes -p ProtectControlGroups=yes \
 -p RestrictSUIDSGID=yes -p CapabilityBoundingSet= -p RestrictAddressFamilies="AF_INET AF_INET6 AF_UNIX" \
 -p "ReadWritePaths=$RUN/state" \
 -p "InaccessiblePaths=/var/lib/portfolio-capital-engine /var/lib/portfolio-control-center /etc/portfolio /opt/mofid-agent /run/mofid-browser" \
 -p CPUQuota=50% -p Nice=15 -p MemoryMax=384M -p LimitFSIZE=128M -p TimeoutStartSec=210s \
 /usr/bin/python3 -B "$RUN/worker.py" --map "$MAP/results/market-map.json" --state-dir "$RUN/state" --scheduled --budget 6
}
rc=0
run_worker 1 || rc=$?
echo "SCHEDULER_FIRST_EXIT: $rc"
if [[ $rc -eq 0 ]]; then
 sleep 5
 run_worker 2 || rc=$?
 echo "SCHEDULER_SECOND_EXIT: $rc"
fi
echo "SCHEDULER_STATE: $RUN/state/persistent-collection.sqlite3"
echo "SCHEDULER_PILOT_EXIT: $rc"
echo "Permanent service and timer not installed or enabled."
exit "$rc"
)
