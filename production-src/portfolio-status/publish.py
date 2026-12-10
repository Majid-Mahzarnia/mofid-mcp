import os
import re
import grp
import json
import math
import time
import sqlite3
import tempfile
import subprocess

from pathlib import Path
from statistical_ranking import build_statistical_ranking
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone

os.umask(0o077)

VERSION = "1.31.0"

MARKET_DB = Path(
    "/home/mofid-agent/database/market.db"
)

RESEARCH_DB = Path(
    "/var/lib/portfolio-research/research.db"
)

UNIVERSE_FILE = Path(
    "/var/lib/portfolio-universe/latest.json"
)

OUTPUT = Path(
    "/var/lib/portfolio-status/latest.json"
)

def now():
    return datetime.now(timezone.utc).isoformat()

def finite(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )

def safe_text(value, limit=120):
    if not isinstance(value, str):
        return None

    value = value.strip()

    if len(value) > limit:
        return None

    if any(ord(c) < 32 for c in value):
        return None

    return value

def select_fields(data, keys):
    if not isinstance(data, dict):
        return {}

    result = {}

    for key in keys:
        value = data.get(key)

        if value is None or isinstance(value, bool):
            result[key] = value

        elif finite(value):
            result[key] = value

        elif isinstance(value, str):
            result[key] = safe_text(value, 160)

    return result

def open_db(path):
    conn = sqlite3.connect(
        path.as_uri() + "?mode=ro",
        uri=True,
        timeout=5
    )

    conn.execute("PRAGMA query_only=ON")
    conn.execute("PRAGMA busy_timeout=5000")

    return conn

def command_json(args, timeout=30):
    env = dict(os.environ)

    env["SYSTEMD_PAGER"] = "cat"
    env["SYSTEMD_COLORS"] = "0"

    result = subprocess.run(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=timeout,
        env=env,
        check=True
    )

    if len(result.stdout) > 4000000:
        raise ValueError("OUTPUT_LIMIT")

    value = json.loads(result.stdout)

    if not isinstance(value, dict):
        raise ValueError("INVALID_RESULT")

    return value

def unavailable(exc):
    return {
        "status": "UNAVAILABLE",
        "error_type": type(exc).__name__
    }

def percentage(n, total):
    return round(
        n * 100 / total, 2
    ) if total else 0

def market():
    symbols = {}

    with closing(open_db(MARKET_DB)) as db:

        db.execute("BEGIN")

        for isin, symbol, group in db.execute("""
            SELECT isin, symbol, asset_group
            FROM market_universe
        """):
            if not isinstance(isin, str):
                continue

            if not re.fullmatch(
                r"[A-Z0-9]{12}", isin
            ):
                continue

            symbols[isin] = {
                "isin": isin,
                "symbol": safe_text(symbol),
                "asset_group": safe_text(group),
                "standard_available": False,
                "historical_available": False,
                "financial_available": False,
                "fundamental_analysis": "NOT_PERFORMED",
                "trading_eligibility": "NOT_EVALUATED"
            }

        standard = {
            r[0] for r in db.execute("""
                SELECT isin
                FROM global_symbol_analysis
            """)
        }

        history = dict(db.execute("""
            SELECT isin, COUNT(*)
            FROM daily_candles
            WHERE adjusted=1
            GROUP BY isin
            HAVING COUNT(*) >= 60
        """))

        for isin, count in history.items():
            if isin in symbols:
                symbols[isin]["historical_available"] = True
                symbols[isin]["candle_count"] = count

        for isin in standard:
            if isin in symbols:
                symbols[isin]["standard_available"] = True

        valid = 0
        invalid = 0
        independent = 0
        fresh = 0
        fields = Counter()

        allowed = (
            "eps",
            "pe",
            "gpe",
            "dpsValue",
            "floatPercent",
            "averageVolume30",
            "averageVolume90",
            "averageVolume360"
        )

        for isin, epoch, raw in db.execute("""
            SELECT isin, fetched_epoch, payload_json
            FROM financial_cache
        """):

            try:
                payload = json.loads(raw)
                data = payload.get("data")

                if (
                    payload.get("isSuccess") is not True
                    or not isinstance(data, dict)
                    or data.get("symbolIsin") != isin
                ):
                    raise ValueError("INVALID_PAYLOAD")

            except (
                ValueError,
                TypeError,
                AttributeError
            ):
                invalid += 1
                continue

            if isin not in symbols:
                continue

            valid += 1

            if isin not in standard:
                independent += 1

            age = (
                time.time() - epoch
                if finite(epoch) else None
            )

            is_fresh = (
                age is not None
                and 0 <= age < 86400
            )

            if is_fresh:
                fresh += 1

            values = {}

            for key in allowed:

                value = data.get(key)

                if finite(value):
                    values[key] = value
                    fields[key] += 1

                elif value is None:
                    values[key] = None

            fiscal = data.get("fiscalYear")

            if (
                isinstance(fiscal, str)
                and re.fullmatch(
                    r"[\d/\- ]{1,32}",
                    fiscal
                )
            ):
                values["fiscalYear"] = fiscal

            symbols[isin].update({
                "financial_available": True,
                "financial_cache_fresh": is_fresh,
                "financial_fetched_epoch": (
                    epoch if finite(epoch) else None
                ),
                "financial_fields": values
            })

        total = len(symbols)

        standard_count = sum(
            i in symbols for i in standard
        )

        history_count = sum(
            i in symbols for i in history
        )

        candles = db.execute("""
            SELECT COUNT(*)
            FROM daily_candles
            WHERE adjusted=1
        """).fetchone()[0]

        summary = {
            "status": "OK",
            "universe_symbols": total,
            "history_ready": history_count,
            "history_coverage_percent": percentage(
                history_count, total
            ),
            "standard_analyzed": standard_count,
            "standard_coverage_percent": percentage(
                standard_count, total
            ),
            "financial_valid": valid,
            "financial_invalid": invalid,
            "financial_independent": independent,
            "financial_fresh": fresh,
            "financial_coverage_percent": percentage(
                valid, total
            ),
            "remaining_without_history": (
                total - history_count
            ),
            "remaining_without_financial": (
                total - valid
            ),
            "stored_adjusted_candles": candles,
            "financial_field_counts": dict(fields),
            "financial_validation": (
                "PAYLOAD_AND_IDENTITY_ONLY"
            ),
            "fundamental_analysis": "NOT_PERFORMED"
        }

    return summary, symbols

