import json
import time
import unicodedata

from pathlib import Path
from audit_logger import audited

SNAPSHOT = Path(
    "/var/lib/portfolio-status/latest.json"
)

def load_snapshot():
    try:

        if SNAPSHOT.stat().st_size > 12000000:
            raise ValueError("SNAPSHOT_SIZE_LIMIT")

        data = json.loads(
            SNAPSHOT.read_text(encoding="utf-8")
        )

        if data.get("version") != "1.31.0":
            raise ValueError("SNAPSHOT_VERSION")

        return data

    except Exception:
        return None

def metadata(data):

    age = time.time() - data["generated_epoch"]

    return {
        "snapshot_generated_at": data["generated_at"],
        "snapshot_age_seconds": round(age, 2),
        "snapshot_stale": not 0 <= age <= 360,
        "snapshot_status": data["status"],
        "source_mode": "READ_ONLY_SNAPSHOT"
    }

def read_section(name):

    data = load_snapshot()

    if data is None:
        return {"status": "SNAPSHOT_UNAVAILABLE"}

    result = dict(
        data["sections"].get(
            name,
            {"status": "UNAVAILABLE"}
        )
    )

    result.update(metadata(data))

    return result

def normalize(value):

    value = unicodedata.normalize(
        "NFKC", value
    )

    return (
        value.replace("ي", "ی")
        .replace("ك", "ک")
        .replace("\u200c", "")
        .replace(" ", "")
        .strip()
        .upper()
    )

def register_status_tools(mcp):

    @mcp.tool()
    @audited
    def get_system_health():
        """Return service, authentication and tunnel health
        from a restricted read-only status snapshot."""
        return read_section("health")

    @mcp.tool()
    @audited
    def get_research_status():
        """Return the independent historical technical
        research engine coverage and cache status."""
        return read_section("research")

    @mcp.tool()
    @audited
    def get_financial_coverage():
        """Return validated financial cache coverage and
        independently collected financial statistics.
        Collection is not full fundamental analysis."""
        return read_section("market")

    @mcp.tool()
    @audited
    def get_universe_coverage():
        """Return the latest heuristic normalized market
        universe coverage, including report freshness."""
        return read_section("universe")

    @mcp.tool()
    @audited
    def get_scan_diagnostics():
        """Return bounded aggregate scanner diagnostic
        counts. Raw logs are not exposed."""
        return read_section("diagnostics")

    @mcp.tool()
    @audited
    def get_market_dashboard():
        """Return consolidated market, financial,
        historical research and system health status."""

        data = load_snapshot()

        if data is None:
            return {"status": "SNAPSHOT_UNAVAILABLE"}

        return {
            "status": data["status"],
            "version": data["version"],
            **metadata(data),
            **data["sections"]
        }

    @mcp.tool()
    @audited
    def get_symbol_research(symbol: str):
        """Return stored public-market technical and
        financial research for an exact symbol or ISIN.
        Results are not live quotes or trade signals."""

        if not isinstance(symbol, str):
            return {"status": "INVALID_SYMBOL"}

        if not 1 <= len(symbol.strip()) <= 64:
            return {"status": "INVALID_SYMBOL"}

        query = normalize(symbol)

        if not query:
            return {"status": "INVALID_SYMBOL"}

        data = load_snapshot()

        if data is None:
            return {"status": "SNAPSHOT_UNAVAILABLE"}

        symbols = data["symbols"]

        if query in symbols:
            matches = [symbols[query]]

        else:
            matches = [
                item for item in symbols.values()
                if normalize(
                    item.get("symbol") or ""
                ) == query
            ]

        if not matches:
            return {
                "status": "NOT_FOUND",
                **metadata(data)
            }

        if len(matches) > 1:
            return {
                "status": "AMBIGUOUS_SYMBOL",
                "matches": [
                    {
                        "isin": item["isin"],
                        "symbol": item["symbol"],
                        "asset_group": item["asset_group"]
                    }
                    for item in matches[:10]
                ],
                **metadata(data)
            }

        return {
            "status": "OK",
            **metadata(data),
            "research": matches[0],
            "live_quote_verified": False,
            "trade_signal": False
        }



    # MCP_RELEASE_V132_FINAL

    @mcp.tool()
    @audited
    def get_quality_status():
        """Return audited research quality, backtest,
        risk, fund NAV and money flow evidence.
        No trading signals or trading actions."""

        data = load_snapshot()

        if data is None:
            return {"status": "SNAPSHOT_UNAVAILABLE"}

        meta = metadata(data)

        if meta["snapshot_stale"]:
            return {
                "status": "STALE_SNAPSHOT",
                **meta
            }

        quality = dict(
            data["sections"].get("quality", {})
        )

        funds = dict(quality.get("funds", {}))
        funds.pop("symbols", None)

        return {
            "status": quality.get(
                "status", "UNAVAILABLE"
            ),
            "release": "2.0.0-rc.1",
            **meta,
            "quality_report_stale": quality.get(
                "report_stale"
            ),
            "backtest": quality.get("backtest"),
            "temporal_validation": quality.get("temporal_validation"),
            "risk": quality.get("risk"),
            "funds": funds,
            "money_flow": quality.get("money_flow"),
            "production_strategy_approved": False,
            "trading_actions_available": False
        }

    @mcp.tool()
    @audited
    def get_release_status():
        """Return MCP release version, system coverage
        and research validation limitations."""

        data = load_snapshot()

        if data is None:
            return {"status": "SNAPSHOT_UNAVAILABLE"}

        meta = metadata(data)

        return {
            "status": (
                "STALE_SNAPSHOT"
                if meta["snapshot_stale"]
                else data["status"]
            ),
            "release": "2.0.0-rc.1",
            "snapshot_version": data["version"],
            **meta,
            "sections": {
                name: value.get("status", "UNKNOWN")
                for name, value in data["sections"].items()
                if isinstance(value, dict)
            },
            "independent_model_validation_completed": (
                not meta["snapshot_stale"]
                and data["sections"].get("quality", {}).get(
                    "status"
                ) == "OK"
                and (
                    data["sections"].get("quality", {}).get(
                        "temporal_validation"
                    ) or {}
                ).get("status") == "COMPLETED_EXPLORATORY"
            ),
            "independent_model_validation_level": (
                (
                    data["sections"].get("quality", {}).get(
                        "temporal_validation"
                    ) or {}
                ).get("status")
            ),
            "independent_holdout_verified": False,
            "production_strategy_approved": False,
            "comprehensive_security_audit_completed": False,
            "operational_core_installed": True,
            "action_plan_installed": True,
            "release_channel": "RELEASE_CANDIDATE",
            "trading_actions_available": False
        }

