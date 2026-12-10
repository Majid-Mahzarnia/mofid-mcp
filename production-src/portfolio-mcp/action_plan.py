import math
import unicodedata
from datetime import datetime, timezone, timedelta

from operational import (
    analyze_portfolio,
    position_size,
    strategy_status,
    age_seconds,
    valid_number,
)


def symbol_key(value):
    value = unicodedata.normalize(
        "NFKC", str(value or "")
    )

    return (
        value.replace("\u064a", "\u06cc")
        .replace("\u0643", "\u06a9")
        .replace("\u200c", "")
        .replace(" ", "")
        .strip()
    )


def fresh(value, maximum_age):
    age = age_seconds(value)
    return (
        age is not None
        and 0 <= age <= maximum_age
    )


def trade_date_recent(value):
    try:
        iran = timezone(timedelta(hours=3, minutes=30))

        now = datetime.now(iran).date()

        dt = datetime.fromisoformat(
            str(value).replace("Z", "+00:00")
        )

        if dt.tzinfo is not None:
            dt = dt.astimezone(iran)

        delta = (now - dt.date()).days

        return 0 <= delta <= 4

    except Exception:
        return False



# OPERATIONAL_TRADE_LEVEL_RESOLVER_V2

def resolve_trade_levels(row, snapshot, horizon):

    records = snapshot.get(
        "operational_trade_levels", {}
    )

    if not isinstance(records, dict):
        return None, "TRADE_LEVEL_INDEX_UNAVAILABLE"

    records = records.get(row.get("isin"), {})

    if not isinstance(records, dict):
        return None, "TRADE_LEVEL_INDEX_INVALID"

    record = records.get(horizon)

    if not isinstance(record, dict):
        return None, "TRADE_LEVEL_RECORD_MISSING"

    if (
        not row.get("source_run_id")
        or record.get("run_id")
        != row.get("source_run_id")
    ):
        return None, "TRADE_LEVEL_RUN_MISMATCH"

    if not fresh(
        record.get("observed_at"), 86400
    ):
        return None, "TRADE_LEVEL_OBSERVATION_STALE"

    if not trade_date_recent(
        record.get("trade_date")
    ):
        return None, "TRADE_LEVEL_DATE_STALE"

    if str(record.get("trade_date"))[:10] != str(
        row.get("last_trade_date")
    )[:10]:
        return None, "TRADE_LEVEL_DATE_MISMATCH"

    levels = record.get("levels")

    if not isinstance(levels, dict):
        return None, "TRADE_LEVEL_PAYLOAD_INVALID"

    status = levels.get("status")

    if status not in (
        "RESEARCH_SETUP",
        "WAIT_FOR_ENTRY_ZONE"
    ):
        return None, (
            "SETUP_" + str(status or "UNKNOWN")
        )

    if str(levels.get("candle_date"))[:10] != str(
        row.get("last_trade_date")
    )[:10]:
        return None, "CANDLE_DATE_MISMATCH"

    reference_price = levels.get(
        "market_price_irr"
    )

    ranking_price = row.get("price_irr")

    if not all(
        valid_number(x) and x > 0
        for x in (
            reference_price,
            ranking_price
        )
    ):
        return None, "TRADE_LEVEL_PRICE_UNVERIFIED"

    # This is a consistency check, not a live quote check.
    # Ranking close and last traded price may differ.
    if abs(
        ranking_price / reference_price - 1
    ) > 0.03:
        return None, "TRADE_LEVEL_PRICE_MISMATCH"

    return levels, None


