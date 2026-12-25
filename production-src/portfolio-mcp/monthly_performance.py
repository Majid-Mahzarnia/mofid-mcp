from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

IRAN = timezone(timedelta(hours=3, minutes=30))

# Scenario assumption, not a confirmed broker rate.
HAMI_ANNUAL_RATE = Decimal("0.30")

def money(value):
    if value is None:
        return None

    value = int(
        Decimal(value).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )

    return {
        "irr": value,
        "toman": value / 10
    }

def calculate_realized(trades):
    inventory = defaultdict(deque)
    results = defaultdict(lambda: Decimal(0))
    unresolved = []
    matched_sales = 0

    for trade in trades:
        symbol = trade["symbol"]
        qty = trade["quantity"]
        amount = Decimal(trade["amount"]["irr"])

        if not qty or qty <= 0:
            unresolved.append({
                "symbol": symbol,
                "reason": "INVALID_QUANTITY"
            })
            continue

        qty = Decimal(qty)

        if trade["side"] == "BUY":
            inventory[symbol].append({
                "quantity": qty,
                "unit_cost": amount / qty
            })
            continue

        available = sum(
            lot["quantity"] for lot in inventory[symbol]
        )

        if available < qty:
            unresolved.append({
                "symbol": symbol,
                "reason": "OPENING_COST_BASIS_UNAVAILABLE",
                "quantity": int(qty),
                "available_monthly_quantity": int(available)
            })

            # Prevent reuse of lots after an unresolved sale.
            inventory[symbol].clear()
            continue

        remaining = qty
        cost = Decimal(0)

        while remaining:
            lot = inventory[symbol][0]
            take = min(remaining, lot["quantity"])

            cost += take * lot["unit_cost"]
            lot["quantity"] -= take
            remaining -= take

            if lot["quantity"] == 0:
                inventory[symbol].popleft()

        results[symbol] += amount - cost
        matched_sales += 1

    return {
        "method": "MONTHLY_FIFO_SCENARIO",
        "status": "ESTIMATED",
        "matched_sales": matched_sales,
        "unresolved_sales": unresolved,
        "estimated_realized_profit": (
            money(sum(results.values()))
            if matched_sales else None
        ),
        "symbols": [
            {
                "symbol": symbol,
                "estimated_realized_profit": money(value)
            }
            for symbol, value in sorted(results.items())
        ],
        "opening_inventory_verified": False,
        "confirmed_realized_profit": None
    }

def calculate_daily_cash(report, date_key):
    audit = report["validation"]["daily_balance_audit"]

    if not report["validation"]["balance_chain_verified"]:
        return {
            "status": "UNVERIFIED",
            "average_daily_cash": None,
            "daily_balances": []
        }

    if not audit or report["observed_opening_cash"] is None:
        return {
            "status": "UNAVAILABLE",
            "average_daily_cash": None,
            "daily_balances": []
        }

    opening = report["observed_opening_cash"]["irr"]

    changes = {
        date_key(row["date"])[2]: row["closing_cash_irr"]
        for row in audit
    }

    first_day = min(changes)
    last_day = max(changes)
    balance = opening
    daily = []

    # Use only the observed interval.
    # Do not silently extend balances to month boundaries.
    for day in range(first_day, last_day + 1):
        if day in changes:
            balance = changes[day]

        daily.append({
            "day": day,
            "closing_cash": money(balance),
            "transaction_observed": day in changes
        })

    total = sum(
        row["closing_cash"]["irr"] for row in daily
    )

    average = Decimal(total) / Decimal(len(daily))

    return {
        "status": "OBSERVED_INTERVAL_ESTIMATE",
        "first_day": first_day,
        "last_day": last_day,
        "days": len(daily),
        "average_daily_cash": money(average),
        "daily_balance_sum_irr": total,
        "daily_balances": daily,
        "full_month_verified": False
    }

