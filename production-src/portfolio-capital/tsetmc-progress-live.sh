#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 && -t 0 ]]
ROOT=$(cd -- "$(dirname -- "$0")/../.." && pwd -P)
cd "$ROOT"
RUN=/var/lib/portfolio-capital-audit/tsetmc-collector-v1
SRC=production-src/portfolio-capital
PUBLIC=/var/lib/portfolio-tsetmc-public
SERVICE=portfolio-tsetmc-progress.service
TIMER=portfolio-tsetmc-progress.timer
OLD=37b8bc618676257f161081d9cbd6e43b472502e6
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
for d in "$RUN" "$RUN/state" "$RUN/code"; do
 [[ -d "$d" && ! -L "$d" && $(stat -c '%u:%a' "$d") == 0:700 ]]
done
git diff --exit-code "$OLD" HEAD -- production-src/mofid-agent production-src/portfolio-mcp production-src/portfolio-status production-src/portfolio-research database control-center "$SRC/portfolio-tsetmc-bootstrap.service" "$SRC/portfolio-tsetmc-bootstrap.timer"
for f in tsetmc_collector tsetmc_bootstrap tsetmc_flow_queue tsetmc_combined_bootstrap tsetmc_catalog_refresh tsetmc_daily_pilot tsetmc_catalog_pilot tsetmc_catalog_replay tsetmc_evidence_audit tsetmc_flow_pilot tsetmc_multi_flow_pilot; do
 cmp "$SRC/$f.py" "$RUN/code/$f.py"
done
for f in "$RUN/code/tsetmc_progress.py" "$PUBLIC" "/etc/systemd/system/$SERVICE" "/etc/systemd/system/$TIMER"; do
 [[ ! -e "$f" && ! -L "$f" ]]
done
for u in "$SERVICE" "$TIMER"; do [[ $(systemctl show "$u" -p LoadState --value) == not-found ]];done
for name in daily_pilot reconcile catalog_pilot catalog_replay collector bootstrap flow_pilot evidence_audit multi_flow_pilot flow_queue catalog_refresh progress; do
 python3 -B "tests/test_capital_tsetmc_$name.py" -v
done
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
read -rp 'Type YES to install aggregate-only progress publisher (no network): ' consent
[[ $consent == YES ]]
install -d -m 755 "$PUBLIC"
install -m 644 "$SRC/tsetmc_progress.py" "$RUN/code/tsetmc_progress.py"
install -m 644 "$SRC/$SERVICE" "/etc/systemd/system/$SERVICE"
install -m 644 "$SRC/$TIMER" "/etc/systemd/system/$TIMER"
systemd-analyze verify "/etc/systemd/system/$SERVICE" "/etc/systemd/system/$TIMER"
systemctl daemon-reload
systemctl start "$SERVICE"
python3 -B - "$PUBLIC/latest.json" <<'PY'
import json,sys,stat
from pathlib import Path
p=Path(sys.argv[1]);s=p.lstat()
assert stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_mode&0o777==0o644 and 0<s.st_size<=16384
d=json.loads(p.read_bytes())
assert d["schema_version"]=="capital.tsetmc.progress.1" and d["decision"]=="NO_TRADE" and d["ranking_eligible"] is False
assert d["trade_actions_available"] is False and d["status"]!="UNAVAILABLE"
assert set(d)<=set("schema_version generated_at expires_at status decision ranking_eligible raw_basis_verified flow_finality_verified trade_actions_available universe mapped missing_mapping price flow catalog hold".split())
print("PUBLIC_SNAPSHOT:",json.dumps(d,ensure_ascii=False,indent=2))
PY
systemctl enable --now "$TIMER"
systemctl is-active "$TIMER"
systemctl is-enabled "$TIMER"
echo "COLLECTOR_TIMER:"
systemctl show portfolio-tsetmc-bootstrap.timer -p ActiveState -p UnitFileState
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
echo "PROGRESS_PUBLISHER: ENABLED"
echo "PRODUCTION_DATABASE: NOT_MODIFIED"
echo "STATISTICAL_RANKING: UNCHANGED"
echo "PUBLIC_REQUESTS: 0"
echo "TRADING_DECISION: NO_TRADE"
)