def build_action_plan(
    report,
    market,
    snapshot,
    available_cash_irr=0,
    horizon="medium",
    risk_percent=1.0,
    total_risk_percent=3.0,
    max_position_percent=20.0,
    max_candidates=5
):
    base = {
        "currency": "IRR",
        "execution_enabled": False,
        "production_strategy_approved": False,
        "automatic_order_submission": False,
        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(),
    }

    def blocked(reason):
        return {
            **base,
            "status": reason,
            "new_entry_authorized": False,
            "orders": [],
        }

    if horizon not in (
        "short", "swing", "medium", "long"
    ):
        return blocked("INVALID_HORIZON")

    if not all(valid_number(x) for x in (
        available_cash_irr,
        risk_percent,
        total_risk_percent,
        max_position_percent,
        max_candidates
    )):
        return blocked("INVALID_INPUT")

    if not (
        available_cash_irr >= 0
        and 0 < risk_percent <= 2
        and risk_percent <= total_risk_percent <= 5
        and 0 < max_position_percent <= 25
        and int(max_candidates) == max_candidates
        and 1 <= max_candidates <= 10
    ):
        return blocked("INVALID_RISK_LIMITS")

    portfolio = analyze_portfolio(report)

    if portfolio.get("status") != "OK":
        return blocked(
            portfolio.get(
                "status", "PORTFOLIO_UNAVAILABLE"
            )
        )

    if (
        not isinstance(snapshot, dict)
        or snapshot.get("status") != "OK"
        or not fresh(
            snapshot.get("generated_at"), 360
        )
    ):
        return blocked("DATA_SERVICES_NOT_READY")

    strategy = strategy_status(snapshot)

    if strategy.get("status") != "OK":
        return blocked("STRATEGY_EVIDENCE_UNAVAILABLE")

    evidence = strategy.get(
        "strategies", {}
    ).get(horizon, {})

    classification = evidence.get(
        "classification", "UNKNOWN"
    )

    holdings = portfolio["holdings"]

    invested = portfolio[
        "invested_market_value_irr"
    ]

    capital = invested + available_cash_irr

    held = {}

    for row in holdings:
        key = symbol_key(row["symbol"])

        if not key:
            return blocked("INVALID_HOLDING_IDENTITY")

        held[key] = (
            held.get(key, 0)
            + row["market_value_irr"]
        )

    holding_review = []

    for row in holdings:

        key = symbol_key(row["symbol"])

        weight = (
            held[key] / capital * 100
            if capital else 0
        )

        holding_review.append({
            **row,
            "portfolio_weight_percent": round(
                weight, 4
            ),
            "action": "REVIEW",
            "reason": (
                "POSITION_CONCENTRATION"
                if weight > max_position_percent
                else "CURRENT_HOLDING_REVIEW"
            ),
            "sell_order_authorized": False,
            "reason_sell_not_automated": (
                "Holding-specific exit evidence "
                "and executable quote not verified"
            ),
        })

    result = {
        **base,
        "status": "OK",
        "decision_mode": (
            "CONDITIONAL_DECISION_SUPPORT"
        ),
        "horizon": horizon,
        "strategy_classification": classification,
        "strategy_approved_for_trading": False,
        "new_entry_authorized": False,
        "portfolio_value_irr": invested,
        "user_supplied_cash_irr": available_cash_irr,
        "cash_verified_by_broker": False,
        "estimated_capital_irr": capital,
        "holdings": holding_review,
        "orders": [],
        "candidates": [],
        "skipped": [],
    }

    if classification != "POSITIVE_EXPLORATORY":
        result["status"] = "STRATEGY_GATE_BLOCKED"
        return result

    if (
        not isinstance(market, dict)
        or market.get("status") != "OK"
        or market.get("provider") != "MOFID"
        or market.get("currency") != "IRR"
        or not fresh(
            market.get("generated_at"), 900
        )
    ):
        result["status"] = "MARKET_REPORT_UNAVAILABLE"
        return result

    rankings = market.get(
        "rankings", {}
    ).get(horizon, {})

    rows = rankings.get("top10", [])

    if not isinstance(rows, list):
        result["status"] = "INVALID_RANKING"
        return result

    initial_risk_budget = (
        capital * total_risk_percent / 100
    )

    remaining_risk = initial_risk_budget
    remaining_cash = available_cash_irr

    used_symbols = set()
    used_isins = set()
    selected = 0

    minimum_rr = {
        "short": 1.5,
        "swing": 2.0,
        "medium": 2.0,
        "long": 2.5
    }[horizon]

    def skip(row, reason):
        result["skipped"].append({
            "symbol": row.get("symbol"),
            "isin": row.get("isin"),
            "reason": reason
        })

    for row in rows:

        if not isinstance(row, dict):
            continue

        key = symbol_key(row.get("symbol"))
        isin = row.get("isin")

        if not key or not isin:
            skip(row, "INVALID_IDENTITY")
            continue

        if (
            key in used_symbols
            or isin in used_isins
        ):
            continue

        if row.get("status") != "RESEARCH_CANDIDATE":
            skip(row, "RANKING_NOT_ELIGIBLE")
            continue

        if not fresh(
            row.get("analysis_generated_at"),
            86400
        ):
            skip(row, "SYMBOL_ANALYSIS_STALE")
            continue

        if not trade_date_recent(
            row.get("last_trade_date")
        ):
            skip(row, "TRADE_DATE_UNVERIFIED")
            continue

        if row.get("group") != "EQUITY":
            skip(row, "ASSET_SPECIFIC_GATE_REQUIRED")
            continue

        levels, level_error = resolve_trade_levels(
            row, snapshot, horizon
        )

        if level_error is not None:
            skip(row, level_error)
            continue

        if not isinstance(levels, dict):
            skip(row, "INVALID_TRADE_LEVELS")
            continue

        if levels.get("status") not in (
            "RESEARCH_SETUP",
            "WAIT_FOR_ENTRY_ZONE"
        ):
            skip(row, "NO_ELIGIBLE_SETUP")
            continue

        low = levels.get("entry_low_irr")
        high = levels.get("entry_high_irr")
        stop = levels.get("stop_loss_irr")
        target = levels.get("target_1_irr")

        if not all(valid_number(x) for x in (
            low, high, stop, target
        )):
            skip(row, "INVALID_PRICE_LEVELS")
            continue

        if not 0 < stop < low <= high < target:
            skip(row, "INVALID_LEVEL_GEOMETRY")
            continue

        entry_cost = high * 1.005 * 1.002
        stop_net = stop * 0.99 * 0.998
        target_net = target * 0.99 * 0.998

        loss_per_share = entry_cost - stop_net
        reward_per_share = target_net - entry_cost

        if loss_per_share <= 0 or reward_per_share <= 0:
            skip(row, "INVALID_NET_REWARD")
            continue

        rr = reward_per_share / loss_per_share

        maximum_risk = levels.get(
            "maximum_risk_percent"
        )

        required_rr = levels.get(
            "minimum_required_rr"
        )

        if not (
            valid_number(maximum_risk)
            and maximum_risk > 0
            and valid_number(required_rr)
            and required_rr > 0
        ):
            skip(row, "MISSING_SETUP_RISK_LIMITS")
            continue

        net_risk_percent = (
            loss_per_share / entry_cost * 100
        )

        if net_risk_percent > min(
            maximum_risk,
            {
                "short": 5,
                "swing": 8,
                "medium": 12,
                "long": 18
            }[horizon]
        ):
            skip(row, "NET_RISK_TOO_HIGH")
            continue

        if rr < max(
            minimum_rr, required_rr
        ):
            skip(row, "NET_RISK_REWARD_TOO_LOW")
            continue

        if selected >= max_candidates:
            skip(row, "CANDIDATE_LIMIT")
            continue

        existing_value = held.get(key, 0)

        size = {
            "quantity": 0,
            "estimated_total_cost_irr": 0,
            "estimated_stop_loss_irr": 0,
            "status": "NO_CAPACITY"
        }

        if capital > 0 and remaining_risk > 0:

            allowed_risk_percent = min(
                risk_percent,
                remaining_risk / capital * 100
            )

            size = position_size(
                capital_irr=capital,
                available_cash_irr=remaining_cash,
                entry_irr=high,
                stop_irr=stop,
                target_irr=target,
                risk_percent=allowed_risk_percent,
                max_position_percent=max_position_percent,
                existing_position_value_irr=existing_value
            )

        quantity = size.get("quantity", 0)

        if not valid_number(quantity) or quantity < 0:
            skip(row, "INVALID_POSITION_SIZE")
            continue

        cost = quantity * entry_cost
        risk = quantity * loss_per_share

        if (
            cost > remaining_cash + 0.000001
            or risk > remaining_risk + 0.000001
        ):
            skip(row, "PORTFOLIO_BUDGET_EXCEEDED")
            continue

        result["candidates"].append({
            "symbol": row.get("symbol"),
            "isin": isin,
            "asset_group": row.get("group"),
            "score": row.get("score"),
            "action": "WAIT",
            "decision": "CONDITIONAL_ENTRY_REVIEW",
            "entry_low_irr": low,
            "entry_high_irr": high,
            "stop_loss_irr": stop,
            "target_1_irr": target,
            "target_2_irr": levels.get(
                "target_2_irr"
            ),
            "net_risk_reward": round(rr, 4),
            "hypothetical_quantity": quantity,
            "estimated_cost_irr": round(cost, 2),
            "estimated_stop_loss_irr": round(risk, 2),
            "sizing_status": size.get("status"),
            "analysis_generated_at": row.get(
                "analysis_generated_at"
            ),
            "last_trade_date": row.get(
                "last_trade_date"
            ),
            "conditions": [
                "Verify current executable price",
                "Verify current market liquidity",
                "Verify broker cash and open orders",
                "Verify current fees and position limits",
                "Confirm entry is within entry zone",
                "Review strategy uncertainty"
            ],
            "execution_verified": False,
            "order_authorized": False,
        })

        remaining_cash = max(
            0, remaining_cash - cost
        )

        remaining_risk = max(
            0, remaining_risk - risk
        )

        used_symbols.add(key)
        used_isins.add(isin)

        selected += 1

    result["budget"] = {
        "initial_cash_irr": available_cash_irr,
        "remaining_cash_irr": round(
            remaining_cash, 2
        ),
        "hypothetical_allocated_cash_irr": round(
            available_cash_irr - remaining_cash, 2
        ),
        "initial_risk_budget_irr": round(
            initial_risk_budget, 2
        ),
        "remaining_risk_budget_irr": round(
            remaining_risk, 2
        ),
        "hypothetical_additional_stop_risk_irr": round(
            initial_risk_budget - remaining_risk, 2
        ),
        "existing_portfolio_risk_verified": False,
        "risk_budget_applies_to_new_positions_only": True
    }

    result["candidate_count"] = len(
        result["candidates"]
    )

    result["status"] = (
        "CONDITIONAL_PLAN_READY"
        if result["candidates"]
        else "NO_ELIGIBLE_CANDIDATES"
    )

    return result