TECHNICAL_KEYS = {
    "sma20", "sma50", "sma200",
    "ema12", "ema26",
    "rsi", "rsi14",
    "macd", "macdsignal",
    "macdhistogram", "macdhist",
    "atr", "atr14", "atrpercent",
    "momentum20", "momentum50",
    "momentum20pct", "momentum50pct",
    "momentum20percent", "momentum50percent",
    "bollingerupper", "bollingerlower",
    "bollingermiddle", "bollingerbandwidth",
    "bollingerstd20",
    "volatility", "volatility20",
    "dailyvolatility", "dailyvolatility20",
    "annualvolatility", "annualizedvolatility",
    "drawdown", "drawdown252", "maxdrawdown252",
    "volumeratio", "volumeratio20",
    "lastclose", "close",
    "trend"
}

def technical_fields(payload):
    result = {}

    def walk(node, prefix="", depth=0):
        if depth > 5 or not isinstance(node, dict):
            return

        for key, value in node.items():

            if not isinstance(key, str):
                continue

            if not re.fullmatch(
                r"[A-Za-z0-9_]{1,64}", key
            ):
                continue

            path = prefix + key

            normalized = re.sub(
                r"[^a-z0-9]",
                "",
                key.lower()
            )

            if normalized in TECHNICAL_KEYS:

                if finite(value):
                    result[path] = value

                elif (
                    normalized == "trend"
                    and isinstance(value, str)
                    and value.upper() in {
                        "UPTREND", "DOWNTREND",
                        "SIDEWAYS", "BULLISH",
                        "BEARISH", "NEUTRAL",
                        "UP", "DOWN", "MIXED",
                        "UNKNOWN"
                    }
                ):
                    result[path] = value

            if isinstance(value, dict):
                walk(
                    value,
                    path + ".",
                    depth + 1
                )

    walk(payload)

    return result


