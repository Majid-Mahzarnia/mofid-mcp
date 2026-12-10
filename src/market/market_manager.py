import os
import json
import math
import uuid
import fcntl
import tempfile

from pathlib import Path
from datetime import datetime, timezone

os.umask(0o077)

MARKET = Path.home() / "market"
CONTROL = MARKET / "control"

REPORT = MARKET / "market-scan.json"
STATE = CONTROL / "state.json"
REQUEST = CONTROL / "request.json"
QUEUE_LOCK = CONTROL / "queue.lock"

INTERVAL = 300

HORIZONS = {
    "short": {
        "title_fa": "کوتاه مدت",
        "period": "1-7 days"
    },
    "swing": {
        "title_fa": "نوسان گیری",
        "period": "1-4 weeks"
    },
    "medium": {
        "title_fa": "میان مدت",
        "period": "1-3 months"
    },
    "long": {
        "title_fa": "بلند مدت",
        "period": "3-12 months"
    }
}

GROUPS = {
    "EQUITY": "سهام",
    "EQUITY_FUND": "صندوق سهامی",
    "FIXED_INCOME_FUND": "صندوق درآمد ثابت",
    "MIXED_FUND": "صندوق مختلط",
    "COMMODITY_FUND": "صندوق کالایی",
    "FUND_OF_FUNDS": "صندوق در صندوق",
    "REAL_ESTATE_FUND": "صندوق املاک",
    "SECTOR_FUND": "صندوق بخشی"
}

def now():
    return datetime.now(timezone.utc).isoformat()

def read_json(path, default=None):

    try:
        return json.loads(
            path.read_text(encoding="utf-8")
        )
    except FileNotFoundError:
        return default

