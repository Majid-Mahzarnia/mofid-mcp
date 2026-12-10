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
echo "SOURCE_COMMIT: $(git rev-parse HEAD)"
git diff --exit-code edb893ff2a79498bd8f114c69dbe715b1b8b4434 HEAD -- production-src/portfolio-status production-src/portfolio-mcp production-src/portfolio-research production-src/portfolio-capital/engine.py production-src/portfolio-capital/validation.py production-src/portfolio-capital/policy.py production-src/portfolio-capital/cross_sectional.py production-src/portfolio-capital/codal control-center database
python3 -B tests/test_capital_downside_research.py -v
python3 -B tests/test_capital_market_context.py -v
python3 -B tests/test_capital_source_readiness.py -v
python3 -B tests/test_capital_entry_geometry.py -v
python3 -B tests/test_capital_profit_protection.py -v
RUN=$(mktemp -d "$BASE/profit-protection-XXXXXX")
chmod 755 "$RUN"
SRC="$RUN/source/production-src"
OUT="$RUN/results"
install -d -m 755 "$RUN/source" "$SRC" "$SRC/portfolio-capital" "$SRC/portfolio-research"
install -d -m 700 -o mofid-agent -g mofid-agent "$OUT"
install -m 644 "$ROOT/production-src/portfolio-capital/"{engine,validation,policy,cross_sectional,opportunities,market_context,profit_protection}.py "$SRC/portfolio-capital/"
install -m 644 "$ROOT/production-src/portfolio-research/engine.py" "$SRC/portfolio-research/"
echo "RUN_DIR: $RUN"
systemd-run --unit="capital-profit-protection-$$" --wait --collect --pipe -p Type=oneshot -p User=mofid-agent -p Group=mofid-agent -p UMask=0077 -p NoNewPrivileges=yes -p PrivateNetwork=yes -p RestrictAddressFamilies=AF_UNIX -p ProtectSystem=strict -p ProtectHome=read-only -p PrivateTmp=yes -p PrivateDevices=yes -p ProtectKernelTunables=yes -p ProtectKernelModules=yes -p ProtectControlGroups=yes -p CapabilityBoundingSet= -p RestrictSUIDSGID=yes -p "ReadWritePaths=$OUT" -p "InaccessiblePaths=/var/lib/portfolio-codal-collector /var/lib/portfolio-control-center /etc/portfolio /run/mofid-browser" -p MemoryMax=1024M -p CPUQuota=50% -p Nice=15 -p IOSchedulingClass=idle -p LimitFSIZE=96M -p TimeoutStartSec=10min /usr/bin/python3 -B "$SRC/portfolio-capital/profit_protection.py" --downside "$BASE/downside-research-v1BHG2/results/downside-research.json" --context "$BASE/market-context-8mEJk2/results/market-context.json" --entry "$BASE/entry-geometry-ioaxCx/results/entry-geometry.json" --output "$OUT/profit-protection.json"
for u in portfolio-codal-collector.timer portfolio-codal-progress.timer portfolio-codal-identity-refresh.timer; do systemctl is-active "$u"; done
echo "PRODUCTION_FILES: NOT_MODIFIED"
echo "PUBLIC_REQUESTS_BY_TEST: 0"
echo "RESULT: $OUT/profit-protection.json"
echo "TRADING_DECISION: NO_TRADE"
)
