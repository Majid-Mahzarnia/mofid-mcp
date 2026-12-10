#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 && -t 0 ]]
ROOT=$(cd -- "$(dirname -- "$0")/../.." && pwd -P)
cd "$ROOT"
BASE=/var/lib/portfolio-capital-audit
STATE="$BASE/tsetmc-collector-v1/state"
SRC=production-src/portfolio-capital
HOLD="$STATE/bootstrap-hold.json"
TIMER=portfolio-tsetmc-bootstrap.timer
[[ -d "$BASE" && ! -L "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
[[ -d "$STATE" && ! -L "$STATE" && $(stat -c '%u:%a' "$STATE") == 0:700 ]]
[[ -f "$STATE/collector.lock" && ! -L "$STATE/collector.lock" && $(stat -c '%u:%a' "$STATE/collector.lock") == 0:600 ]]
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
git diff --exit-code 07e67bf35cc1503a7cd23d3aca8b5963b047769a HEAD -- production-src/mofid-agent production-src/portfolio-mcp production-src/portfolio-status production-src/portfolio-research database control-center "$SRC/tsetmc_collector.py" "$SRC/tsetmc_bootstrap.py"
for name in daily_pilot reconcile catalog_pilot catalog_replay collector bootstrap flow_pilot evidence_audit multi_flow_pilot; do
 python3 -B "tests/test_capital_tsetmc_$name.py" -v
done
read -rp 'Type YES for four serialized historical money-flow GETs: ' consent
[[ $consent == YES ]]
RUN=$(mktemp -d "$BASE/tsetmc-multi-flow-XXXXXX")
install -d -m 700 "$RUN/portfolio-capital" "$RUN/portfolio-research" "$RUN/results"
install -m 644 "$SRC"/{tsetmc_daily_pilot,tsetmc_catalog_pilot,tsetmc_catalog_replay,tsetmc_collector,tsetmc_evidence_audit,tsetmc_flow_pilot,tsetmc_multi_flow_pilot}.py "$RUN/portfolio-capital/"
install -m 644 production-src/portfolio-research/engine.py "$RUN/portfolio-research/"
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
echo "RUN_DIR: $RUN"
(
 flock -w 60 9
 [[ $(systemctl show "$TIMER" -p ActiveState --value) == active ]]
 [[ ! -e "$HOLD" && ! -L "$HOLD" ]] || { echo "EXISTING_HOLD: NO_REQUEST";exit 2; }
 # A crash leaves this durable marker, so the existing price service cannot
 # issue requests after the shell or transient flow unit is interrupted.
 python3 -B - "$STATE" "$RUN" <<'PY'
import os,sys,json,datetime
from pathlib import Path
p=Path(sys.argv[1])
fd=os.open(p/"bootstrap-hold.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
with os.fdopen(fd,"w") as f:
    json.dump({"schema_version":"capital.tsetmc-bootstrap-hold.1","reason":"SERIALIZED_FLOW_IN_PROGRESS_OR_INTERRUPTED","run_dir":sys.argv[2],"started_at":datetime.datetime.now(datetime.timezone.utc).isoformat(),"automatic_retry":False},f)
    f.flush();os.fsync(f.fileno())
fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
try:os.fsync(fd)
finally:os.close(fd)
PY
 sleep 5
 rc=0
 systemd-run --unit="capital-tsetmc-multi-flow-$$" --wait --collect --pipe \
 -p Type=oneshot -p User=root -p Group=root -p UMask=0077 \
 -p NoNewPrivileges=yes -p PrivateTmp=yes -p PrivateDevices=yes \
 -p ProtectSystem=strict -p ProtectHome=yes -p ProtectKernelTunables=yes \
 -p ProtectKernelModules=yes -p ProtectControlGroups=yes -p CapabilityBoundingSet= \
 -p RestrictAddressFamilies="AF_UNIX AF_INET AF_INET6" \
 -p "ReadWritePaths=$RUN/results" \
 -p "InaccessiblePaths=-/etc/portfolio -/var/lib/portfolio-control-center -/var/lib/portfolio-codal-collector -/var/lib/portfolio-capital-engine -/var/lib/portfolio-final-market -/var/lib/portfolio-final-publisher -/var/lib/portfolio-capital-public -/opt/mofid-agent -/run/mofid-browser" \
 -p MemoryMax=192M -p CPUQuota=50% -p LimitFSIZE=8M -p TimeoutStartSec=150s \
 /usr/bin/python3 -B "$RUN/portfolio-capital/tsetmc_multi_flow_pilot.py" --output "$RUN/results" || rc=$?
 if [[ $rc != 0 ]]; then
   echo "FLOW_REVIEW_REQUIRED: PRICE_HOLD_RETAINED"
   exit "$rc"
 fi
 sleep 5
 python3 -B - "$STATE" "$RUN" <<'PY'
import os,sys,json
from pathlib import Path
p=Path(sys.argv[1]);h=p/"bootstrap-hold.json"
assert not h.is_symlink()
m=json.loads(h.read_text())
assert m["reason"]=="SERIALIZED_FLOW_IN_PROGRESS_OR_INTERRUPTED" and m["run_dir"]==sys.argv[2] and m["automatic_retry"] is False
r=json.loads((Path(sys.argv[2])/"results/multi-flow-pilot.json").read_text())
assert r["status"]=="MULTI_SYMBOL_FLOW_CANDIDATES_ONLY" and len(r["requests"])==4 and all(x["status"]=="CAPTURED" and x["http"]==200 for x in r["requests"])
assert r["ranking_eligible"] is False and r["money_flow_imports"]==0
h.unlink()
fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
try:os.fsync(fd)
finally:os.close(fd)
PY
) 9<>"$STATE/collector.lock"
echo "RESULT: $RUN/results/multi-flow-pilot.json"
systemctl show "$TIMER" -p ActiveState -p UnitFileState
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
echo "PRODUCTION_DATABASE: NOT_MODIFIED"
echo "STATISTICAL_RANKING: UNCHANGED"
echo "TRADING_DECISION: NO_TRADE"
echo "SERIALIZED_MULTI_FLOW: PASS"
)
