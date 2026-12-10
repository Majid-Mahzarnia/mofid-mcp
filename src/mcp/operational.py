import math
import time
from datetime import datetime

BUY_FEE = 0.005
SELL_FEE = 0.01
SLIPPAGE = 0.002


def valid_number(x):
    return (
        isinstance(x, (int, float))
        and not isinstance(x, bool)
        and math.isfinite(x)
    )


def age_seconds(value):
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            return None
        return time.time() - dt.timestamp()
    except Exception:
        return None


def analyze_portfolio(report):
    if (
        report.get("status") != "OK"
        or report.get("provider") != "MOFID"
        or report.get("currency") != "IRR"
        or report.get("mode") != "REAL_CACHED_REPORT"
    ):
        return {"status": "PORTFOLIO_UNAVAILABLE"}

    age = age_seconds(report.get("generated_at"))

    if age is None or not 0 <= age <= 3600:
        return {
            "status": "STALE_PORTFOLIO",
            "age_seconds": age
        }

    rows = report.get("portfolio")

    if not isinstance(rows, list):
        return {"status": "INVALID_PORTFOLIO"}

    holdings = []

    for row in rows:
        quantity = row.get("quantity")
        price = row.get("market_price")

        if not (
            valid_number(quantity)
            and valid_number(price)
            and quantity >= 0
            and price > 0
        ):
            return {
                "status": "INVALID_HOLDING_DATA"
            }

        if quantity == 0:
            continue

        holdings.append({
            "symbol": row.get("symbol"),
            "quantity": quantity,
            "price_irr": price,
            "market_value_irr": quantity * price,
            "average_price_irr": row.get(
                "average_price"
            ),
            "unrealized_profit_irr": row.get(
                "unrealized_profit"
            )
        })

    total = sum(
        x["market_value_irr"] for x in holdings
    )

    for row in holdings:
        row["weight_percent"] = (
            round(
                row["market_value_irr"]
                / total * 100, 4
            ) if total else 0
        )

        row["concentration_warning"] = (
            row["weight_percent"] > 25
        )

    holdings.sort(
        key=lambda x: x["market_value_irr"],
        reverse=True
    )

    return {
        "status": "OK",
        "currency": "IRR",
        "generated_at": report["generated_at"],
        "age_seconds": round(age, 2),
        "invested_market_value_irr": total,
        "available_cash_irr": None,
        "cash_verified": False,
        "holding_count": len(holdings),
        "largest_position_percent": (
            holdings[0]["weight_percent"]
            if holdings else 0
        ),
        "concentration_threshold_percent": 25,
        "holdings": holdings,
        "live_quote_verified": False,
        "trading_actions_available": False
    }


def position_size(
    capital_irr,
    available_cash_irr,
    entry_irr,
    stop_irr,
    target_irr,
    risk_percent=1.0,
    max_position_percent=20.0,
    existing_position_value_irr=0.0
):
    values = (
        capital_irr,
        available_cash_irr,
        entry_irr,
        stop_irr,
        target_irr,
        risk_percent,
        max_position_percent,
        existing_position_value_irr
    )

    if not all(valid_number(x) for x in values):
        return {"status": "INVALID_INPUT"}

    if not (
        capital_irr > 0
        and available_cash_irr >= 0
        and available_cash_irr <= capital_irr
        and 0 < stop_irr < entry_irr < target_irr
        and 0 < risk_percent <= 5
        and 0 < max_position_percent <= 100
        and existing_position_value_irr >= 0
    ):
        return {"status": "INVALID_LIMITS"}

    entry_cost = (
        entry_irr
        * (1 + BUY_FEE)
        * (1 + SLIPPAGE)
    )

    stop_net = (
        stop_irr
        * (1 - SELL_FEE)
        * (1 - SLIPPAGE)
    )

    target_net = (
        target_irr
        * (1 - SELL_FEE)
        * (1 - SLIPPAGE)
    )

    loss = entry_cost - stop_net
    reward = target_net - entry_cost

    if loss <= 0 or reward <= 0:
        return {
            "status": "INVALID_NET_REWARD"
        }

    risk_budget = (
        capital_irr * risk_percent / 100
    )

    position_budget = max(
        0,
        capital_irr
        * max_position_percent / 100
        - existing_position_value_irr
    )

    quantity = max(
        0,
        min(
            math.floor(risk_budget / loss),
            math.floor(
                available_cash_irr / entry_cost
            ),
            math.floor(
                position_budget / entry_cost
            )
        )
    )

    return {
        "status": (
            "CALCULATED"
            if quantity > 0
            else "NO_CAPACITY"
        ),
        "currency": "IRR",
        "quantity": quantity,
        "entry_irr": entry_irr,
        "stop_irr": stop_irr,
        "target_irr": target_irr,
        "estimated_total_cost_irr": round(
            quantity * entry_cost, 2
        ),
        "estimated_stop_loss_irr": round(
            quantity * loss, 2
        ),
        "estimated_target_profit_irr": round(
            quantity * reward, 2
        ),
        "net_risk_reward": round(
            reward / loss, 4
        ),
        "risk_budget_irr": risk_budget,
        "cost_model": {
            "buy_fee": BUY_FEE,
            "sell_fee": SELL_FEE,
            "slippage_per_side": SLIPPAGE
        },
        "execution_verified": False,
        "trade_recommendation": False,
        "stop_execution_guaranteed": False
    }


