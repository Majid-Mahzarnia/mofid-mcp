#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 ]]
ROOT=$(cd -- "$(dirname -- "$0")/../../.." && pwd -P)
cd "$ROOT"
BASE=/var/lib/portfolio-capital-audit
APP=/opt/portfolio-codal-collector
STATE=/var/lib/portfolio-codal-collector
CODE="$ROOT/production-src/portfolio-capital/codal"
[[ -d "$BASE" && ! -L "$BASE" && $(stat -c "%u:%a" "$BASE") == 0:755 ]]
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
git diff --exit-code 2e59faf69146c9b52a1f2465ef2f48119b2522e1 HEAD -- production-src/portfolio-mcp production-src/portfolio-status production-src/mofid-agent production-src/portfolio-research production-src/portfolio-capital/engine.py production-src/portfolio-capital/dashboard production-src/portfolio-capital/mcp production-src/portfolio-capital/codal/worker.py production-src/portfolio-capital/codal/progress.py production-src/portfolio-capital/codal/scheduler control-center database
echo "OPERATIONAL_REGRESSION: PASS"
for f in discovery statements multisheet normalization_preflight market_map incremental worker progress; do cmp "$CODE/$f.py" "$APP/$f.py"; done
for UNIT in portfolio-codal-collector.timer portfolio-codal-progress.timer; do systemctl is-active --quiet "$UNIT"; done
LOG=$(mktemp /root/atlas-identity-tests-XXXXXX.log)
for TEST in tests/test_capital_codal_identity_refresh.py tests/test_capital_codal_identity_migration.py; do
  if ! python3 -B "$TEST" -v >"$LOG" 2>&1; then tail -n 80 "$LOG"; exit 2; fi
  tail -n 5 "$LOG"; echo "PASS: $TEST"
done
echo "IDENTITY_TESTS: PASS"
MAP_HASH=$(sha256sum "$APP/market-map.json" | awk '{print $1}')
RUN=$(mktemp -d "$BASE/codal-identity-migration-XXXXXX")
chmod 755 "$RUN"
echo "RUN_DIR: $RUN"
install -o root -g root -m 644 "$CODE/"{discovery,statements,multisheet,normalization_preflight,market_map,incremental,worker,identity_refresh,identity_migration}.py "$RUN/"
install -d -o mofid-agent -g mofid-agent -m 700 "$RUN/export"
install -d -o portfolio-codal -g portfolio-codal -m 700 "$RUN/results" "$RUN/migration"
COMMON=(--wait --collect --pipe -p Type=oneshot -p UMask=0077 -p NoNewPrivileges=yes -p ProtectSystem=strict -p PrivateTmp=yes -p PrivateDevices=yes -p ProtectKernelTunables=yes -p ProtectKernelModules=yes -p ProtectControlGroups=yes -p RestrictSUIDSGID=yes -p CapabilityBoundingSet= -p CPUQuota=50% -p Nice=15 -p MemoryMax=384M -p LimitFSIZE=32M -p TimeoutStartSec=120s)
systemd-run --unit="capital-identity-export-$$" "${COMMON[@]}" -p User=mofid-agent -p Group=mofid-agent -p ProtectHome=read-only -p PrivateNetwork=yes -p RestrictAddressFamilies=AF_UNIX -p "ReadWritePaths=$RUN/export" /usr/bin/python3 -B "$RUN/market_map.py" --export-universe "$RUN/export/universe.json"
python3 -B - "$RUN" <<'PY'
import os,sys,stat,pwd
from pathlib import Path
root=Path(sys.argv[1])
fd=os.open(root/"export/universe.json",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
with os.fdopen(fd,"rb") as f:
    st=os.fstat(f.fileno())
    assert stat.S_ISREG(st.st_mode) and st.st_uid==pwd.getpwnam("mofid-agent").pw_uid and 0<st.st_size<=4*1024*1024
    raw=f.read(4*1024*1024+1)
assert len(raw)<=4*1024*1024
fd=os.open(root/"universe.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644)
with os.fdopen(fd,"wb") as f:
    os.fchmod(f.fileno(),0o644);f.write(raw)
print("MARKET_EXPORT: PASS")
PY
RC=0
systemd-run --unit="capital-identity-refresh-$$" "${COMMON[@]}" -p User=portfolio-codal -p Group=portfolio-codal -p ProtectHome=yes -p "RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX" -p "ReadOnlyPaths=$STATE" -p "ReadWritePaths=$RUN/results" -p "InaccessiblePaths=/var/lib/portfolio-capital-engine /var/lib/portfolio-control-center /etc/portfolio /opt/mofid-agent /run/mofid-browser" /usr/bin/python3 -B "$RUN/identity_refresh.py" --old-map "$APP/market-map.json" --universe "$RUN/universe.json" --output-dir "$RUN/results" --collector-lock "$STATE/worker.lock" >"$RUN/refresh.log" 2>&1 || RC=$?
tail -n 8 "$RUN/refresh.log"
echo "IDENTITY_REFRESH_EXIT: $RC"
[[ "$MAP_HASH" == "$(sha256sum "$APP/market-map.json" | awk '{print $1}')" ]]
if [[ $RC != 0 ]]; then echo "IDENTITY_REFRESH: REVIEW_REQUIRED; NO AUTOMATIC RETRY"; exit "$RC"; fi
python3 -m json.tool "$RUN/results/refresh-report.json"
STATUS=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["status"])' "$RUN/results/refresh-report.json")
if [[ "$STATUS" == UNCHANGED_QUEUE_CANDIDATE ]]; then
  systemd-run --unit="capital-identity-migration-$$" "${COMMON[@]}" -p User=portfolio-codal -p Group=portfolio-codal -p ProtectHome=yes -p PrivateNetwork=yes -p RestrictAddressFamilies=AF_UNIX -p "ReadOnlyPaths=$STATE" -p "ReadWritePaths=$RUN/migration" /usr/bin/python3 -B "$RUN/identity_migration.py" --old-map "$APP/market-map.json" --candidate-map "$RUN/results/candidate/market-map.json" --source-db "$STATE/persistent-collection.sqlite3" --output-dir "$RUN/migration"
  python3 -m json.tool "$RUN/migration/migration-report.json"
  echo "MIGRATION_REHEARSAL: PASS"
else
  echo "MIGRATION_REHEARSAL: SKIPPED_IDENTITY_DIFF"
fi
[[ "$MAP_HASH" == "$(sha256sum "$APP/market-map.json" | awk '{print $1}')" ]]
echo "ACTIVE_MAP: PRESERVED"
for UNIT in portfolio-codal-collector.timer portfolio-codal-progress.timer portfolio-control-center.service; do systemctl is-active "$UNIT"; done
python3 -m json.tool /var/lib/portfolio-codal-public/latest.json
echo "FINAL: $STATUS; NO AUTOMATIC PROMOTION; NO_TRADE"
)
