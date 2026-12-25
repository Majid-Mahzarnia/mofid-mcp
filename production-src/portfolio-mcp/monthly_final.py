import json
import re
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from monthly_performance import money

EVIDENCE = Path(
    "/var/lib/portfolio-monthly/evidence.json"
)

MONTHS = {
    "فروردین": 1,
    "اردیبهشت": 2,
    "خرداد": 3,
    "تیر": 4,
    "مرداد": 5,
    "شهریور": 6,
    "مهر": 7,
    "آبان": 8,
    "آذر": 9,
    "دی": 10,
    "بهمن": 11,
    "اسفند": 12
}

def symbol_key(value, normalize):
    return re.sub(
        r"1$",
        "",
        normalize(value).strip()
    )

def order_evidence(report, data, normalize,
                   number, date_key):

    target = (report["year"], report["month"])

    executed = defaultdict(int)
    ledger = defaultdict(int)
    evidence = []
    invalid = []

    for row in data["orders"]:
        try:
            date = date_key(row["order_date"])

            if date[:2] != target:
                continue

            p = row["payload_json"]

            qty = number(p["حجم انجام شده"])

            if qty == 0:
                continue

            if qty < 0:
                raise ValueError("Negative quantity")

            side_text = normalize(p["سمت"])

            if side_text == "خرید":
                side = "BUY"
            elif side_text == "فروش":
                side = "SELL"
            else:
                raise ValueError("Unknown side")

            symbol = symbol_key(
                row["symbol"], normalize
            )

            key = (date, symbol, side)

            executed[key] += qty

            evidence.append({
                "date": date,
                "symbol": symbol,
                "side": side,
                "executed_quantity": qty,
                "order_time": p.get("تاریخ"),
                "status": row["status"],
                "order_id": row["order_id"]
            })

        except (ValueError, KeyError, TypeError):
            invalid.append(row["order_id"])

    invalid_trades = []
    for index, trade in enumerate(report["trades"]):
        qty = trade.get("quantity")
        if type(qty) is not int or qty <= 0:
            invalid_trades.append(index)
            continue
        key = (
            date_key(trade["date"]),
            symbol_key(trade["symbol"], normalize),
            trade["side"]
        )

        ledger[key] += qty

    differences = []

    for key in sorted(set(executed) | set(ledger)):
        if executed[key] != ledger[key]:
            differences.append({
                "date": key[0],
                "symbol": key[1],
                "side": key[2],
                "executed_quantity": executed[key],
                "ledger_quantity": None if invalid_trades else ledger[key]
            })

    return {
        "status": (
            "QUANTITIES_MATCH"
            if not differences and not invalid and not invalid_trades and ledger
            else "REVIEW_REQUIRED"
        ),
        "executed_orders": len(evidence),
        "matched_groups": sum(
            1 for key in ledger
            if not invalid_trades and ledger[key] == executed[key]
        ),
        "differences": differences,
        "invalid_orders": invalid,
        "invalid_trade_indices": invalid_trades,
        "ledger_complete": not invalid_trades,
        "order_evidence": evidence,
        "exact_fill_times_verified": False,
        "order_history_complete": False
    }

def hami_evidence(data, normalize, number, date_key):

    monthly = defaultdict(list)
    annual = []
    unresolved = []
    seen = set()

    for row in data["transactions"]:
        p = row["payload_json"]

        text = normalize(p.get("شرح"))

        if "حامی" not in text or "سود" not in text:
            continue

        try:
            credit = number(p["بستانکار"])
            debit = number(p["بدهکار"])

            if credit <= 0 or debit != 0:
                raise ValueError("Unexpected credit")

            posting = date_key(row["transaction_date"])

            signature = (
                posting, text, credit
            )

            if signature in seen:
                unresolved.append({
                    "reason": "POSSIBLE_DUPLICATE",
                    "transaction_key": row["transaction_key"]
                })
                continue

            seen.add(signature)

            entry = {
                "posting_date": posting,
                "amount": money(credit),
                "description": text,
                "source_file": row["source_file"]
            }

            if any(x in text for x in (
                "سالانه", "سالیانه", "مازاد"
            )):
                entry["period_dates"] = re.findall(
                    r"\d{4}/\d{1,2}/\d{1,2}",
                    text
                )

                annual.append(entry)
                continue

            matches = []

            for name, month in MONTHS.items():
                pattern = (
                    r"(?<!\w)" + re.escape(name)
                    + r"\s+(1[34]\d{2})(?!\d)"
                )

                for match in re.finditer(pattern, text):
                    matches.append((
                        int(match.group(1)),
                        month
                    ))

            if len(set(matches)) != 1:
                unresolved.append({
                    "reason": "ACCRUAL_PERIOD_UNRESOLVED",
                    "entry": entry
                })
                continue

            period = matches[0]

            entry["accrual_year"] = period[0]
            entry["accrual_month"] = period[1]
            entry["accrual_period_verified_from_description"] = True

            monthly[period].append(entry)

        except (ValueError, KeyError, TypeError):
            unresolved.append({
                "reason": "INVALID_SOURCE_RECORD",
                "transaction_key": row["transaction_key"]
            })

    result = []

    for period, entries in sorted(monthly.items()):
        total = sum(
            e["amount"]["irr"] for e in entries
        )

        result.append({
            "year": period[0],
            "month": period[1],
            "amount": money(total),
            "entries": entries
        })

    return {
        "monthly": result,
        "annual_extra": annual,
        "unresolved": unresolved,
        "history_complete": False
    }

