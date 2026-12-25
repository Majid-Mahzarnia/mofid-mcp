import json
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from monthly_identity_resolution import resolve_known_incident
from monthly_reconciliation import (
    reconcile_transactions,
    order_balance_day
)

SNAPSHOT = Path("/var/lib/portfolio-monthly/snapshot.json")
IRAN = timezone(timedelta(hours=3, minutes=30))

TRANSLATION = str.maketrans(
    "يك۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "یک01234567890123456789"
)

def normalize(value):
    return str(
        value if value is not None else ""
    ).translate(TRANSLATION).replace("\u200c", " ").strip()

def number(value):
    if value is None:
        raise ValueError("Missing financial value")
    return int(
        normalize(value).replace(",", "").replace("٬", "")
    )

def date_key(value):
    match = re.match(
        r"^(\d{4})/(\d{1,2})/(\d{1,2})",
        normalize(value)
    )
    if not match:
        raise ValueError("Invalid Jalali date")
    return tuple(map(int, match.groups()))

def gregorian_to_jalali(gy, gm, gd):
    offsets = [
        0,31,59,90,120,151,
        181,212,243,273,304,334
    ]
    gy2 = gy + 1 if gm > 2 else gy

    days = (
        355666 + 365 * gy
        + (gy2 + 3) // 4
        - (gy2 + 99) // 100
        + (gy2 + 399) // 400
        + gd + offsets[gm - 1]
    )

    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461

    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365

    if days < 186:
        return jy, 1 + days // 31, 1 + days % 31

    return jy, 7 + (days - 186) // 30, 1 + (days - 186) % 30

def snapshot_date(value):
    dt = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    ).astimezone(IRAN)
    return gregorian_to_jalali(dt.year, dt.month, dt.day)

def money(value):
    if value is None:
        return None
    return {"irr": value, "toman": value / 10}

def classify(payload):
    title = normalize(payload.get("عنوان"))
    desc = normalize(payload.get("شرح"))
    text = title + " " + desc

    if "مانده نقل از قبل" in text:
        return "OPENING"
    if title.startswith("خرید "):
        return "BUY"
    if title.startswith("فروش "):
        return "SELL"
    if "حامی" in text and "سود" in text:
        if any(x in text for x in ("سالانه", "سالیانه", "مازاد")):
            return "HAMI_ANNUAL"
        return "HAMI_MONTHLY"
    if "واریز وجه" in text:
        return "DEPOSIT"
    if "برداشت وجه" in text:
        return "WITHDRAWAL"
    if "سود نقدی" in text:
        return "DIVIDEND"

    return "UNKNOWN"

def trade_fields(payload):
    title = normalize(payload.get("عنوان"))
    desc = normalize(payload.get("شرح"))

    symbol = re.sub(
        r"^(خرید|فروش)\s+", "", title
    ).strip()

    symbol = re.sub(r"1$", "", symbol)

    qty = re.search(
        r"تعداد\s+([\d,٬]+)\s+(سهم|واحد)", desc
    )

    rate = re.search(
        r"به نرخ\s+([\d,٬]+)", desc
    )

    return (
        symbol,
        number(qty.group(1)) if qty else None,
        number(rate.group(1)) if rate else None
    )

def order_day(rows, previous=None):
    return order_balance_day(rows, previous)


