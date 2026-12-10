#!/usr/bin/env bash
clear || true
(
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 ]] || { echo "Run using sudo bash"; exit 1; }
ROOT=$(cd -- "$(dirname -- "$0")/../.." && pwd -P)
BASE=/var/lib/portfolio-capital-audit
[[ ! -L "$BASE" ]] || { echo "Unexpected symlink"; exit 1; }
[[ -d "$BASE" ]] || install -d -m 755 -o root -g root "$BASE"
[[ $(stat -c '%u' "$BASE") == 0 ]] || exit 1
[[ $(stat -c '%a' "$BASE") == 755 ]] || { echo "Unexpected audit directory mode"; exit 1; }
[[ $(ps -p 1 -o comm=) == systemd ]] || { echo "systemd required"; exit 1; }
getent passwd mofid-agent >/dev/null
getent group portfolio-mcp >/dev/null
for unit in mofid-browser portfolio-mcp; do systemctl is-active --quiet "$unit.service"; done
[[ $(git -C "$ROOT" hash-object /opt/portfolio-status/statistical_ranking.py) == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]] || {
 echo "LEGACY_BASELINE_MISMATCH: installed ranking differs; do not modify it"; exit 1;
}
[[ $(git -C "$ROOT" hash-object "$ROOT/production-src/portfolio-status/statistical_ranking.py") == 11960a17c7e84fa82a877a9ec67c9e8227d5c31c ]] || exit 1
[[ -z $(git -C "$ROOT" status --porcelain --untracked-files=no) ]] || { echo "Tracked source has changes"; exit 1; }
RUN=$(mktemp -d "$BASE/run-XXXXXX")
chmod 755 "$RUN"
SRC="$RUN/source/production-src"
OUT="$RUN/results"
install -d -m 755 "$RUN/source" "$SRC" "$SRC/portfolio-capital" "$SRC/portfolio-research" "$SRC/portfolio-mcp" "$SRC/portfolio-status"
install -d -m 700 -o mofid-agent -g mofid-agent "$OUT"
install -m 644 "$ROOT"/production-src/portfolio-capital/*.py "$SRC/portfolio-capital/"
install -m 644 "$ROOT/production-src/portfolio-research/engine.py" "$SRC/portfolio-research/engine.py"
install -m 644 "$ROOT/production-src/portfolio-mcp/operational.py" "$SRC/portfolio-mcp/operational.py"
install -m 644 "$ROOT/production-src/portfolio-status/statistical_ranking.py" "$SRC/portfolio-status/statistical_ranking.py"
install -m 644 /opt/portfolio-status/statistical_ranking.py "$RUN/installed-ranking.py"
echo "RESEARCH_SOURCE_COMMIT: $(git -C "$ROOT" rev-parse HEAD)"
echo "AUDIT_DIR: $RUN"
echo "LEGACY_SOURCE_SHA: PASS"
echo "NO EXISTING SERVICE OR DATABASE MODIFICATION"
trap 'rm -f -- "$OUT/private-input.json"' EXIT
sandbox=(
 --wait --collect --pipe
 -p Type=oneshot -p User=mofid-agent -p Group=mofid-agent
 -p SupplementaryGroups=portfolio-mcp
 -p NoNewPrivileges=yes -p PrivateNetwork=yes -p PrivateTmp=yes
 -p PrivateDevices=yes -p ProtectSystem=strict -p ProtectHome=read-only
 -p ProtectKernelTunables=yes -p ProtectKernelModules=yes -p ProtectControlGroups=yes
 -p RestrictSUIDSGID=yes -p CapabilityBoundingSet=
 -p RestrictAddressFamilies=AF_UNIX
 -p "ReadWritePaths=$OUT"
 -p CPUQuota=100% -p Nice=15 -p IOWeight=20 -p IOSchedulingClass=idle
 -p MemoryMax=1536M -p TimeoutStartSec=30min -p LimitFSIZE=128M
)
echo "========== 01 - IDENTICAL INPUT LEGACY RANKING =========="
systemd-run --unit="capital-audit-baseline-$$" "${sandbox[@]}" /usr/bin/python3 -B "$SRC/portfolio-capital/baseline.py" --before "$RUN/installed-ranking.py" --after "$SRC/portfolio-status/statistical_ranking.py"
echo "========== 02 - READ-ONLY FULL MARKET RESEARCH =========="
extra=()
if [[ $# -gt 0 ]]; then
 [[ $# -eq 1 ]] || { echo "Optional argument: prior public capital-latest.json"; exit 1; }
 prior=$(realpath -e -- "$1")
 [[ "$prior" =~ ^/var/lib/portfolio-capital-audit/run-[A-Za-z0-9]+/results/capital-latest\.json$ && ! -L "$1" && -f "$prior" ]] || { echo "Invalid previous market report"; exit 1; }
 [[ $(stat -c '%s' "$prior") -le 100663296 ]] || { echo "Previous report too large"; exit 1; }
 extra=(--previous "$prior")
fi
systemd-run --unit="capital-audit-market-$" "${sandbox[@]}" /usr/bin/python3 -B "$SRC/portfolio-capital/engine.py" --output "$OUT/capital-latest.json" "${extra[@]}"
echo "========== 03 - PRIVATE CACHED MCP PORTFOLIO =========="
cd "$RUN"
if runuser -u mofid-agent -g mofid-agent -G portfolio-mcp -- timeout 120s /usr/local/bin/portfolio call get_portfolio --output "$OUT/private-input.json" >"$RUN/portfolio-cli-status.log" 2>&1; then
 if systemd-run --unit="capital-audit-portfolio-$$" "${sandbox[@]}" /usr/bin/python3 -B "$SRC/portfolio-capital/portfolio_review.py" --portfolio "$OUT/private-input.json" --capital "$OUT/capital-latest.json" --output "$OUT/capital-portfolio.json"; then
  echo "PRIVATE_PORTFOLIO_REVIEW: WRITTEN"
 else
  echo "PRIVATE_PORTFOLIO_REVIEW: UNAVAILABLE"
 fi
else
 echo "PRIVATE_PORTFOLIO_REVIEW: MCP_UNAVAILABLE"
fi
rm -f -- "$OUT/private-input.json" "$RUN/portfolio-cli-status.log"
echo "========== 04 - GHANIZAN RESEARCH ONLY =========="
/usr/bin/python3 -B - "$OUT/capital-latest.json" <<'PY'
import json,sys
d=json.load(open(sys.argv[1])); s=d.get("symbols",{}).get("IRO1MNZN0001",{})
p=s.get("historical_proxy",{}).get("22",{}).get("HIGH_COST",{})
c=s.get("historical_statistics",{}).get("calendar_3_months",{})
v=s.get("temporal_proxy_validation",{}).get("22",{}).get("frozen_final_segment",{})
print(json.dumps({"symbol":s.get("symbol"),"decision":s.get("decision","INSUFFICIENT_DATA"),"calendar_3m_positive_percent":c.get("positive_percent"),"calendar_3m_observations":c.get("observations"),"90_session_positive_percent":s.get("historical_statistics",{}).get("90",{}).get("positive_percent"),"22_bar_proxy_sample_size":p.get("sample_size"),"22_bar_proxy_unresolved":p.get("unresolved"),"22_bar_proxy_above_10_count":p.get("target10_exit_above_count"),"22_bar_proxy_touch_count":p.get("target10_intrabar_touch_count"),"temporal_final_status":v.get("status"),"forecast_status":s.get("forecast_status","UNKNOWN"),"reasons":s.get("reasons",[])},ensure_ascii=False))
PY
echo "========== 05 - SIX-MONTH COHORT AND EARLY OPPORTUNITIES =========="
/usr/bin/python3 -B - "$OUT/capital-latest.json" <<'PY'
import json,sys
d=json.load(open(sys.argv[1]))
print("HISTORY_SCOPE:",json.dumps(d["history_scope"],ensure_ascii=False))
for h,v in d["cross_sectional_research"]["horizons"].items():
    groups=v["groups"]
    print("HORIZON:",h,"TIME_BLOCKS:",v["market_time_blocks"],
          "COHORTS:",len(groups),"SCHEDULED_ROWS:",sum(g["scheduled_rows"] for g in groups),
          "RESOLVED_ROWS:",sum(g["resolved_rows"] for g in groups),
          "UNRESOLVED_ROWS:",sum(g["unresolved_rows"] for g in groups),
          "FORECAST:",v["forecast_status"])
watch=d["new_opportunity_watchlist"]
print("NEW_OPPORTUNITY_WATCHLIST_COUNT:",watch["count"])
print("WATCHLIST_PREVIEW (first 30 ISINs, not ranked):")
for row in watch["items"][:30]:
    print(json.dumps({"symbol":row["symbol"],"isin":row["isin"],"observed_span_calendar_days":row["observed_span_calendar_days"],
         "observed_returns":row["observed_returns"],"observed_positive_percent":row["observed_positive_percent"],
         "forecast_status":row["forecast_status"],"actionable":row["actionable"]},ensure_ascii=False))
print("FULL_WATCHLIST_IN_LOCAL_CAPITAL_REPORT")
PY
echo "========== 06 - OPPORTUNITY RESEARCH SUMMARY =========="
/usr/bin/python3 -B - "$OUT/capital-latest.json" <<'PY'
import json,sys
d=json.load(open(sys.argv[1])); o=d["opportunity_research"]
print("PATH_COUNTS:",json.dumps(o["path_counts"],ensure_ascii=False))
print("PATH_IDENTITY_COUNTS:",json.dumps(o["path_identity_counts"],ensure_ascii=False))
print("LIQUIDITY_COUNTS:",json.dumps(o["liquidity_counts"],ensure_ascii=False))
print("OBSERVED_BREADTH_PROXY:",json.dumps(o["observed_primary_equity_breadth_proxy"],ensure_ascii=False))
print("OFFICIAL_MARKET_REGIME:",o["official_market_regime"])
life=d["opportunity_lifecycle"]
print("LIFECYCLE:",life["status"],"CHANGES:",len(life["changes"]))
for name in ("EMERGING_RESEARCH","ESTABLISHED_RESEARCH"):
    rows=[r for r in o["paths"].get(name,[]) if r["identity"]=="PRIMARY_EQUITY_CANDIDATE"]
    print(name,"PRIMARY_EQUITY_COUNT:",len(rows),"PREVIEW_NOT_RANKED:")
    for r in rows[:15]:
        print(json.dumps(r,ensure_ascii=False))
PY
echo "========== 07 - EXISTING SERVICES =========="
for unit in mofid-browser portfolio-mcp portfolio-tunnel portfolio-control-center portfolio-control-gateway; do
 printf '%s: ' "$unit"; systemctl is-active "$unit.service" || true
done
echo "CAPITAL_RESEARCH_AUDIT: PASS (research only; not strategy validation)"
echo "RESULTS: $OUT"
echo "Do not upload private reports."
)
