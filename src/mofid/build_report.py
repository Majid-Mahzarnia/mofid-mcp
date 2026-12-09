import os
import re
import json

from decimal import Decimal
from pathlib import Path
from html.parser import HTMLParser
from datetime import datetime, timezone
from collections import Counter
from openpyxl import load_workbook

os.umask(0o077)

ROOT = Path.home() / "reports"
HISTORY = ROOT / "history"
OUTPUT = ROOT / "mofid-report.json"

from account_storage import load_account_history
from account_reconciliation import mark_processed

def normalize(value):

    if value is None:
        return ""

    return str(value).strip().translate(
        str.maketrans(
            "يكة۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
            "یکه01234567890123456789"
        )
    )

def number(value):

    text = normalize(value)

    if text in ("", "-", "--", "—"):
        return None

    text = (
        text.replace(",", "")
        .replace("٬", "")
        .replace("٫", ".")
        .replace("%", "")
        .replace("٪", "")
        .replace("−", "-")
        .replace(" ", "")
        .replace("\u200e", "")
        .replace("\u200f", "")
        .replace("\u061c", "")
    )

    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]

    result = Decimal(text)

    if not result.is_finite():
        raise ValueError("Non-finite number")

    if result == result.to_integral_value():
        return int(result)

    return float(result)

def latest(directory, pattern):

    files = sorted(
        directory.glob(pattern),
        key=lambda f: f.stat().st_mtime,
        reverse=True
    )

    if not files:
        raise RuntimeError("Missing source: " + pattern)

    return files[0]

class TableReader(HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):

        if tag == "tr":
            self.row = []

        elif tag in ("td", "th"):
            self.cell = []

    def handle_data(self, data):

        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):

        if tag in ("td", "th"):

            if self.row is not None and self.cell is not None:

                self.row.append(
                    normalize("".join(self.cell))
                )

            self.cell = None

        elif tag == "tr":

            if self.row:
                self.rows.append(self.row)

            self.row = None

def read_portfolio(file):

    parser = TableReader()
    parser.feed(file.read_text(encoding="utf-8-sig"))

    if not parser.rows:
        raise RuntimeError("Empty portfolio")

    expected = [
        "نماد",
        "مانده دارایی",
        "ق تمام شده",
        "ق میانگین",
        "قیمت سهم",
        "خالص ارزش فروش",
        "ق سر به سر فروش",
        "سود و زیان فروش",
        "سود آخرین مجمع",
        "سود و زیان مانده",
        "% سود و زیان مانده",
        "سود و زیان کل",
        "بازدهی سهم",
        "٪ از پرتفوی"
    ]

    headers = parser.rows[0]

    if headers != expected:
        raise RuntimeError("Portfolio headers changed")

    result = []

    for row in parser.rows[1:]:

        if not row or not row[0]:
            continue

        if row[0] in ("جمع", "مجموع", "جمع کل"):
            continue

        if len(row) != 14:
            raise RuntimeError("Invalid portfolio row")

        item = {
            "symbol": row[0],
            "quantity": number(row[1]),
            "reported_cost_price": number(row[2]),
            "average_price": number(row[3]),
            "market_price": number(row[4]),
            "net_sale_value": number(row[5]),
            "break_even_price": number(row[6]),
            "realized_profit": number(row[7]),
            "last_dividend": number(row[8]),
            "unrealized_profit": number(row[9]),
            "unrealized_profit_percent": number(row[10]),
            "total_profit": number(row[11]),
            "return_percent": number(row[12]),
            "portfolio_weight_percent": number(row[13])
        }

        if (
            item["quantity"] is not None
            and item["market_price"] is not None
        ):
            item["market_value"] = (
                item["quantity"] * item["market_price"]
            )
        else:
            item["market_value"] = None

        pct = item["return_percent"]

        if pct is None:
            item["alert"] = "UNKNOWN"

        elif pct >= 3:
            item["alert"] = "POSITIVE"

        elif pct <= -3:
            item["alert"] = "NEGATIVE"

        else:
            item["alert"] = "NORMAL"

        result.append(item)

    return result

