#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 ]]
ROOT=$(cd -- "$(dirname -- "$0")/../.." && pwd -P)
cd "$ROOT"
CAP="$ROOT/production-src/portfolio-capital"
APP=/opt/portfolio-mcp
OLD=e9890c3e99493c2c08eabd05387f9b99af86ec1b
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
git diff --exit-code "$OLD" HEAD -- production-src/mofid-agent production-src/portfolio-mcp production-src/portfolio-status production-src/portfolio-research database control-center "$CAP/tsetmc_collector.py" "$CAP/tsetmc_combined_bootstrap.py"
git show "$OLD:production-src/portfolio-capital/mcp/capital_tools.py" | cmp - "$APP/capital_tools.py"
python3 -B tests/test_capital_tsetmc_progress_integration.py -v
python3 -B tests/test_capital_final_snapshot.py -v
python3 -B tests/test_capital_codal_dashboard.py -v
"$APP/venv/bin/python" -B tests/test_capital_mcp.py -v
STAGE=$(mktemp -d /var/lib/portfolio-capital-audit/tsetmc-ui-stage-XXXXXX)
python3 -B "$CAP/codal/dashboard/build.py" --base control-center/one-click-install.sh --output "$STAGE/candidate-install.sh"
bash -n "$STAGE/candidate-install.sh"
bash "$STAGE/candidate-install.sh" --extract "$STAGE/candidate"
python3 -B - "$STAGE/candidate/server.py" "$CAP/mcp/capital_tools.py" <<'PY'
import sys
from pathlib import Path
for s in sys.argv[1:]:
 p=Path(s);compile(p.read_bytes(),str(p),"exec")
print("PYTHON_SYNTAX: PASS")
PY
if command -v node >/dev/null 2>&1; then
 node --check "$STAGE/candidate/app.js"
 echo "JS_SYNTAX: PASS"
else
 echo "JS_SYNTAX: NOT_TESTED_NODE_UNAVAILABLE"
fi
for f in broker.py bridge.py admin.py index.html style.css test.py; do
 cmp "$STAGE/candidate/$f" "/opt/portfolio-control-center/$f"
done
PYTHONPATH="$CAP/mcp" python3 -B - <<'PY'
import capital_tools as c,json
d=c.read_tsetmc_progress()
assert d["status"] not in ("UNAVAILABLE","STALE")
assert d["ranking_eligible"] is False
print("LIVE_PUBLIC_SNAPSHOT_READ:",json.dumps(d,ensure_ascii=False))
PY
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
echo "STAGING_DIR: $STAGE"
echo "TSETMC_PROGRESS_INTEGRATION_STAGE: PASS"
echo "LIVE_SERVICES: NOT_MODIFIED"
echo "STATISTICAL_RANKING: UNCHANGED"
echo "TRADING_DECISION: NO_TRADE"
)