def calculate_hami(report, daily_cash):
    result = {
        "status": "UNCONFIRMED",
        "annual_rate_assumption_percent": 30,
        "day_basis_assumption": 365,
        "posted_monthly_credits":
            report["hami_monthly_credits_posted"],
        "posted_annual_credits":
            report["hami_annual_credits_posted"],
        "confirmed_accrued_profit": None,
        "estimated_observed_interval_profit": None,
        "estimated_full_month_profit": None,
        "assumptions": [
            "ALL_POSITIVE_CASH_ELIGIBLE",
            "SIMPLE_DAILY_ACCRUAL",
            "RATE_NOT_VERIFIED_WITH_BROKER",
            "POSTING_MONTH_NOT_NECESSARILY_ACCRUAL_MONTH"
        ]
    }

    daily = daily_cash.get("daily_balances", [])

    if not daily:
        return result

    eligible_sum = sum(
        max(0, row["closing_cash"]["irr"])
        for row in daily
    )

    estimated = (
        Decimal(eligible_sum)
        * HAMI_ANNUAL_RATE
        / Decimal(365)
    )

    result["estimated_observed_interval_profit"] = money(
        estimated
    )

    result["observed_days"] = len(daily)
    result["status"] = "SCENARIO_ESTIMATE"

    return result

def enrich_report(report, date_key):
    if report.get("status") != "PARTIAL":
        return report

    realized = calculate_realized(report["trades"])
    daily_cash = calculate_daily_cash(report, date_key)
    hami = calculate_hami(report, daily_cash)

    report["version"] = "1.4"
    report["realized_profit_analysis"] = realized
    report["cash_daily_analysis"] = daily_cash
    report["hami_analysis"] = hami

    report["estimated_realized_profit"] = (
        realized["estimated_realized_profit"]
    )

    report["average_daily_cash_observed_interval"] = (
        daily_cash["average_daily_cash"]
    )

    report["hami_estimated_observed_interval_profit"] = (
        hami["estimated_observed_interval_profit"]
    )

    # Do not label incomplete observations as monthly profit.
    report["realized_profit"] = None
    report["average_daily_cash"] = None
    report["hami_estimated_profit"] = None
    report["monthly_total_profit"] = None
    report["monthly_return_percent"] = None

    closing = report.get("closing_portfolio")
    opening = report.get("opening_portfolio")

    unrealized = (
        closing.get("reported_unrealized_profit")
        if closing else None
    )

    report["performance_analysis"] = {
        "status": "PARTIAL",
        "closing_reported_unrealized_profit": unrealized,
        "opening_portfolio_available": opening is not None,
        "estimated_realized_profit":
            realized["estimated_realized_profit"],
        "confirmed_monthly_total_profit": None,
        "confirmed_monthly_return_percent": None,
        "reason": "MONTH_BOUNDARIES_AND_COST_BASIS_UNVERIFIED"
    }

    cash = report.get("observed_closing_cash")

    report["capital_summary"] = {
        "cash_observed": cash,
        "portfolio_market_value": (
            closing.get("market_value") if closing else None
        ),
        "portfolio_net_sale_value": (
            closing.get("net_sale_value") if closing else None
        ),
        "indicative_total_market_assets": None,
        "indicative_total_liquidation_assets": None,
        "cash_and_portfolio_same_timestamp_verified": False
    }

    if cash and closing:
        for source, dest in (
            ("market_value", "indicative_total_market_assets"),
            ("net_sale_value", "indicative_total_liquidation_assets")
        ):
            value = closing.get(source)

            if value is not None:
                report["capital_summary"][dest] = money(
                    Decimal(str(cash["irr"]))
                    + Decimal(str(value["irr"]))
                )

    report["validation"]["warnings"].extend([
        "MONTHLY_FIFO_IS_ESTIMATE_NOT_CONFIRMED_COST_BASIS",
        "DAILY_CASH_LIMITED_TO_OBSERVED_INTERVAL",
        "HAMI_RATE_IS_SCENARIO_ASSUMPTION",
        "ASSET_TOTALS_MAY_USE_DIFFERENT_OBSERVATION_TIMES"
    ])

    return report