def _get_monthly_financial_report_v13(year, month):
    if type(year) is not int or type(month) is not int:
        return {"status": "ERROR", "reason": "INVALID_INPUT"}

    if not 1300 <= year <= 1500 or not 1 <= month <= 12:
        return {"status": "ERROR", "reason": "INVALID_MONTH"}

    if not SNAPSHOT.is_file():
        return {"status": "ERROR", "reason": "SNAPSHOT_UNAVAILABLE"}

    with SNAPSHOT.open(encoding="utf-8") as f:
        data = json.load(f)

    target = (year, month)

    warnings = [
        "HISTORY_COMPLETENESS_NOT_VERIFIED",
        "TRANSACTION_IDENTITY_NOT_VERIFIED",
        "MONTH_BOUNDARY_COVERAGE_NOT_VERIFIED",
        "REALIZED_COST_BASIS_NOT_VERIFIED",
        "HAMI_ACCRUAL_MONTH_NOT_VERIFIED"
    ]

    groups = defaultdict(set)

    for row in data["asset_groups"]:
        groups[normalize(row["symbol"])].add(row["asset_group"])

    rows = []
    seen = set()
    invalid = []

    monthly_source = []
    malformed_dates = []

    for source_row in data["transactions"]:
        try:
            if date_key(source_row["transaction_date"])[:2] == target:
                monthly_source.append(source_row)
        except (ValueError, KeyError, TypeError):
            malformed_dates.append(
                source_row.get("transaction_key")
            )

    original_source_count = len(monthly_source)

    resolved_source, incident = resolve_known_incident(
        monthly_source, normalize, number, date_key
    )

    reconciled_rows, identity = reconcile_transactions(
        resolved_source, normalize, number, date_key
    )

    identity["input_count"] = original_source_count
    identity["known_incident"] = incident
    identity["duplicate_count"] += len(incident["excluded"])

    if incident["status"] == "SOURCE_CHANGED_REVIEW_REQUIRED":
        warnings.append("KNOWN_INCIDENT_SOURCE_CHANGED")


    invalid.extend(malformed_dates)

    for row in reconciled_rows:
        key = row["transaction_key"]

        if key in seen:
            continue

        seen.add(key)

        try:
            date = date_key(row["transaction_date"])

            if date[:2] != target:
                continue

            p = row["payload"]
            kind = classify(p)

            if kind == "OPENING":
                continue

            rows.append({
                "key": key,
                "date": date,
                "debit": number(p["بدهکار"]),
                "credit": number(p["بستانکار"]),
                "balance": number(p["مانده"]),
                "type": kind,
                "payload": p
            })

        except (ValueError, KeyError, TypeError):
            invalid.append(key)

    by_day = defaultdict(list)

    for r in rows:
        by_day[r["date"]].append(r)

    ordered = []
    chain_valid = (
        bool(rows)
        and not invalid
        and not identity["conflicts"]
    )
    previous = None
    day_audit = []

    for day in sorted(by_day):
        day_rows, valid = order_day(by_day[day], previous)
        ordered.extend(day_rows)

        day_audit.append({
            "date": "/".join(map(str, day)),
            "records": len(day_rows),
            "chain_verified": valid,
            "opening_cash_irr": (
                day_rows[0]["balance"]
                + day_rows[0]["debit"]
                - day_rows[0]["credit"]
            ) if valid else None,
            "closing_cash_irr": (
                day_rows[-1]["balance"]
            ) if valid else None
        })

        if not valid:
            chain_valid = False
            previous = None
        else:
            previous = day_rows[-1]["balance"]

    totals = defaultdict(int)
    counts = defaultdict(int)
    fees = defaultdict(int)
    missing_fees = defaultdict(int)
    trades = []
    unknown = []
    symbols = defaultdict(lambda: defaultdict(int))

    for r in ordered:
        kind = r["type"]
        counts[kind] += 1
        delta = r["credit"] - r["debit"]

        if kind in ("BUY", "SELL"):
            symbol, qty, rate = trade_fields(r["payload"])
            desc = normalize(r["payload"].get("شرح"))
            candidates = groups.get(symbol, set())

            if "صندوق" in desc and (
                "طلا" in desc or "سکه" in desc
            ):
                asset = "GOLD"
            elif candidates == {"EQUITY"}:
                asset = "EQUITY"
            elif " سهم " in desc and "صندوق" not in desc:
                asset = "EQUITY"
            else:
                asset = "OTHER_OR_UNKNOWN"

            amount = r["debit"] if kind == "BUY" else r["credit"]

            totals[kind] += amount
            totals[kind + "_" + asset] += amount

            symbols[symbol][kind] += amount
            symbols[symbol][kind + "_COUNT"] += 1

            if qty is not None:
                symbols[symbol][kind + "_QUANTITY"] += qty

            fee = None

            if qty is not None and rate is not None:
                gross = qty * rate
                fee = (
                    amount - gross if kind == "BUY"
                    else gross - amount
                )
                if fee < 0:
                    fee = None

            if fee is None:
                missing_fees[kind] += 1
            else:
                fees[kind] += fee

            trades.append({
                "transaction_key": r["key"],
                "date": "/".join(map(str, r["date"])),
                "side": kind,
                "symbol": symbol,
                "asset": asset,
                "quantity": qty,
                "price_irr": rate,
                "amount": money(amount),
                "implied_fee": money(fee)
            })

        else:
            totals[kind] += delta

            if kind == "UNKNOWN":
                unknown.append({
                    "date": "/".join(map(str, r["date"])),
                    "title": r["payload"].get("عنوان"),
                    "description": r["payload"].get("شرح"),
                    "net_amount": money(delta)
                })

    snapshots = defaultdict(list)

    for row in data["portfolio"]:
        snapshots[row["snapshot_time"]].append(row["payload"])

    start_times = []
    end_times = []

    for stamp in snapshots:
        d = snapshot_date(stamp)

        if d[:2] < target:
            start_times.append(stamp)
        elif d[:2] == target:
            end_times.append(stamp)

    def portfolio_summary(stamps):
        if not stamps:
            return None

        stamp = max(
            stamps,
            key=lambda s: datetime.fromisoformat(
                s.replace("Z", "+00:00")
            )
        )
        positions = snapshots[stamp]

        def total(field):
            values = [p.get(field) for p in positions]
            if any(v is None for v in values):
                return None
            return sum(values)

        return {
            "snapshot_time": stamp,
            "symbols": len(positions),
            "market_value": money(total("market_value")),
            "net_sale_value": money(total("net_sale_value")),
            "reported_cost": money(total("reported_cost_price")),
            "reported_unrealized_profit": money(
                total("unrealized_profit")
            )
        }

    opening_portfolio = portfolio_summary(start_times)
    closing_portfolio = portfolio_summary(end_times)

    opening_cash = None
    closing_cash = None
    difference = None

    if ordered and chain_valid:
        first = ordered[0]
        opening_cash = (
            first["balance"] + first["debit"] - first["credit"]
        )
        closing_cash = ordered[-1]["balance"]

        difference = (
            closing_cash - opening_cash
            - sum(r["credit"] - r["debit"] for r in ordered)
        )

    opening_observations = []

    for row in data["opening_balances"]:
        try:
            if date_key(row["balance_date"])[:2] == target:
                opening_observations.append({
                    "date": row["balance_date"],
                    "balance": money(
                        number(row["payload"]["مانده"])
                    )
                })
        except (ValueError, KeyError, TypeError):
            warnings.append("INVALID_OPENING_BALANCE_RECORD")

    if identity["conflicts"]:
        warnings.append("CONFLICTING_TRADE_IDENTITIES")

    if identity["unidentified_trades"]:
        warnings.append("TRADE_NOTICE_MISSING")

    if identity["duplicate_count"]:
        warnings.append("EXACT_NOTICE_DUPLICATES_EXCLUDED")

    if incident["status"] == "KNOWN_INCIDENT_RESOLVED":
        warnings.append("KNOWN_CROSS_PLATFORM_DUPLICATES_RESOLVED")

    if not chain_valid:
        warnings.append("BALANCE_CHAIN_UNVERIFIED")

    if invalid:
        warnings.append("INVALID_TRANSACTION_RECORDS")

    if unknown:
        warnings.append("UNCLASSIFIED_CASH_TRANSACTIONS")

    if opening_portfolio is None:
        warnings.append("OPENING_PORTFOLIO_UNAVAILABLE")

    if not counts["HAMI_MONTHLY"]:
        warnings.append("NO_MONTHLY_HAMI_CREDIT_OBSERVED")

    if not rows:
        warnings.append("NO_TRANSACTIONS_OBSERVED")

    symbol_summary = []

    for symbol, values in sorted(symbols.items()):
        symbol_summary.append({
            "symbol": symbol,
            "buy_total": money(values["BUY"]),
            "sell_total": money(values["SELL"]),
            "buy_count": values["BUY_COUNT"],
            "sell_count": values["SELL_COUNT"],
            "net_investment": money(
                values["BUY"] - values["SELL"]
            )
        })

    return {
        "status": "PARTIAL",
        "version": "1.3",
        "year": year,
        "month": month,
        "currency": "IRR",
        "generated_at": data["generated_at"],
        "transaction_count": len(rows),
        "source_transaction_count": identity["input_count"],
        "duplicate_transactions_excluded": identity["duplicate_count"],
        "first_transaction_date": (
            "/".join(map(str, min(r["date"] for r in rows)))
            if rows else None
        ),
        "last_transaction_date": (
            "/".join(map(str, max(r["date"] for r in rows)))
            if rows else None
        ),
        "buy_count": counts["BUY"],
        "sell_count": counts["SELL"],
        "buy_total": money(totals["BUY"]),
        "sell_total": money(totals["SELL"]),
        "equity_buy": money(totals["BUY_EQUITY"]),
        "equity_sell": money(totals["SELL_EQUITY"]),
        "gold_buy": money(totals["BUY_GOLD"]),
        "gold_sell": money(totals["SELL_GOLD"]),
        "other_buy": money(totals["BUY_OTHER_OR_UNKNOWN"]),
        "other_sell": money(totals["SELL_OTHER_OR_UNKNOWN"]),
        "net_investment": money(totals["BUY"] - totals["SELL"]),
        "implied_buy_fees": (
            money(fees["BUY"]) if not missing_fees["BUY"] else None
        ),
        "implied_sell_fees": (
            money(fees["SELL"]) if not missing_fees["SELL"] else None
        ),
        "observed_opening_cash": money(opening_cash),
        "observed_closing_cash": money(closing_cash),
        "opening_balance_observations": opening_observations,
        "cash_reconciliation_difference": money(difference),
        "opening_portfolio": opening_portfolio,
        "closing_portfolio": closing_portfolio,
        "hami_monthly_credits_posted": (
            money(totals["HAMI_MONTHLY"])
            if counts["HAMI_MONTHLY"] else None
        ),
        "hami_annual_credits_posted": (
            money(totals["HAMI_ANNUAL"])
            if counts["HAMI_ANNUAL"] else None
        ),
        "hami_confirmed_accrued_profit": None,
        "hami_estimated_profit": None,
        "dividend_credits_observed": money(totals["DIVIDEND"]),
        "deposits_observed": money(totals["DEPOSIT"]),
        "withdrawals_observed": money(-totals["WITHDRAWAL"]),
        "realized_profit": None,
        "monthly_total_profit": None,
        "monthly_return_percent": None,
        "average_daily_cash": None,
        "symbols": symbol_summary,
        "trades": trades,
        "unclassified_transactions": unknown,
        "validation": {
            "balance_chain_verified": chain_valid,
            "history_complete": False,
            "transaction_identity_verified": False,
            "transaction_identity_audit": identity,
            "daily_balance_audit": day_audit,
            "invalid_transaction_keys": invalid,
            "missing_fee_counts": dict(missing_fees),
            "warnings": warnings,
            "source_sync": data["sync_state"],
            "source_reconciliation": data["reconciliation"]
        }
    }


# PORTFOLIO_MONTHLY_PERFORMANCE_V14
from monthly_performance import enrich_report

from monthly_completion import complete_report

def _get_monthly_financial_report_v15(year, month):
    report = _get_monthly_financial_report_v13(year, month)
    report = enrich_report(report, date_key)

    return complete_report(
        report,
        SNAPSHOT,
        normalize,
        number,
        date_key,
        gregorian_to_jalali
    )


# PORTFOLIO_MONTHLY_FINAL_V20
from monthly_final import finalize_report

def get_monthly_financial_report(year, month):
    report = _get_monthly_financial_report_v15(
        year, month
    )

    return finalize_report(
        report,
        normalize,
        number,
        date_key
    )