def atomic_json(path, data):

    fd, temporary = tempfile.mkstemp(
        prefix=".market-",
        dir=path.parent
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:

            json.dump(
                data,
                f,
                ensure_ascii=False,
                indent=2,
                allow_nan=False
            )

            f.flush()
            os.fsync(f.fileno())

        os.chmod(temporary, 0o600)
        os.replace(temporary, path)

    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

def age_seconds(value):

    try:
        timestamp = datetime.fromisoformat(value)

        return max(
            0,
            (
                datetime.now(timezone.utc)
                - timestamp
            ).total_seconds()
        )

    except Exception:
        return None

def get_market_scan_status():

    state = read_json(
        STATE,
        {"status": "IDLE"}
    )

    request = read_json(REQUEST, None)
    report = read_json(REPORT, None)

    result = dict(state)

    # AUTH_GUARD_V10
    from auth_guard import guard_status

    guard = guard_status()

    result["auth_guard"] = guard

    if guard.get("blocked"):

        reason = guard["reason"]

        result["status"] = (
            "WAITING_FOR_AUTH"
            if reason == "AUTH_REQUIRED"
            else "WAITING_FOR_SESSION_CHECK"
            if reason == "SESSION_CHECK_REQUIRED"
            else "API_COOLDOWN"
        )

        result["authentication_required"] = (
            guard.get("authentication_required")
        )

    result["request_pending"] = request is not None

    if request:

        result["pending_request_id"] = request.get(
            "request_id"
        )

        if (
            result.get("status") != "RUNNING"
            and not guard.get("blocked")
        ):
            result["status"] = "QUEUED"

    if report:

        result["report_available"] = True

        result["report_generated_at"] = report.get(
            "generated_at"
        )

        result["report_age_seconds"] = age_seconds(
            report.get("generated_at")
        )

        result["report_run_id"] = report.get("run_id")

    else:
        result["report_available"] = False


    # LIVE_PROGRESS_INTEGRATION_V1

    try:

        from market_live_progress import get_live_progress

        result["live_progress"] = get_live_progress(state)

    except Exception as live_error:

        result["live_progress"] = {
            "status": "UNAVAILABLE",
            "error_type": type(live_error).__name__
        }

    return result

def request_market_scan():

    with QUEUE_LOCK.open("a") as lock:

        fcntl.flock(lock, fcntl.LOCK_EX)

        current = read_json(STATE, {})
        pending = read_json(REQUEST, None)

        running_age = age_seconds(
            current.get("started_at")
        )

        if (
            current.get("status") == "RUNNING"
            and running_age is not None
            and running_age < 1200
        ):
            return {
                "status": "RUNNING",
                "request_id": current.get("request_id")
            }

        if pending:

            return {
                "status": "QUEUED",
                "request_id": pending.get("request_id")
            }

        request = {
            "request_id": str(uuid.uuid4()),
            "requested_at": now(),
            "trigger": "MCP_REQUEST"
        }

        atomic_json(REQUEST, request)

        return {
            "status": "QUEUED",
            **request
        }

def number(value):

    if isinstance(value, bool):
        return None

    if not isinstance(value, (int, float)):
        return None

    if not math.isfinite(value):
        return None

    return value

def select_top_ten(groups, details):

    candidates = {}

    for group, rows in groups.items():

        if not isinstance(rows, list):
            continue

        for row in rows:

            score = number(row.get("score"))
            isin = row.get("isin")

            if (
                not isin
                or score is None
                or score < 65
                or row.get("status")
                != "RESEARCH_CANDIDATE"
            ):
                continue

            item = dict(row)

            item["group"] = group

            item["group_fa"] = GROUPS.get(
                group,
                group
            )

            item["group_rank"] = row.get("rank")

            detail = details.get(isin, {})

            technical = detail.get("technical", {})

            item["last_trade_date"] = detail.get(
                "last_trade_date"
            )

            item["annual_volatility_60"] = number(
                technical.get("annual_volatility_60")
            )

            item["max_drawdown_60"] = number(
                technical.get("max_drawdown_60")
            )

            item["max_drawdown_250"] = number(
                technical.get("max_drawdown_250")
            )

            item["relative_volume"] = number(
                technical.get("relative_volume")
            )

            previous = candidates.get(isin)

            if (
                previous is None
                or score > previous["score"]
            ):
                candidates[isin] = item

    ordered = sorted(
        candidates.values(),
        key=lambda item: (
            -item["score"],
            -(number(item.get("risk_score")) or 0),
            -(number(item.get("liquidity_score")) or 0),
            item["isin"]
        )
    )

    selected = ordered[:10]

    # Include both equities and funds when eligible
    # candidates from both categories are available.

    for is_equity in (True, False):

        matching = [
            item for item in ordered
            if (item["group"] == "EQUITY") == is_equity
        ]

        already_present = any(
            (item["group"] == "EQUITY") == is_equity
            for item in selected
        )

        if matching and not already_present:

            replacement = dict(matching[0])

            replacement["selection_reason"] = (
                "ASSET_CATEGORY_COVERAGE"
            )

            if len(selected) >= 10:
                selected[-1] = replacement
            else:
                selected.append(replacement)

    selected.sort(
        key=lambda item: (
            -item["score"],
            -(number(item.get("risk_score")) or 0),
            item["isin"]
        )
    )

    for rank, item in enumerate(selected, 1):

        item["rank"] = rank

        item.setdefault(
            "selection_reason",
            "MODEL_SCORE"
        )

    return selected, len(ordered)

def get_market_opportunities():

    report = read_json(REPORT, None)

    # GLOBAL_MANAGER_INTEGRATION_V1
    if isinstance(report, dict):
        try:
            from market_global_runtime import select_report

            report = select_report()

        except Exception:
            pass


    if not report:

        return {
            "status": "NO_REPORT",
            "message": "Run refresh_market_scan first"
        }

    age = age_seconds(
        report.get("generated_at")
    )

    details = {
        row["isin"]: row
        for row in report.get("details", [])
        if row.get("isin")
    }

    rankings = {}

    for horizon, config in HORIZONS.items():

        groups = report.get(
            "rankings",
            {}
        ).get(horizon, {})

        top, total = select_top_ten(
            groups,
            details
        )

        rankings[horizon] = {
            **config,
            "eligible_ranked_candidates": total,
            "selected": len(top),
            "top10": top,
            "group_rankings": groups
        }

    return {
        "status": "OK",
        "provider": "MOFID",
        "mode": "MARKET_RESEARCH",
        "currency": report.get("currency", "IRR"),
        "risk_profile": report.get("risk_profile"),
        "generated_at": report.get("generated_at"),
        "run_id": report.get("run_id"),
        "age_minutes": (
            round(age / 60, 2)
            if age is not None
            else None
        ),
        "freshness": (
            "RECENT"
            if age is not None and age <= INTERVAL
            else "STALE"
        ),
        "coverage": {
            "market_rows": report.get("market_rows"),
            "deep_candidates": report.get("deep_candidates"),
            "analyzed": report.get("analyzed"),
            "skipped": report.get("skipped")
        },
        "rankings": rankings,
        "backtested": report.get("backtested", False),
        "limitations": report.get("limitations", []) + [
            "Liquidity-selected sample, not full-market analysis",
            "Scores across asset groups are not calibrated",
            "Score is not a probability of profit",
            "Funds have no fabricated fundamental scores",
            "At least one equity and one fund are included "
            "when both categories have eligible candidates",
            "Recent generation does not guarantee live quotes",
            "Research candidates, not automatic trade orders"
        ]
    }
