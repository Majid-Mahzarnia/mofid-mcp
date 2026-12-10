#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 && $# -eq 3 ]]
ROOT=$(cd -- "$(dirname -- "$0")/../../.." && pwd -P)
cd "$ROOT"
CODE="$ROOT/production-src/portfolio-capital/codal"
CANDIDATE=$(realpath -e -- "$1")
OLD=$2
NEW=$3
[[ "$CANDIDATE" =~ ^/var/lib/portfolio-capital-audit/codal-identity-migration-[A-Za-z0-9]+/results/candidate/market-map.json$ ]]
[[ "$OLD" =~ ^[0-9a-f]{64}$ && "$NEW" =~ ^[0-9a-f]{64}$ && "$OLD" != "$NEW" ]]
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
for f in discovery statements multisheet normalization_preflight market_map incremental worker progress; do cmp "$CODE/$f.py" "/opt/portfolio-codal-collector/$f.py"; done
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
for TEST in tests/test_capital_codal_identity_refresh.py tests/test_capital_codal_identity_migration.py tests/test_capital_codal_identity_promote.py; do
    LOG=$(mktemp /root/atlas-promote-test-XXXXXX.log)
    if ! python3 -B "$TEST" -v >"$LOG" 2>&1; then tail -n 80 "$LOG"; exit 2; fi
    tail -n 5 "$LOG"
done
CT=portfolio-codal-collector.timer
PT=portfolio-codal-progress.timer
CS=portfolio-codal-collector.service
PS=portfolio-codal-progress.service
for u in "$CT" "$PT"; do systemctl is-active --quiet "$u"; systemctl is-enabled --quiet "$u"; done
APP=/opt/portfolio-codal-collector
STATE=/var/lib/portfolio-codal-collector
[[ $(sha256sum "$APP/market-map.json" | awk '{print $1}') == "$OLD" ]]
BACK=$(mktemp -d /var/lib/portfolio-capital-audit/codal-identity-promotion-XXXXXX)
echo "PROMOTION_BACKUP: $BACK"
SAFE=0
restore_timers(){
    rc=$?
    trap - EXIT
    if [[ $SAFE == 1 ]]; then
        systemctl start "$CT" "$PT" || { echo "TIMER_RESTART_FAILED"; exit 3; }
    else
        echo "REVIEW_REQUIRED: timers intentionally left stopped; backup=$BACK"
    fi
    exit "$rc"
}
trap restore_timers EXIT
systemctl stop "$CT" "$PT"
for ((i=0;i<230;i++)); do
    a=$(systemctl show "$CS" -p ActiveState --value)
    b=$(systemctl show "$PS" -p ActiveState --value)
    if [[ "$a" =~ ^(inactive|failed)$ && "$b" =~ ^(inactive|failed)$ ]]; then break; fi
    sleep 1
done
[[ "$a" == inactive && "$b" == inactive ]]
echo "SERVICES_QUIESCENT: PASS"
RC=0
# No network access for the promotion process.
unshare --net /usr/bin/python3 -B "$CODE/identity_promote.py" --candidate "$CANDIDATE" --backup "$BACK" --old-hash "$OLD" --new-hash "$NEW" || RC=$?
if [[ $RC != 0 ]]; then
    # Restart only if the original pair is intact, never on a partial transition.
    python3 -B - "$BACK" "$APP/market-map.json" "$STATE/persistent-collection.sqlite3" "$OLD" <<'PY'
import sys,json,hashlib,sqlite3
from pathlib import Path
back,mp,db=map(Path,sys.argv[1:4]);old=sys.argv[4]
assert hashlib.sha256(mp.read_bytes()).hexdigest()==old
with sqlite3.connect(db.as_uri()+"?mode=ro",uri=True) as c:
    assert dict(c.execute("SELECT key,value FROM meta"))["map_sha256"]==old
    assert c.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
audit=back/"promotion.json"
if audit.exists():assert json.loads(audit.read_text())["status"]=="ROLLED_BACK"
PY
    SAFE=1
    exit "$RC"
fi
systemctl start "$PS"
python3 -B - "$APP/market-map.json" "$STATE/persistent-collection.sqlite3" "$NEW" <<'PY'
import sys,json,hashlib,sqlite3
from pathlib import Path
mp,db=map(Path,sys.argv[1:3]);new=sys.argv[3]
assert hashlib.sha256(mp.read_bytes()).hexdigest()==new
with sqlite3.connect(db.as_uri()+"?mode=ro",uri=True) as c:
    assert dict(c.execute("SELECT key,value FROM meta"))["map_sha256"]==new
    assert c.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
mapping=json.loads(mp.read_text())
p=json.loads(Path("/var/lib/portfolio-codal-public/latest.json").read_text())
assert p["decision"]=="NO_TRADE" and p["status"] not in ("UNAVAILABLE","MAP_STALE","BLOCKED_REVIEW")
assert p["identity_map_status"]=="FRESH"
for k in ("market_export_at","catalog_discovery_at"):assert p[k]==mapping[k]
print(json.dumps(p,ensure_ascii=False,indent=2))
PY
SAFE=1
systemctl start "$CT" "$PT"
systemctl is-active "$CT" "$PT"
echo "IDENTITY_PROMOTION: PASS"
echo "PROMOTION_BACKUP: $BACK"
echo "TRADING_DECISION: NO_TRADE"
)
