import json
from collections import defaultdict
from decimal import Decimal
from datetime import datetime, timedelta, timezone

from monthly_performance import (
    money,
    calculate_realized
)

IRAN = timezone(timedelta(hours=3, minutes=30))

def calculate_same_day_scenario(report, date_key):
    trades = report["trades"]

    if not report["validation"]["balance_chain_verified"]:
        return {
            "status": "UNVERIFIED",
            "estimated_realized_profit": None
        }

    # Scenario only: same-day purchases precede sales.
    # This is not a verified execution sequence.
    ordered = sorted(
        trades,
        key=lambda t: (
            date_key(t["date"]),
            0 if t["side"] == "BUY" else 1
        )
    )

    result = calculate_realized(ordered)

    result["method"] = "SAME_DAY_BUY_FIRST_FIFO_SCENARIO"
    result["execution_order_verified"] = False
    result["opening_inventory_verified"] = False

    result["all_observed_sales_matched"] = (
        not result["unresolved_sales"]
        and result["matched_sales"] == report["sell_count"]
    )

    result["confirmed_realized_profit"] = None

    return result


def historical_hami(data, normalize, number, date_key):
    entries = []
    seen = set()
    review = []

    for row in data["transactions"]:
        p = row["payload"]

        title = normalize(p.get("عنوان"))
        desc = normalize(p.get("شرح"))
        text = title + " " + desc

        if "حامی" not in text:
            continue

        try:
            date = date_key(row["transaction_date"])
            credit = number(p["بستانکار"])
            debit = number(p["بدهکار"])
        except (ValueError, KeyError, TypeError):
            review.append({
                "transaction_key": row["transaction_key"],
                "reason": "INVALID_FINANCIAL_FIELDS"
            })
            continue

        if credit <= 0 or debit != 0 or "سود" not in text:
            review.append({
                "transaction_key": row["transaction_key"],
                "title": title,
                "description": desc,
                "reason": "HAMI_CLASSIFICATION_REQUIRED"
            })
            continue

        kind = "MONTHLY_CANDIDATE"

        if any(x in text for x in (
            "سالانه", "سالیانه", "مازاد"
        )):
            kind = "ANNUAL_OR_EXTRA"

        signature = (
            date, credit, debit, title, desc
        )

        if signature in seen:
            review.append({
                "transaction_key": row["transaction_key"],
                "reason": "POSSIBLE_DUPLICATE_HAMI_CREDIT"
            })
            continue

        seen.add(signature)

        entries.append({
            "posting_date": (
                f"{date[0]:04d}/{date[1]:02d}/{date[2]:02d}"
            ),
            "posting_year": date[0],
            "posting_month": date[1],
            "amount": money(credit),
            "classification": kind,
            "accrual_month_verified": False,
            "description": desc,
            "transaction_key": row["transaction_key"]
        })

    entries.sort(key=lambda x: x["posting_date"])

    monthly = defaultdict(int)
    annual = defaultdict(int)

    for entry in entries:
        key = entry["posting_date"][:7]
        amount = entry["amount"]["irr"]

        if entry["classification"] == "ANNUAL_OR_EXTRA":
            annual[key] += amount
        else:
            monthly[key] += amount

    return {
        "status": "OBSERVED_POSTINGS",
        "entries": entries,
        "monthly_credit_candidates": [
            {
                "posting_month": k,
                "amount": money(v)
            }
            for k, v in sorted(monthly.items())
        ],
        "annual_or_extra_credits": [
            {
                "posting_month": k,
                "amount": money(v)
            }
            for k, v in sorted(annual.items())
        ],
        "review_required": review,
        "history_complete": False,
        "accrual_month_verified": False
    }


def month_length(year, month, gregorian_to_jalali):
    if month <= 6:
        return 31

    if month <= 11:
        return 30

    # Determine Esfand length from the same calendar
    # converter used by the existing monthly engine.
    start = datetime(year + 622, 3, 17)

    for offset in range(8):
        d = start + timedelta(days=offset)

        if gregorian_to_jalali(
            d.year, d.month, d.day
        ) == (year + 1, 1, 1):
            previous = d - timedelta(days=1)

            j = gregorian_to_jalali(
                previous.year,
                previous.month,
                previous.day
            )

            if j[:2] == (year, 12):
                return j[2]

    return None


