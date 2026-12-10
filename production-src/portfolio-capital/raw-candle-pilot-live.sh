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
python3 -B tests/test_capital_raw_candle_pilot.py -v
read -rp 'Type YES to temporarily toggle the chart adjustment and restore it: ' consent
[[ $consent == YES ]]
echo "========== WAIT FOR SAFE WINDOW =========="
DEADLINE=$((SECONDS+600))
ready=0
while (( SECONDS<DEADLINE )); do
 market=$(systemctl show -p ActiveState --value mofid-market.service)
 refresh=$(systemctl show -p ActiveState --value mofid-refresh.service)
 auth=$(systemctl show -p ActiveState --value mofid-auth-web.service)
 printf '\rMARKET=%s REFRESH=%s AUTH=%s LEFT=%ss   ' "$market" "$refresh" "$auth" "$((DEADLINE-SECONDS))"
 if [[ $market == inactive && $refresh == inactive && $auth == inactive ]] &&
    flock -n /home/mofid-agent/refresh/worker.lock true; then ready=1;break;fi
 sleep 1
done
echo
[[ $ready == 1 ]] || { echo "SAFE_WINDOW_TIMEOUT";exit 2; }
echo "SAFE_WINDOW: FOUND"
PY=/opt/mofid-agent/venv/bin/python
[[ -x "$PY" && -x /snap/bin/chromium ]]
UID_AGENT=$(id -u mofid-agent)
RUNTIME=/run/user/$UID_AGENT
[[ -d "$RUNTIME" && $(stat -c %u "$RUNTIME") == "$UID_AGENT" ]]
RUN=$(mktemp -d "$BASE/raw-candle-pilot-XXXXXX")
chmod 755 "$RUN"
install -m 644 production-src/portfolio-capital/{raw_chart_discovery,raw_candle_pilot}.py "$RUN/"
install -d -o mofid-agent -g mofid-agent -m 700 "$RUN/results"
echo "RUN_DIR: $RUN"
echo "PILOT: up to 16 UI chart requests and 2 daily GETs only after observed adjustment=false; restore initial label"
runuser -u mofid-agent -- env HOME=/home/mofid-agent XDG_RUNTIME_DIR="$RUNTIME" DBUS_SESSION_BUS_ADDRESS="unix:path=$RUNTIME/bus" timeout --signal=TERM --kill-after=15s 240s "$PY" -B "$RUN/raw_candle_pilot.py" --output "$RUN/results"
echo "PAIRED_DAILY_CANDIDATE_CAPTURE: PASS"
echo "RESULT: $RUN/results/raw-candle-pilot.json"
echo "PRODUCTION_DATABASE: NOT_MODIFIED"
echo "TRADING_DECISION: NO_TRADE"
)
