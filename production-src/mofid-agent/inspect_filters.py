import os
import json

from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from openpyxl import load_workbook
from collections import Counter

os.umask(0o077)

BASE = "https://tg.mofidonline.com"
PROFILE = Path.home() / "snap/chromium/common/mofid-auth"
REPORTS = Path.home() / "reports"

def normalize(value):
    return str(value or "").strip().translate(
        str.maketrans(
            "يكة۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
            "یکه01234567890123456789"
        )
    )

def output(label, data):
    print(label, json.dumps(
        data,
        ensure_ascii=False,
        default=str,
        indent=2
    ))

print("========== EXISTING TRADES STRUCTURE ==========")

files = sorted(
    REPORTS.glob("trades-*.xlsx"),
    key=lambda f: f.stat().st_mtime,
    reverse=True
)

if files:

    wb = load_workbook(
        files[0],
        read_only=True,
        data_only=True
    )

    try:
        for sheet in wb.worksheets:

            rows = list(sheet.values)
            headers = [
                normalize(v)
                for v in rows[1]
            ]

            output("HEADERS:", headers)

            for name in ("سمت", "وضعیت"):

                if name in headers:

                    index = headers.index(name)

                    counts = Counter(
                        normalize(row[index])
                        for row in rows[2:]
                        if normalize(row[index])
                    )

                    output(name, dict(counts))

            if "تاریخ" in headers:

                import re

                index = headers.index("تاریخ")
                dates = []

                for row in rows[2:]:

                    value = normalize(row[index])

                    match = re.search(
                        r"(\d{4})[/\-](\d{1,2})[/\-](\d{1,2})",
                        value
                    )

                    if match:
                        dates.append(
                            tuple(map(int, match.groups()))
                        )

                if dates:
                    print("EARLIEST:", "%04d/%02d/%02d" % min(dates))
                    print("LATEST:", "%04d/%02d/%02d" % max(dates))
                    print("DATED RECORDS:", len(dates))

    finally:
        wb.close()

with sync_playwright() as p:

    context = p.chromium.launch_persistent_context(
        user_data_dir=str(PROFILE),
        executable_path="/snap/bin/chromium",
        headless=True,
        chromium_sandbox=True,
        ignore_https_errors=False,
        accept_downloads=False,
        viewport={"width": 1600, "height": 1000},
        timeout=60000
    )

    try:

        page = context.pages[0] if context.pages else context.new_page()

        for section, path in [
            ("TRANSACTIONS", "/transactions"),
            ("TRADES", "/reports")
        ]:

            print("\n==========", section, "==========")

            page.goto(
                BASE + path,
                wait_until="domcontentloaded",
                timeout=60000
            )

            page.wait_for_timeout(5000)

            url = urlsplit(page.url)

            if (
                url.scheme != "https"
                or url.hostname != "tg.mofidonline.com"
                or url.port not in (None, 443)
                or url.path.rstrip("/") != path
            ):
                raise RuntimeError("SESSION OR LOCATION INVALID")

            data = page.evaluate("""
            () => {
                const visible = e =>
                    !!e.getClientRects().length;

                return {
                    date_fields: [
                        ...document.querySelectorAll("input")
                    ].filter(visible).map(e => ({
                        id: e.id,
                        type: e.type,
                        value: /^[0-9۰-۹٠-٩/\\-\\s]*$/.test(e.value)
                            ? e.value : "[REDACTED]",
                        placeholder: e.placeholder,
                        min: e.min,
                        max: e.max,
                        maxlength: e.maxLength,
                        readonly: e.readOnly,
                        label: [...(e.labels || [])]
                            .map(l => l.innerText)
                            .join(" ")
                    })),
                    controls: [
                        ...document.querySelectorAll("button")
                    ].filter(visible).map(e => ({
                        text: (e.innerText || "").trim(),
                        disabled: e.disabled
                    })).filter(e => [
                        "جستجو",
                        "فیلتر",
                        "اکسل",
                        "تاریخ"
                    ].some(k => e.text.includes(k)))
                };
            }
            """)

            output("FILTERS:", data)

            date = page.get_by_label(
                "از تاریخ",
                exact=True
            )

            if date.count() == 1:

                date.click(timeout=10000)
                page.wait_for_timeout(1000)

                calendar = page.evaluate("""
                () => [...document.querySelectorAll(
                    '[role="dialog"], [role="grid"], [role="listbox"]'
                )]
                .filter(e => e.getClientRects().length)
                .map(e => ({
                    role: e.getAttribute("role"),
                    class: typeof e.className === "string"
                        ? e.className : "",
                    controls: [...e.querySelectorAll(
                        'button, select'
                    )].slice(0, 40).map(b => ({
                        label: (
                            b.innerText ||
                            b.getAttribute("aria-label") ||
                            ""
                        ).trim(),
                        disabled: b.disabled
                    }))
                }))
                """)

                output("CALENDAR STRUCTURE:", calendar)

                page.keyboard.press("Escape")

    finally:
        context.close()

print("\n========== COMPLETED ==========")