def strategy_status(snapshot):
    if not isinstance(snapshot, dict):
        return {
            "status": "SNAPSHOT_UNAVAILABLE"
        }

    age = age_seconds(
        snapshot.get("generated_at")
    )

    if age is None or not 0 <= age <= 360:
        return {
            "status": "STALE_SNAPSHOT"
        }

    quality = snapshot.get(
        "sections", {}
    ).get("quality", {})

    validation = quality.get(
        "temporal_validation"
    ) or {}

    if (
        quality.get("status") != "OK"
        or validation.get("report_stale") is not False
        or validation.get("status")
            != "COMPLETED_EXPLORATORY"
    ):
        return {
            "status": "VALIDATION_UNAVAILABLE",
            "production_strategy_approved": False
        }

    results = {}

    for horizon in (
        "short", "swing", "medium", "long"
    ):
        folds = validation.get(
            "results", {}
        ).get(horizon, {})

        summaries = []

        for fold in ("1", "2", "3"):
            base = folds.get(
                fold, {}
            ).get("ALL", {}).get(
                "costs", {}
            ).get("BASE_COST", {})

            summaries.append({
                "fold": fold,
                "trades": base.get("trades"),
                "mean_return_percent": base.get(
                    "mean_return_percent"
                ),
                "profit_factor": base.get(
                    "profit_factor"
                )
            })

        means = [
            x["mean_return_percent"]
            for x in summaries
        ]

        if (
            all(valid_number(x) for x in means)
            and all(x < 0 for x in means)
        ):
            classification = "REJECTED"

        elif (
            all(valid_number(x) for x in means)
            and all(x > 0 for x in means)
        ):
            classification = "POSITIVE_EXPLORATORY"

        elif any(x is None for x in means):
            classification = "INSUFFICIENT_SAMPLE"

        else:
            classification = "UNSTABLE"

        results[horizon] = {
            "classification": classification,
            "folds": summaries,
            "approved_for_trading": False
        }

    return {
        "status": "OK",
        "validation_level":
            "COMPLETED_EXPLORATORY",
        "strategies": results,
        "production_strategy_approved": False,
        "independent_holdout_verified": False
    }


def register_operational_tools(
    mcp, browser_request, load_snapshot, audited
):
    @mcp.tool()
    @audited
    def get_portfolio_analysis():
        """Analyze actual cached portfolio holdings."""
        return analyze_portfolio(
            browser_request("mofid_report")
        )

    @mcp.tool()
    @audited
    def get_portfolio_risk():
        """Return portfolio concentration metrics."""
        data = analyze_portfolio(
            browser_request("mofid_report")
        )

        if data.get("status") != "OK":
            return data

        return {
            "status": "OK",
            "largest_position_percent":
                data["largest_position_percent"],
            "concentrated_positions": [
                x for x in data["holdings"]
                if x["concentration_warning"]
            ],
            "portfolio_drawdown_verified": False,
            "cash_verified": False
        }

    @mcp.tool()
    @audited
    def get_position_size(
        capital_irr: float,
        available_cash_irr: float,
        entry_irr: float,
        stop_irr: float,
        target_irr: float,
        risk_percent: float = 1.0,
        max_position_percent: float = 20.0,
        existing_position_value_irr: float = 0
    ):
        """Calculate hypothetical position size in IRR.
        Does not recommend or place a trade."""
        return position_size(
            capital_irr,
            available_cash_irr,
            entry_irr,
            stop_irr,
            target_irr,
            risk_percent,
            max_position_percent,
            existing_position_value_irr
        )

    @mcp.tool()
    @audited
    def get_strategy_status():
        """Report historical evidence and model gates."""
        return strategy_status(load_snapshot())

    @mcp.tool()
    @audited
    def get_operational_status():
        """Report operational readiness separately
        from trading strategy approval."""
        data = load_snapshot()

        if data is None:
            return {
                "status": "SNAPSHOT_UNAVAILABLE"
            }

        age = age_seconds(
            data.get("generated_at")
        )

        healthy = (
            data.get("status") == "OK"
            and age is not None
            and 0 <= age <= 360
        )

        return {
            "status": "OK" if healthy else "PARTIAL",
            "data_services_ready": healthy,
            "portfolio_analysis_available": True,
            "position_sizing_available": True,
            "strategy_gate_available": True,
            "action_plan_available": True,
            "production_strategy_approved": False,
            "trading_actions_available": False
        }

    @mcp.tool()
    @audited
    def get_action_plan(
        available_cash_irr: float = 0,
        horizon: str = "medium",
        risk_percent: float = 1.0,
        total_risk_percent: float = 3.0,
        max_position_percent: float = 20.0,
        max_candidates: int = 5
    ):
        """Build a conditional portfolio decision plan.
        Cash must be supplied by the user.
        No orders are submitted or authorized.
        """
        from action_plan import build_action_plan

        return build_action_plan(
            report=browser_request("mofid_report"),
            market=browser_request("market_opportunities"),
            snapshot=load_snapshot(),
            available_cash_irr=available_cash_irr,
            horizon=horizon,
            risk_percent=risk_percent,
            total_risk_percent=total_risk_percent,
            max_position_percent=max_position_percent,
            max_candidates=max_candidates
        )