def read_excel(file):

    workbook = load_workbook(
        file,
        read_only=True,
        data_only=True
    )

    try:
        rows = list(workbook.active.values)
    finally:
        workbook.close()

    headers = [normalize(v) for v in rows[1]]

    result = []

    for row in rows[2:]:

        item = dict(zip(headers, row))

        date = normalize(item.get("تاریخ"))

        if not re.search(
            r"\d{4}[/\-]\d{1,2}[/\-]\d{1,2}",
            date
        ):
            continue

        result.append(item)

    return result

def total(items, key):

    values = [item.get(key) for item in items]

    if any(v is None for v in values):
        return None

    return sum(values)

portfolio_file = latest(ROOT, "portfolio-*.html")

transactions_file = latest(
    HISTORY,
    "transactions-history-*.xlsx"
)

trades_file = latest(
    HISTORY,
    "trades-history-*.xlsx"
)

portfolio = read_portfolio(portfolio_file)

transactions, trades = load_account_history(
    transactions_file,
    trades_file
)


executed = [
    item for item in trades
    if normalize(item.get("وضعیت")) == "انجام شده"
]

summary = {
    "currency": "IRR",
    "portfolio_rows": len(portfolio),
    "market_value": total(portfolio, "market_value"),
    "net_sale_value": total(portfolio, "net_sale_value"),
    "realized_profit": total(portfolio, "realized_profit"),
    "unrealized_profit": total(portfolio, "unrealized_profit"),
    "total_profit": total(portfolio, "total_profit"),
    "transaction_records": len(transactions),
    "order_records": len(trades),
    "completed_order_records": len(executed),
    "positive_alerts": sum(
        item["alert"] == "POSITIVE"
        for item in portfolio
    ),
    "negative_alerts": sum(
        item["alert"] == "NEGATIVE"
        for item in portfolio
    )
}

report = {
    "provider": "MOFID",
    "currency": "IRR",
    "mode": "LOCAL_REPORT",
    "generated_at": datetime.now(
        timezone.utc
    ).isoformat(),
    "sources": {
        "portfolio": portfolio_file.name,
        "transactions": transactions_file.name,
        "orders": trades_file.name
    },
    "summary": summary,
    "portfolio": portfolio,
    "transactions": transactions,
    "orders": trades,
    "completed_order_records": executed,
    "validation": {
        "history_completeness_verified": False,
        "aggregate_return_verified": False,
        "completed_orders_deduplicated": True,
        "history_storage": "SQLITE_INCREMENTAL",
        "transaction_identity_verified": False,
        "alert_basis": "reported_share_return_percent"
    }
}

temporary = OUTPUT.with_suffix(".tmp")

temporary.write_text(
    json.dumps(
        report,
        ensure_ascii=False,
        indent=2,
        default=str,
        allow_nan=False
    ),
    encoding="utf-8"
)

temporary.chmod(0o600)
temporary.replace(OUTPUT)

mark_processed(
    transactions_file,
    trades_file
)

print("========== REPORT VALIDATION ==========")
print("CURRENCY: IRR")
print("PORTFOLIO ROWS:", len(portfolio))
print("TRANSACTION RECORDS:", len(transactions))
print("ORDER RECORDS:", len(trades))
print("COMPLETED ORDER RECORDS:", len(executed))

print("ORDER STATUS:", json.dumps(
    dict(Counter(
        normalize(item.get("وضعیت"))
        for item in trades
    )),
    ensure_ascii=False
))

print("REPORT FILE:", OUTPUT)
print("REPORT SIZE:", OUTPUT.stat().st_size)
print("JSON VALIDATION: PASS")
print("LOCAL REPORT: PASS")