def full_month_cash_scenario(
    report,
    date_key,
    gregorian_to_jalali
):
    result = {
        "status": "UNAVAILABLE",
        "full_month_verified": False,
        "average_daily_cash": None,
        "estimated_hami_profit": None
    }

    if not report["validation"]["balance_chain_verified"]:
        return result

    opening = report.get("observed_opening_cash")
    closing = report.get("observed_closing_cash")

    if opening is None or closing is None:
        return result

    year = report["year"]
    month = report["month"]

    length = month_length(
        year, month, gregorian_to_jalali
    )

    if length is None:
        return result

    changes = {
        date_key(r["date"])[2]: r["closing_cash_irr"]
        for r in report["validation"]["daily_balance_audit"]
    }

    if not changes:
        return result

    if min(changes) < 1 or max(changes) > length:
        return result

    first = min(changes)
    last = max(changes)

    balance = opening["irr"]
    daily = []

    for day in range(1, length + 1):
        if day in changes:
            balance = changes[day]
            basis = "TRANSACTION_DAY_CLOSING"
        elif day < first:
            basis = "ASSUMED_OPENING_CARRY_BACK"
        elif day > last:
            basis = "ASSUMED_CLOSING_CARRY_FORWARD"
        else:
            basis = "INTERPOLATED_NO_TRANSACTION"

        daily.append({
            "day": day,
            "cash": money(balance),
            "basis": basis
        })

    total = sum(r["cash"]["irr"] for r in daily)

    eligible = sum(
        max(0, r["cash"]["irr"]) for r in daily
    )

    now = datetime.now(IRAN)

    today = gregorian_to_jalali(
        now.year, now.month, now.day
    )

    elapsed = (
        today[2] if today[:2] == (year, month)
        else length if today[:2] > (year, month)
        else 0
    )

    elapsed_sum = sum(
        max(0, r["cash"]["irr"])
        for r in daily[:elapsed]
    )

    scenarios = []

    for rate in (28, 30, 32):
        annual_rate = Decimal(rate) / Decimal(100)

        scenarios.append({
            "annual_rate_percent": rate,
            "full_month_profit": money(
                Decimal(eligible)
                * annual_rate
                / Decimal(365)
            ),
            "elapsed_days_profit": money(
                Decimal(elapsed_sum)
                * annual_rate
                / Decimal(365)
            )
        })

    result.update({
        "status": "SCENARIO_ESTIMATE",
        "month_days": length,
        "elapsed_calendar_days": elapsed,
        "first_transaction_day": first,
        "last_transaction_day": last,
        "average_daily_cash": money(
            Decimal(total) / Decimal(length)
        ),
        "estimated_hami_profit": scenarios[1][
            "full_month_profit"
        ],
        "hami_rate_scenarios": scenarios,
        "daily_balances": daily,
        "assumptions": [
            "NO_UNOBSERVED_CASH_MOVEMENTS",
            "OPENING_CASH_EXTENDED_TO_FIRST_DAY",
            "CLOSING_CASH_EXTENDED_TO_LAST_DAY",
            "ALL_POSITIVE_CASH_ELIGIBLE",
            "ANNUAL_RATE_NOT_VERIFIED",
            "365_DAY_BASIS_NOT_VERIFIED"
        ]
    })

    return result


def complete_report(
    report,
    snapshot,
    normalize,
    number,
    date_key,
    gregorian_to_jalali
):
    if report.get("status") != "PARTIAL":
        return report

    with snapshot.open(encoding="utf-8") as f:
        data = json.load(f)

    report["version"] = "1.5"

    if data["generated_at"] != report["generated_at"]:
        report["validation"]["warnings"].append(
            "SNAPSHOT_CHANGED_DURING_REPORT"
        )
        return report

    realized = calculate_same_day_scenario(
        report, date_key
    )

    cash = full_month_cash_scenario(
        report,
        date_key,
        gregorian_to_jalali
    )

    hami = historical_hami(
        data, normalize, number, date_key
    )

    report["realized_same_day_scenario"] = realized
    report["full_month_cash_scenario"] = cash
    report["hami_history"] = hami

    estimated_realized = realized.get(
        "estimated_realized_profit"
    )

    estimated_hami = cash.get(
        "estimated_hami_profit"
    )

    closing = report.get("closing_portfolio") or {}

    unrealized = closing.get(
        "reported_unrealized_profit"
    )

    all_matched = realized.get(
        "all_observed_sales_matched", False
    )

    report["monthly_profit_scenario"] = {
        "status": "SCENARIO_ONLY",
        "realized_profit_estimate": estimated_realized,
        "closing_unrealized_profit": unrealized,
        "hami_profit_estimate": estimated_hami,
        "combined_profit_scenario": None,
        "combined_return_scenario_percent": None,
        "confirmed_monthly_profit": None,
        "confirmed_monthly_return_percent": None,
        "assumptions": [
            "ZERO_OPENING_PORTFOLIO",
            "SAME_DAY_BUYS_BEFORE_SELLS",
            "NO_UNOBSERVED_TRANSACTIONS",
            "CLOSING_UNREALIZED_PROFIT_ATTRIBUTED_TO_MONTH",
            "HAMI_30_PERCENT_ANNUAL_SCENARIO"
        ]
    }

    scenario = report["monthly_profit_scenario"]

    opening_cash = report.get(
        "observed_opening_cash"
    )

    if (
        all_matched
        and estimated_realized is not None
        and estimated_hami is not None
        and unrealized is not None
        and opening_cash is not None
        and opening_cash["irr"] > 0
        and not report["unclassified_transactions"]
        and report["deposits_observed"]["irr"] == 0
        and report["withdrawals_observed"]["irr"] == 0
        and report["opening_portfolio"] is None
        and report["hami_monthly_credits_posted"] is None
        and report["hami_annual_credits_posted"] is None
        and report["dividend_credits_observed"]["irr"] == 0
    ):
        total = (
            estimated_realized["irr"]
            + estimated_hami["irr"]
            + unrealized["irr"]
        )

        scenario["combined_profit_scenario"] = money(total)

        scenario["combined_return_scenario_percent"] = round(
            total / opening_cash["irr"] * 100,
            4
        )

    report["validation"]["warnings"].extend([
        "SAME_DAY_EXECUTION_SEQUENCE_ASSUMED",
        "FULL_MONTH_CASH_IS_SCENARIO_ONLY",
        "HAMI_HISTORICAL_POSTINGS_NOT_ACCRUAL_PROOF",
        "COMBINED_PROFIT_NOT_CONFIRMED"
    ])

    return report
