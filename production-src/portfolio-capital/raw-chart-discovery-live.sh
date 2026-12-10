#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 ]]
ROOT=$(cd -- "$(dirname -- "$0")/../.." && pwd -P)
cd "$ROOT"
BASE=/var/lib/portfolio-capital-audit
[[ -d "$BASE" && ! -L "$BASE" && $(stat -c '%u:%a' "$BASE") == 0:755 ]]
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
git diff --exit-code 888d060b7de8a0028d949fb990238566c930dd0e HEAD -- production-src/mofid-agent production-src/portfolio-mcp production-src/portfolio-status database control-center
python3 -B tests/test_capital_raw_chart_discovery.py -v
for unit in mofid-auth-web.service mofid-market.service mofid-refresh.service; do
 state=$(systemctl show -p ActiveState --value "$unit")
 [[ "$state" == inactive ]] || { echo "BUSY: $unit $state; no service changed"; exit 2; }
done
PY=/opt/mofid-agent/venv/bin/python
[[ -x "$PY" && -x /snap/bin/chromium ]]
UID_AGENT=$(id -u mofid-agent)
RUNTIME=/run/user/$UID_AGENT
[[ -d "$RUNTIME" && $(stat -c %u "$RUNTIME") == "$UID_AGENT" ]]
RUN=$(mktemp -d "$BASE/raw-chart-discovery-XXXXXX")
chmod 755 "$RUN"
install -m 644 production-src/portfolio-capital/raw_chart_discovery.py "$RUN/"
install -d -o mofid-agent -g mofid-agent -m 700 "$RUN/results"
echo "RUN_DIR: $RUN"
echo "OBSERVATION_ONLY: scanner-equivalent navigation and bounded first-party frame origin inventory; up to 4 chart-history requests; no API replay"
runuser -u mofid-agent -- env HOME=/home/mofid-agent XDG_RUNTIME_DIR="$RUNTIME" DBUS_SESSION_BUS_ADDRESS="unix:path=$RUNTIME/bus" timeout --signal=TERM --kill-after=15s 180s "$PY" -B "$RUN/raw_chart_discovery.py" --output "$RUN/results/raw-chart-discovery.json"
echo "RAW_CHART_UI_DISCOVERY: PASS"
echo "RESULT: $RUN/results/raw-chart-discovery.json"
echo "PRODUCTION_DATABASE: NOT_MODIFIED"
echo "TRADING_DECISION: NO_TRADE"
)