def implied_rate(report, history, data,
                 normalize, number, date_key):

    year = report["year"]
    month = report["month"]

    prev = (
        (year, month - 1)
        if month > 1
        else (year - 1, 12)
    )

    before = (
        (prev[0], prev[1] - 1)
        if prev[1] > 1
        else (prev[0] - 1, 12)
    )

    if prev[1] == 12:
        return None

    length = 31 if prev[1] <= 6 else 30

    previous_credit = next(
        (
            e for e in history["monthly"]
            if (e["year"], e["month"]) == prev
        ),
        None
    )

    if not previous_credit:
        return None

    opening_candidates = []

    for row in data["transactions"]:
        date = date_key(row["transaction_date"])
        p = row["payload_json"]

        if date[:2] != before:
            continue

        desc = normalize(p.get("شرح"))

        if "حامی" not in desc or "سود" not in desc:
            continue

        if any(x in desc for x in (
            "سالانه", "سالیانه", "مازاد"
        )):
            continue

        opening_candidates.append((
            date,
            number(p["مانده"])
        ))

    if not opening_candidates:
        return None

    latest_date = max(
        d for d, _ in opening_candidates
    )

    balances = {
        b for d, b in opening_candidates
        if d == latest_date
    }

    if len(balances) != 1:
        return None

    opening = balances.pop()

    if opening <= 0:
        return None

    # Reconstruct prior-month cash from ledger.
    # Exclude only the monthly Hami credit from
    # its posting day's interest-bearing balance.
    changes = defaultdict(int)
    seen = set()

    for row in data["transactions"]:
        date = date_key(row["transaction_date"])

        if date[:2] != prev:
            continue

        p = row["payload_json"]

        desc = normalize(p.get("شرح"))
        title = normalize(p.get("عنوان"))

        debit = number(p["بدهکار"])
        credit = number(p["بستانکار"])

        if title == "مانده":
            continue

        signature = (
            date, title, desc, debit, credit
        )

        if signature in seen:
            return None

        seen.add(signature)

        # Refuse calibration for months with trades:
        # historical cross-platform duplicates may exist.
        if title.startswith(("خرید", "فروش")):
            return None

        if not (
            "حامی" in desc and "سود" in desc
        ):
            return None

        ordinary = not any(x in desc for x in (
            "سالانه", "سالیانه", "مازاد"
        ))

        if ordinary:
            if date[2] != length:
                return None
            continue

        changes[date[2]] += credit - debit

    balance = opening
    cash_sum = 0

    for day in range(1, length + 1):
        balance += changes[day]
        cash_sum += max(balance, 0)

    if cash_sum <= 0:
        return None

    rate = (
        Decimal(previous_credit["amount"]["irr"])
        * Decimal(365)
        / Decimal(cash_sum)
    )

    return {
        "status": "HISTORICAL_IMPLIED_RATE_SCENARIO",
        "reference_year": prev[0],
        "reference_month": prev[1],
        "reference_month_profit":
            previous_credit["amount"],
        "reference_opening_cash": money(opening),
        "reference_average_cash": money(
            Decimal(cash_sum) / Decimal(length)
        ),
        "annual_rate_percent": float(rate * 100),
        "contractual_rate_verified": False,
        "assumptions": [
            "ALL_POSITIVE_CASH_ELIGIBLE",
            "365_DAY_BASIS",
            "NO_UNOBSERVED_CASH_MOVEMENTS",
            "EXTRA_CREDIT_ELIGIBLE_FROM_POSTING_DAY"
        ]
    }

