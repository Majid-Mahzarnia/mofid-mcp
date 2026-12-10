#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 ]]
ROOT=$(cd -- "$(dirname -- "$0")/../../.." && pwd -P)
cd "$ROOT"
CODE="$ROOT/production-src/portfolio-capital/codal"
APP=/opt/portfolio-codal-collector
STATE=/var/lib/portfolio-codal-identity-refresh
SERVICE=portfolio-codal-identity-refresh.service
TIMER=portfolio-codal-identity-refresh.timer
[[ -z $(git status --porcelain --untracked-files=no) ]]
[[ $(git hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]]
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
git diff --exit-code 6435189578841d78de24571ff57e341adb0ab5cf HEAD -- production-src/portfolio-capital/codal/worker.py production-src/portfolio-capital/codal/progress.py production-src/portfolio-capital/dashboard production-src/portfolio-capital/engine.py production-src/portfolio-status production-src/portfolio-mcp control-center
for f in discovery statements multisheet normalization_preflight market_map incremental worker progress; do cmp "$CODE/$f.py" "$APP/$f.py"; done
for u in portfolio-codal-collector.timer portfolio-codal-progress.timer; do systemctl is-active --quiet "$u"; done
for test in identity_refresh identity_migration identity_promote identity_auto; do
    LOG=$(mktemp /root/atlas-auto-test-XXXXXX.log)
    if ! python3 -B "tests/test_capital_codal_${test}.py" -v >"$LOG" 2>&1; then tail -n 80 "$LOG"; exit 2; fi
    tail -n 5 "$LOG"
done
for f in identity_refresh.py identity_migration.py identity_promote.py identity_auto.py; do [[ ! -e "$APP/$f" && ! -L "$APP/$f" ]]; done
for path in "$STATE" "/etc/systemd/system/$SERVICE" "/etc/systemd/system/$TIMER"; do [[ ! -e "$path" && ! -L "$path" ]]; done
for u in "$SERVICE" "$TIMER"; do [[ $(systemctl show "$u" -p LoadState --value) == not-found ]]; done
BEFORE=$(sha256sum "$APP/market-map.json" "$APP/worker.py" "$APP/progress.py" /opt/portfolio-status/statistical_ranking.py)
install -d -o root -g root -m 700 "$STATE"
install -o root -g root -m 644 "$CODE/"{identity_refresh,identity_migration,identity_promote,identity_auto}.py "$APP/"
install -o root -g root -m 644 "$CODE/scheduler/$SERVICE" "/etc/systemd/system/$SERVICE"
install -o root -g root -m 644 "$CODE/scheduler/$TIMER" "/etc/systemd/system/$TIMER"
systemd-analyze verify "/etc/systemd/system/$SERVICE" "/etc/systemd/system/$TIMER"
systemctl daemon-reload
# Refuse to enable a timer against an already due map during this zero-request installation.
CHECK=$(/usr/bin/python3 -B "$APP/identity_auto.py" --check-only)
echo "$CHECK"
grep -q 'IDENTITY_AUTO: NOT_DUE' <<< "$CHECK"
systemctl start "$SERVICE"
journalctl -u "$SERVICE" -n 8 --no-pager -o cat
[[ "$BEFORE" == "$(sha256sum "$APP/market-map.json" "$APP/worker.py" "$APP/progress.py" /opt/portfolio-status/statistical_ranking.py)" ]]
systemctl enable --now "$TIMER"
systemctl is-active "$TIMER" portfolio-codal-collector.timer portfolio-codal-progress.timer
systemctl list-timers "$TIMER" portfolio-codal-collector.timer portfolio-codal-progress.timer --all --no-pager --full
echo "AUTOMATIC_IDENTITY_REFRESH: INSTALLED"
echo "ACTIVE_MAP: PRESERVED"
echo "TRADING_DECISION: NO_TRADE"
)
