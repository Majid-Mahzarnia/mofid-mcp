import os
import re
import json

from pathlib import Path
from html.parser import HTMLParser
from collections import Counter
from openpyxl import load_workbook

os.umask(0o077)

REPORTS = Path.home() / "reports"

def output(label, value):
    print(
        label,
        json.dumps(
            value,
            ensure_ascii=False,
            default=str
        )
    )

class TableParser(HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self.table = None
        self.row = None
        self.cell = None
        self.depth = 0

    def handle_starttag(self, tag, attrs):

        if tag == "table":
            self.depth += 1
            if self.depth == 1:
                self.table = []

        elif tag == "tr" and self.depth == 1:
            self.row = []

        elif tag in ("td", "th") and self.row is not None:
            self.cell = []

    def handle_data(self, data):

        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):

        if tag in ("td", "th") and self.cell is not None:

            self.row.append(
                " ".join(
                    "".join(self.cell).split()
                )
            )

            self.cell = None

        elif tag == "tr" and self.row is not None:

            if self.table is not None:
                self.table.append(self.row)

            self.row = None

        elif tag == "table":

            if self.depth == 1 and self.table is not None:

                self.tables.append(self.table)
                self.table = None

            self.depth = max(0, self.depth - 1)

def latest(category, extension):

    files = sorted(
        REPORTS.glob(
            category + "-*." + extension
        ),
        key=lambda f: f.stat().st_mtime,
        reverse=True
    )

    if not files:
        raise RuntimeError(
            "Missing report: " + category
        )

    return files[0]

def normalize(value):

    if value is None:
        return ""

    return str(value).strip().translate(
        str.maketrans(
            "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
            "01234567890123456789"
        )
    )

def date_summary(headers, rows):

    result = {}

    for index, name in enumerate(headers):

        if "تاریخ" not in name:
            continue

        dates = []

        for row in rows:

            if index >= len(row):
                continue

            value = normalize(row[index])

            match = re.search(
                r'(\d{4})[/\-](\d{1,2})[/\-](\d{1,2})',
                value
            )

            if match:

                dates.append(
                    tuple(map(int, match.groups()))
                )

        if dates:

            result[name] = {
                "count": len(dates),
                "earliest": "%04d/%02d/%02d" % min(dates),
                "latest": "%04d/%02d/%02d" % max(dates)
            }

    return result

def analyze(headers, rows):

    output("HEADERS:", [
        {
            "column": i + 1,
            "name": name
        }
        for i, name in enumerate(headers)
    ])

    print("DATA ROW COUNT:", len(rows))

    for index, name in enumerate(headers):

        types = Counter(
            type(row[index]).__name__
            for row in rows
            if index < len(row)
            and row[index] is not None
            and row[index] != ""
        )

        output("COLUMN TYPE:", {
            "name": name,
            "types": dict(types)
        })

    output(
        "DATE COVERAGE:",
        date_summary(headers, rows)
    )

    for index, name in enumerate(headers):

        if not any(
            key in name
            for key in ("وضعیت", "نوع", "سمت")
        ):
            continue

        counts = Counter(
            normalize(row[index])
            for row in rows
            if index < len(row)
            and normalize(row[index])
        )

        output("CATEGORY COUNTS:", {
            "column": name,
            "distinct_count": len(counts),
            "counts": sorted(counts.values())
        })

print("========== PORTFOLIO ==========")

portfolio = latest("portfolio", "html")

raw = portfolio.read_bytes()

text = None

for encoding in (
    "utf-8-sig",
    "utf-16",
    "cp1256"
):

    try:
        text = raw.decode(encoding)
        break

    except UnicodeError:
        continue

if text is None:
    raise RuntimeError("Unknown HTML encoding")

parser = TableParser()
parser.feed(text)

print("FILE:", portfolio.name)
print("TABLE COUNT:", len(parser.tables))

for number, table in enumerate(
    parser.tables,
    start=1
):

    print("\nTABLE:", number)
    print("ROW COUNT:", len(table))

    candidates = []

    for index, row in enumerate(table[:5]):

        score = sum(
            any(
                keyword in cell
                for keyword in (
                    "نماد", "تعداد", "ارزش",
                    "قیمت", "سود", "زیان",
                    "خرید", "دارایی"
                )
            )
            for cell in row
        )

        if score >= 3:
            candidates.append((score, index))

    if not candidates:
        print("HEADER NOT IDENTIFIED")
        continue

    _, header_index = max(candidates)

    print("HEADER ROW:", header_index + 1)

    headers = table[header_index]

    rows = [
        row
        for row in table[header_index + 1:]
        if any(normalize(v) for v in row)
    ]

    analyze(headers, rows)

for category in ("transactions", "trades"):

    print(
        "\n==========",
        category.upper(),
        "=========="
    )

    file = latest(category, "xlsx")

    print("FILE:", file.name)

    workbook = load_workbook(
        file,
        read_only=True,
        data_only=True
    )

    try:

        for sheet in workbook.worksheets:

            print("SHEET:", sheet.title)

            rows = list(
                sheet.iter_rows(
                    min_row=2,
                    values_only=True
                )
            )

            if not rows:
                print("EMPTY SHEET")
                continue

            headers = [
                normalize(value)
                for value in rows[0]
            ]

            data = [
                row for row in rows[1:]
                if any(
                    normalize(v)
                    for v in row
                )
            ]

            analyze(headers, data)

    finally:
        workbook.close()

print("\n========== ANALYSIS COMPLETED ==========")
