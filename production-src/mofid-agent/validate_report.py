import json
from pathlib import Path
from collections import Counter
from decimal import Decimal

FILE = Path.home() / "reports/mofid-report.json"

with FILE.open(encoding="utf-8") as f:
    report = json.load(f)

portfolio = report["portfolio"]
transactions = report["transactions"]
orders = report["orders"]

def norm(value):
    return str(value if value is not None else "").strip().translate(
        str.maketrans(
            "يكة۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
            "یکه01234567890123456789"
        )
    )

def dec(value):
    return Decimal(str(value))

def numeric(value):
    value = norm(value)
    value = value.replace(",", "").replace("٬", "")
    return Decimal(value)

print("========== SOURCE VALIDATION ==========")

assert report["currency"] == "IRR"
assert report["provider"] == "MOFID"

print("CURRENCY: PASS")
print("PROVIDER: PASS")

print("\n========== PORTFOLIO VALIDATION ==========")

symbols = Counter(
    item["symbol"] for item in portfolio
)

print("PORTFOLIO RECORDS:", len(portfolio))
print("UNIQUE SYMBOLS:", len(symbols))
print("DUPLICATE SYMBOLS:", sum(
    n - 1 for n in symbols.values() if n > 1
))

active = [
    item for item in portfolio
    if item["quantity"] is not None
    and item["quantity"] > 0
]

closed = [
    item for item in portfolio
    if item["quantity"] == 0
]

print("ACTIVE HOLDINGS:", len(active))
print("ZERO QUANTITY RECORDS:", len(closed))

fields = [
    "quantity",
    "reported_cost_price",
    "average_price",
    "market_price",
    "market_value",
    "net_sale_value",
    "realized_profit",
    "unrealized_profit",
    "total_profit",
    "return_percent"
]

for field in fields:
    missing = sum(
        item.get(field) is None
        for item in portfolio
    )
    print("MISSING", field + ":", missing)

value_mismatch = 0

for item in active:

    if any(item.get(k) is None for k in (
        "quantity",
        "market_price",
        "market_value"
    )):
        continue

    expected = (
        dec(item["quantity"])
        * dec(item["market_price"])
    )

    actual = dec(item["market_value"])

    if abs(expected - actual) > Decimal("0.01"):
        value_mismatch += 1

print("MARKET VALUE MISMATCHES:", value_mismatch)

print("\n========== PROFIT RECONCILIATION ==========")

evaluated = 0
matched = 0
unmatched = 0

for item in portfolio:

    values = [
        item.get("realized_profit"),
        item.get("unrealized_profit"),
        item.get("total_profit")
    ]

    if any(v is None for v in values):
        continue

    evaluated += 1

    calculated = dec(values[0]) + dec(values[1])
    reported = dec(values[2])

    if abs(calculated - reported) <= Decimal("1"):
        matched += 1
    else:
        unmatched += 1

print("EVALUATED:", evaluated)
print("MATCHED:", matched)
print("UNMATCHED:", unmatched)

print("\n========== ORDER VALIDATION ==========")

completed = [
    row for row in orders
    if norm(row.get("وضعیت")) == "انجام شده"
]

completed_ids = Counter(
    norm(row.get("شماره سفارش"))
    for row in completed
    if norm(row.get("شماره سفارش"))
)

print("TOTAL ORDER RECORDS:", len(orders))
print("COMPLETED RECORDS:", len(completed))
print("UNIQUE COMPLETED ORDER IDS:", len(completed_ids))

print("REPEATED COMPLETED ORDER IDS:", sum(
    count - 1
    for count in completed_ids.values()
    if count > 1
))

print("MISSING COMPLETED ORDER IDS:", sum(
    not norm(row.get("شماره سفارش"))
    for row in completed
))

executed_positive = 0
invalid_volume = 0
partial_candidates = 0

for row in orders:

    try:
        volume = numeric(row.get("حجم انجام شده"))

        if volume > 0:
            executed_positive += 1

            if norm(row.get("وضعیت")) != "انجام شده":
                partial_candidates += 1

    except Exception:
        invalid_volume += 1

print("RECORDS WITH EXECUTED VOLUME:", executed_positive)
print("NON-COMPLETED WITH EXECUTED VOLUME:", partial_candidates)
print("INVALID OR MISSING VOLUME:", invalid_volume)

print("\n========== TRANSACTION VALIDATION ==========")

print("TRANSACTION RECORDS:", len(transactions))

tracking = Counter(
    norm(row.get("پیگیری"))
    for row in transactions
    if norm(row.get("پیگیری")) not in ("", "0")
)

print("REPEATED TRACKING IDS:", sum(
    n - 1 for n in tracking.values() if n > 1
))

titles = Counter(
    norm(row.get("عنوان"))
    for row in transactions
)

print("TRANSACTION CATEGORY COUNTS:")

for title, count in titles.items():
    print(title, ":", count)

print("\n========== SOURCE COVERAGE ==========")

for name, filename in report["sources"].items():
    print(name.upper() + ":", filename)

print("\n========== VALIDATION COMPLETED ==========")