def export_return_statistics(payload):

    indicators = payload.get("indicators", {})

    if not isinstance(indicators, dict):
        return None

    stats = indicators.get("return_statistics")

    if not isinstance(stats, dict):
        return None

    if stats.get("basis") != "ADJUSTED_CLOSE_TO_CLOSE":
        return None

    result = select_fields(stats, (
        "basis",
        "scope",
        "zero_volume_excluded",
        "flat_returns_in_denominator",
        "available_candles",
        "available_returns"
    ))

    windows = stats.get("windows", {})

    if not isinstance(windows, dict):
        return None

    result["windows"] = {}

    allowed_fields = (
        "status",
        "observations",
        "required_returns",
        "available_returns",
        "positive_days",
        "negative_days",
        "flat_days",
        "positive_percent",
        "negative_percent",
        "flat_percent",
        "cumulative_return_percent",
        "average_daily_return_percent",
        "average_positive_return_percent",
        "average_negative_return_percent",
        "daily_profit_factor",
        "maximum_drawdown_percent",
        "longest_positive_streak",
        "longest_negative_streak",
        "positive_days_above_50_percent"
    )

    for key in (
        "all", "1", "3", "5",
        "10", "30", "90", "240"
    ):

        item = windows.get(key)

        if isinstance(item, dict):

            result["windows"][key] = select_fields(
                item, allowed_fields
            )

    return result


def enrich_research(symbols):
    count = 0

    with closing(open_db(RESEARCH_DB)) as db:

        for row in db.execute("""
            SELECT
                isin,
                status,
                candle_count,
                last_candle_date,
                calculated_at,
                payload_json
            FROM historical_analysis
        """):

            isin, status, candles, day, calculated, raw = row

            if isin not in symbols:
                continue

            try:
                payload = json.loads(raw)
            except (TypeError, ValueError):
                continue

            fields = technical_fields(payload)

            symbols[isin]["research"] = {
                "status": safe_text(status, 64),
                "candle_count": candles,
                "last_candle_date": safe_text(day, 32),
                "calculated_at": safe_text(calculated, 64),
                "engine_version": safe_text(
                    payload.get("engine_version"), 32
                ),
                "return_statistics": (
                    export_return_statistics(payload)
                ),
                "technical_fields": fields,
                "technical_fields_exported": len(fields),
                "live_quote_verified": False,
                "ranking_eligible": False
            }

            count += 1

    return count

def research_status():
    data = command_json([
        "/usr/local/bin/portfolio",
        "research"
    ])

    return select_fields(data, (
        "status", "version", "generated_at",
        "universe_symbols",
        "eligible_history_symbols",
        "historical_analyzed",
        "historical_invalid",
        "historical_without_standard",
        "historical_standard_overlap",
        "historical_stale",
        "cached_analyses",
        "recalculated_analyses",
        "standard_analyzed",
        "combined_unique_research_coverage",
        "combined_coverage_percent",
        "duration_seconds",
        "report_age_seconds",
        "report_stale",
        "source_database_mode",
        "external_api_requests",
        "trading_rankings_modified"
    ))