def finalize_report(report, normalize, number, date_key):

    report["version"] = "2.1"

    if report.get("status") != "PARTIAL":
        return report

    if not EVIDENCE.is_file():
        report["final_evidence"] = {
            "status": "UNAVAILABLE"
        }
        return report

    with EVIDENCE.open(encoding="utf-8") as f:
        data = json.load(f)

    orders = order_evidence(
        report, data, normalize, number, date_key
    )

    hami = hami_evidence(
        data, normalize, number, date_key
    )

    try:
        calibration = implied_rate(report, hami, data, normalize, number, date_key)
    except (ValueError, KeyError, TypeError, ArithmeticError):
        calibration = None

    target = (
        report["year"], report["month"]
    )

    observed_hami = next(
        (
            e for e in hami["monthly"]
            if (e["year"], e["month"]) == target
        ),
        None
    )

    cash = report.get(
        "full_month_cash_scenario", {}
    )

    estimate = None

    if calibration and cash.get("daily_balances"):
        eligible_sum = sum(
            max(0, row["cash"]["irr"])
            for row in cash["daily_balances"]
        )

        rate = Decimal(
            str(calibration["annual_rate_percent"])
        ) / Decimal(100)

        estimate = money(
            Decimal(eligible_sum)
            * rate
            / Decimal(365)
        )

    report["order_reconciliation"] = orders

    report["hami_verified_periods"] = hami

    report["hami_final_analysis"] = {
        "observed_credit_for_month": (
            observed_hami["amount"]
            if observed_hami else None
        ),
        "historical_rate_calibration": calibration,
        "calibrated_full_month_estimate": estimate,
        "confirmed_total_accrued_profit": None,
        "contractual_rate_verified": False,
        "status": (
            "CREDIT_OBSERVED"
            if observed_hami
            else "AWAITING_MONTHLY_CREDIT"
        )
    }

    scenario = report.get(
        "monthly_profit_scenario", {}
    )

    combined = scenario.get(
        "combined_profit_scenario"
    )

    old_hami = scenario.get(
        "hami_profit_estimate"
    )

    adjusted = None
    adjusted_return = None
    selected_hami = observed_hami["amount"] if observed_hami else estimate
    realized = scenario.get("realized_profit_estimate")
    unrealized = scenario.get("closing_unrealized_profit")
    opening = report.get("observed_opening_cash")
    realized_evidence = report.get("realized_same_day_scenario") or {}
    if report.get("sell_count")==0 and not realized_evidence.get("unresolved_sales"):
        realized=money(0)
    eligible = (
        report.get("validation",{}).get("balance_chain_verified") is True
        and (report.get("sell_count")==0 or realized_evidence.get("all_observed_sales_matched") is True)
        and report.get("opening_portfolio") is None
        and not report.get("unclassified_transactions")
        and all((report.get(k) or {}).get("irr")==0 for k in ("deposits_observed","withdrawals_observed","dividend_credits_observed"))
        and report.get("hami_annual_credits_posted") is None
        and opening is not None and opening["irr"]>0
    )
    if not orders["ledger_complete"]:
        eligible = False
        realized = None
        unrealized = None
        scenario["realized_profit_estimate"] = None
        scenario["closing_unrealized_profit"] = None
        scenario["combined_profit_scenario"] = None
        scenario["combined_return_scenario_percent"] = None
    if eligible and realized is not None and unrealized is not None and selected_hami is not None:
        adjusted=money(realized["irr"]+unrealized["irr"]+selected_hami["irr"])
        adjusted_return=round(adjusted["irr"]/opening["irr"]*100,4)

    report["final_profit_summary"] = {
        "status": "SCENARIO_ONLY" if orders["ledger_complete"] else "REVIEW_REQUIRED",
        "estimated_realized_profit": realized,
        "closing_unrealized_profit": (
            unrealized
        ),
        "hami_used_in_scenario": selected_hami,
        "hami_basis": "OBSERVED_ACCRUAL_MONTH_CREDIT" if observed_hami else "HISTORICAL_RATE_SCENARIO" if estimate is not None else "UNAVAILABLE",
        "combined_scenario_eligible": eligible,
        "combined_profit_scenario": adjusted,
        "combined_return_scenario_percent":
            adjusted_return,
        "confirmed_monthly_profit": None,
        "confirmed_monthly_return_percent": None
    }

    report["final_evidence"] = {
        "status": "PARTIAL",
        "evidence_generated_at":
            data["generated_at"],
        "portfolio_coverage":
            data["portfolio_coverage"],
        "opening_portfolio_verified": False,
        "opening_balance_observations": [
            r for r in data["opening_balances"]
            if date_key(r["balance_date"])[:2] == target
        ],
        "export_windows":
            data["export_windows"],
        "source_reconciliation":
            data["reconciliation"],
        "source_sync":
            data["sync_state"],
        "history_complete": False,
        "database_modified": False,
        "limitations": [
            "OPENING_PORTFOLIO_NOT_VERIFIED",
            "EXACT_EXECUTION_TIMES_NOT_VERIFIED",
            "REQUESTED_EXPORT_WINDOW_IS_NOT_COMPLETENESS_PROOF",
            "HISTORICAL_RATE_IS_NOT_CONTRACTUAL_RATE",
            "MONTH_END_VALUATION_REQUIRED",
            "EVIDENCE_AND_REPORT_SNAPSHOTS_EXPORTED_SEPARATELY"
        ]
    }

    return report