def health():
    data = command_json([
        "/usr/local/bin/portfolio",
        "health"
    ])

    result = {
        "status": "OK",
        "services": {},
        "tunnel": select_fields(
            data.get("tunnel", {}),
            (
                "live", "ready",
                "control_plane_status",
                "control_plane_state",
                "http_status",
                "consecutive_failures",
                "last_success"
            )
        ),
        "local_mcp": select_fields(
            data.get("local_mcp", {}),
            ("status", "tool_count")
        ),
        "authentication": select_fields(
            data.get("authentication", {}),
            ("status", "updated_at")
        ),
        "financial_refresh": select_fields(
            data.get("financial_refresh", {}),
            (
                "status", "stage",
                "last_success_at",
                "completed_at",
                "duration_seconds",
                "request_pending"
            )
        ),
        "scanner": select_fields(
            data.get("scanner", {}),
            (
                "status", "stage",
                "last_success_at",
                "started_at",
                "completed_at",
                "run_id",
                "report_age_seconds",
                "duration_seconds",
                "batch_analyzed",
                "request_pending"
            )
        )
    }

    allowed_services = (
        "mofid-market.timer",
        "mofid-market.service",
        "mofid-browser.service",
        "mofid-refresh.service",
        "mofid-auth-web.service",
        "portfolio-mcp.service",
        "portfolio-tunnel.service"
    )

    services = data.get("services", {})

    for unit in allowed_services:

        result["services"][unit] = select_fields(
            services.get(unit, {}),
            (
                "LoadState",
                "ActiveState",
                "SubState",
                "Result"
            )
        )

    for unit in (
        "portfolio-research.service",
        "portfolio-research.timer",
        "portfolio-status.timer",
        "portfolio-universe.service",
        "portfolio-universe.timer"
    ):
        try:
            completed = subprocess.run(
                [
                    "/usr/bin/systemctl",
                    "show", unit,
                    "--no-pager",
                    "-p", "LoadState",
                    "-p", "ActiveState",
                    "-p", "SubState",
                    "-p", "Result"
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=5,
                check=True
            )

            result["services"][unit] = dict(
                line.split("=", 1)
                for line in completed.stdout.splitlines()
                if "=" in line
            )

        except Exception:
            result["services"][unit] = {
                "status": "UNAVAILABLE"
            }

    auth_status = result["authentication"].get(
        "status"
    )

    refresh_status = result["financial_refresh"].get(
        "status"
    )

    result["authentication_required"] = (
        True if (
            auth_status in {"AUTH_REQUIRED", "OTP_REQUIRED"}
            or refresh_status == "AUTH_REQUIRED"
        )
        else False if (
            auth_status == "AUTHENTICATED"
            and refresh_status == "SUCCESS"
        )
        else None
    )

    # AUTH_GUARD_V10

    def read_safe_state(path):

        try:

            data = json.loads(
                Path(path).read_text(
                    encoding="utf-8"
                )
            )

            return data if isinstance(data, dict) else {}

        except (OSError, ValueError):

            return {}

    home = Path("/home/mofid-agent")

    auth_disk = read_safe_state(
        home / "auth/state.json"
    )

    guard_disk = read_safe_state(
        home / "auth/guard.json"
    )

    result["authentication_persistent"] = (
        select_fields(
            auth_disk,
            (
                "status",
                "authenticated",
                "updated_at"
            )
        )
    )

    result["auth_guard"] = select_fields(
        guard_disk,
        (
            "status",
            "reason",
            "source",
            "blocked_at",
            "retry_after_epoch",
            "cleared_at"
        )
    )

    if auth_disk.get("status") == "AUTH_REQUIRED":

        result["authentication_required"] = True

    elif (
        guard_disk.get("status") == "BLOCKED"
        and guard_disk.get("reason") ==
            "SESSION_CHECK_REQUIRED"
        and guard_disk.get(
            "retry_after_epoch", 0
        ) > time.time()
    ):

        result["authentication_required"] = None

    result["session_verified_live"] = False

    return result

def numeric_summary(value, depth=0):

    if depth > 6:
        return None

    if isinstance(value, bool) or finite(value):
        return value

    if not isinstance(value, dict):
        return None

    result = {}

    for key, item in value.items():

        if not isinstance(key, str):
            continue

        if not re.fullmatch(
            r"[A-Za-z0-9_]{1,80}", key
        ):
            continue

        safe = numeric_summary(item, depth + 1)

        if safe is not None:
            result[key] = safe

    return result

def universe():
    age = time.time() - UNIVERSE_FILE.stat().st_mtime

    if UNIVERSE_FILE.stat().st_size > 20000000:
        raise ValueError("UNIVERSE_FILE_TOO_LARGE")

    data = json.loads(
        UNIVERSE_FILE.read_text(encoding="utf-8")
    )

    summary = data.get("summary")

    if not isinstance(summary, dict):
        raise ValueError("INVALID_UNIVERSE_SUMMARY")

    return {
        "status": "OK",
        "version": "9.2",
        "report_age_seconds": round(age),
        "report_stale": not 0 <= age <= 1800,
        "summary": numeric_summary(summary),
        "classification": "HEURISTIC_NOT_OFFICIAL",
        "automatic_recalculation": (
            subprocess.run(
                [
                    "/usr/bin/systemctl",
                    "is-enabled",
                    "portfolio-universe.timer"
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5
            ).returncode == 0
        )
    }

def diagnostics():
    result = subprocess.run(
        [
            "/usr/bin/journalctl",
            "-u", "mofid-market.service",
            "--since", "2 hours ago",
            "-n", "20000",
            "--no-pager",
            "-o", "cat"
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=20,
        check=True
    )

    counts = Counter()
    reasons = Counter()
    reason_ids = defaultdict(set)

    for line in result.stdout.splitlines():

        for marker in (
            "INDEPENDENT_FINANCIAL_ATTEMPT",
            "INDEPENDENT_FINANCIAL_SUCCESS",
            "INDEPENDENT_FINANCIAL_SKIP",
            "HISTORY_ONLY_SAVED",
            "MARKET_SCAN_SUCCESS",
            "MARKET_SCAN_FAILED"
        ):
            if marker in line:
                counts[marker] += 1

        match = re.search(
            r"(?:STANDARD_VALIDATION_SKIP|STANDARD_QUOTE_GATE): "
            r"([A-Z0-9]{12}) ([A-Z0-9_]{1,80})",
            line
        )

        if match:
            isin, reason = match.groups()
            reasons[reason] += 1
            reason_ids[reason].add(isin)

    return {
        "status": "OK",
        "window_minutes": 120,
        "event_counts": dict(counts),
        "skip_reason_events": dict(reasons),
        "unique_symbols_by_reason": {
            key: len(value)
            for key, value in reason_ids.items()
        },
        "line_limit": 20000,
        "raw_logs_exported": False
    }

# RESEARCH_BOUNDED_RETRY
def retry_research(func):

    for attempt in range(3):

        try:
            return func()

        except (
            sqlite3.OperationalError,
            subprocess.CalledProcessError
        ) as exc:

            if attempt == 2:
                return unavailable(exc)

            time.sleep(2 if attempt == 0 else 4)

        except Exception as exc:
            return unavailable(exc)


def section(func):
    try:
        return func()
    except Exception as exc:
        return unavailable(exc)


# FUNDAMENTAL_INTEGRATION_V95B

def fundamental_status(symbols):

    path = Path(
        "/var/lib/portfolio-fundamental/latest.json"
    )

    if path.stat().st_size > 12000000:
        raise ValueError("FUNDAMENTAL_SIZE_LIMIT")

    report = json.loads(
        path.read_text(encoding="utf-8")
    )

    summary = report["summary"]

    if summary["status"] != "SUCCESS":
        raise ValueError("INVALID_FUNDAMENTAL_REPORT")

    age = time.time() - summary["generated_epoch"]
    stale = not 0 <= age <= 1800

    exported = 0

    for isin, research in report["symbols"].items():

        if isin not in symbols:
            continue

        status = research.get("status")

        symbols[isin]["fundamental_research"] = {
            "status": status,
            "method": "FINANCIAL_RATIO_RESEARCH",
            "metrics": select_fields(
                research.get("metrics", {}),
                (
                    "eps", "pe", "group_pe", "dps",
                    "earnings_yield_percent",
                    "relative_pe_discount_percent",
                    "indicative_payout_ratio_percent",
                    "first_observed_eps",
                    "first_eps_observed_at",
                    "observed_eps_change_percent"
                )
            ),
            "financial_fresh": research.get(
                "financial_fresh"
            ),
            "report_stale": stale,
            "full_financial_statement_analysis": False,
            "ranking_eligible": False
        }

        symbols[isin]["fundamental_analysis"] = (
            "PRELIMINARY_RATIO_RESEARCH"
            if status == "RATIO_RESEARCH_AVAILABLE"
            and not stale
            else status
        )

        exported += 1

    return {
        "status": "OK",
        "version": summary["version"],
        "generated_at": summary["generated_at"],
        "report_age_seconds": round(age),
        "report_stale": stale,
        "exported_symbols": exported,
        "status_counts": numeric_summary(
            summary["status_counts"]
        ),
        "ratio_research_available": summary[
            "ratio_research_available"
        ],
        "full_fundamental_analysis": False,
        "trading_rankings_modified": False
    }



# QUALITY_INTEGRATION_V1112

def independent_validation_status():
    path = Path("/var/lib/portfolio-validation/latest.json")
    try:
        if path.stat().st_size > 2000000:
            return {"status": "REPORT_TOO_LARGE"}
        report = json.loads(path.read_text(encoding="utf-8"))
        if report.get("version") not in ("1.0.0", "1.1.0"):
            return {"status": "UNSUPPORTED_REPORT"}
        age = time.time() - report["generated_epoch"]
        report["report_age_seconds"] = round(age)
        report["report_stale"] = not 0 <= age <= 604800
        return report
    except (OSError, ValueError, TypeError, KeyError):
        return {"status": "UNAVAILABLE"}


def quality_status(symbols):

    path = Path("/var/lib/portfolio-quality/latest.json")

    if path.stat().st_size > 12000000:
        raise ValueError("QUALITY_REPORT_SIZE")

    report = json.loads(path.read_text(encoding="utf-8"))

    if report.get("status") != "SUCCESS":
        raise ValueError("QUALITY_REPORT_INVALID")

    age = time.time() - report["generated_epoch"]

    for isin, risk in report.get("symbols", {}).items():

        if isin in symbols:

            symbols[isin]["net_risk_research"] = risk

    return {
        "status": "OK",
        "version": report["version"],
        "generated_at": report["generated_at"],
        "report_age_seconds": round(age),
        "report_stale": not 0 <= age <= 1800,
        "backtest": report["backtest"],
        "temporal_validation": independent_validation_status(),
        "risk": report["risk"],
        "funds": report["funds"],
        "money_flow": report["money_flow"],
        "trading_rankings_modified": False
    }



# OPERATIONAL_TRADE_LEVEL_EXPORT_V2

def operational_trade_levels():

    output = {}

    allowed_fields = (
        "status",
        "entry_low_irr",
        "entry_high_irr",
        "stop_loss_irr",
        "target_1_irr",
        "target_2_irr",
        "market_price_irr",
        "candle_date",
        "minimum_required_rr",
        "maximum_risk_percent",
        "risk_reward",
        "risk_percent"
    )

    with closing(open_db(MARKET_DB)) as db:

        db.execute("BEGIN")

        rows = db.execute("""
            SELECT
                s.isin,
                s.run_id,
                s.trade_date,
                t.horizon,
                t.observed_at,
                t.status,
                t.payload_json
            FROM global_symbol_analysis s
            JOIN trade_level_history t
              ON t.isin = s.isin
             AND t.run_id = s.run_id
            WHERE s.generated_epoch BETWEEN ? AND ?
        """, (
            time.time() - 86400,
            time.time()
        ))

        for (
            isin,
            run_id,
            trade_date,
            horizon,
            observed_at,
            status,
            payload
        ) in rows:

            if horizon not in (
                "short", "swing", "medium", "long"
            ):
                continue

            try:
                stamp = datetime.fromisoformat(
                    observed_at
                )

                if stamp.tzinfo is None:
                    continue

                age = time.time() - stamp.timestamp()

                if not 0 <= age <= 86400:
                    continue

                raw = json.loads(payload)

                if not isinstance(raw, dict):
                    continue

                if raw.get("status") != status:
                    continue

                levels = select_fields(
                    raw, allowed_fields
                )

            except (
                ValueError,
                TypeError,
                OverflowError,
                OSError
            ):
                continue

            output.setdefault(isin, {})[horizon] = {
                "run_id": run_id,
                "trade_date": trade_date,
                "observed_at": observed_at,
                "levels": levels
            }

    return output


def main():

    market_data, symbols = market()

    research = retry_research(research_status)

    research_enrichment = retry_research(
        lambda: {
            "status": "OK",
            "exported_symbols": enrich_research(symbols)
        }
    )

    sections = {
        "market": market_data,
        "research": research,
        "research_export": research_enrichment,
        "health": section(health),
        "universe": section(universe),
        "diagnostics": section(diagnostics)
    }

    fundamental = section(
        lambda: fundamental_status(symbols)
    )

    sections["fundamental"] = fundamental

    market_data["fundamental_research"] = fundamental

    if fundamental.get("status") == "OK":
        market_data["fundamental_analysis"] = (
            "PRELIMINARY_RATIO_RESEARCH"
        )

    sections["quality"] = section(
        lambda: quality_status(symbols)
    )

    sections["statistical_ranking"] = section(
        lambda: build_statistical_ranking(symbols)
    )

    failed = [
        key for key, value in sections.items()
        if value.get("status") == "UNAVAILABLE"
    ]

    snapshot = {
        "version": VERSION,
        "generated_at": now(),
        "generated_epoch": time.time(),
        "status": "PARTIAL" if failed else "OK",
        "unavailable_sections": failed,
        "sections": sections,
        "symbols": symbols,
        "operational_trade_levels": operational_trade_levels()
    }

    raw = json.dumps(
        snapshot,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":")
    ).encode("utf-8")

    if len(raw) > 12000000:
        raise RuntimeError("SNAPSHOT_SIZE_LIMIT")

    gid = grp.getgrnam("portfolio-mcp").gr_gid

    fd, temporary = tempfile.mkstemp(
        prefix=".status-",
        dir=OUTPUT.parent
    )

    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())

        os.chown(temporary, 0, gid)
        os.chmod(temporary, 0o640)
        os.replace(temporary, OUTPUT)

    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

    print(json.dumps({
        "status": snapshot["status"],
        "version": VERSION,
        "generated_at": snapshot["generated_at"],
        "symbols": len(symbols),
        "financial_valid": market_data["financial_valid"],
        "financial_independent": market_data[
            "financial_independent"
        ],
        "unavailable_sections": failed
    }))

if __name__ == "__main__":
    main()
