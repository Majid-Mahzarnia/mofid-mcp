import os
import re
import json
import shutil
import zipfile
import tempfile

from pathlib import Path
from datetime import datetime
from urllib.parse import urlsplit
from collections import Counter
from playwright.sync_api import sync_playwright
from openpyxl import load_workbook

os.umask(0o077)

BASE = "https://tg.mofidonline.com"
COMMON = Path.home() / "snap/chromium/common"
PROFILE = COMMON / "mofid-auth"
WORK = COMMON / "download-work"
REPORTS = Path.home() / "reports/history"

from account_storage import get_start_date
from account_reconciliation import (
    choose_start,
    register_export
)

def normalize(value):

    if value is None:
        return ""

    return str(value).strip().translate(
        str.maketrans(
            "يكة۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
            "یکه01234567890123456789"
        )
    )

def persian_digits(value):

    return value.translate(
        str.maketrans(
            "0123456789",
            "۰۱۲۳۴۵۶۷۸۹"
        )
    )

def trusted(url, path):

    p = urlsplit(url)

    return (
        p.scheme == "https"
        and p.hostname == "tg.mofidonline.com"
        and p.port in (None, 443)
        and p.path.rstrip("/") == path
    )

def show_messages(page):

    alerts = page.locator(
        '[role="alert"], '
        '.alert-danger, '
        '.alert-warning, '
        '.MuiAlert-message'
    )

    for item in alerts.all():

        if not item.is_visible():
            continue

        message = item.inner_text().strip()

        if message:
            print("SERVER MESSAGE:", message[:250])

def inspect_report(file):

    if not zipfile.is_zipfile(file):
        raise RuntimeError("INVALID XLSX")

    wb = load_workbook(
        file,
        read_only=True,
        data_only=True
    )

    try:

        for sheet in wb.worksheets:

            rows = list(sheet.values)

            if len(rows) < 2:
                raise RuntimeError("REPORT HAS NO HEADERS")

            headers = [
                normalize(v)
                for v in rows[1]
            ]

            print("SHEET:", sheet.title)

            print("HEADERS:", json.dumps(
                headers,
                ensure_ascii=False
            ))

            if "تاریخ" not in headers:
                raise RuntimeError("DATE COLUMN MISSING")

            date_index = headers.index("تاریخ")

            valid_rows = []
            dates = []

            for row in rows[2:]:

                value = normalize(
                    row[date_index]
                )

                match = re.search(
                    r"(\d{4})[/\-](\d{1,2})[/\-](\d{1,2})",
                    value
                )

                if not match:
                    continue

                dates.append(
                    tuple(map(int, match.groups()))
                )

                valid_rows.append(row)

            print("DATED RECORDS:", len(dates))

            if dates:

                print(
                    "EARLIEST:",
                    "%04d/%02d/%02d" % min(dates)
                )

                print(
                    "LATEST:",
                    "%04d/%02d/%02d" % max(dates)
                )

            if "وضعیت" in headers:

                index = headers.index("وضعیت")

                counts = Counter(
                    normalize(row[index])
                    for row in valid_rows
                )

                print("ORDER STATUS:", json.dumps(
                    dict(counts),
                    ensure_ascii=False
                ))

    finally:
        wb.close()

def export_history(page, category, path):

    START_DATE = choose_start(
        category,
        get_start_date(category)
    )

    print(
        "\n========== " + category.upper() + " ==========",
        flush=True
    )

    response = page.goto(
        BASE + path,
        wait_until="domcontentloaded",
        timeout=60000
    )

    page.wait_for_timeout(5000)

    if not trusted(page.url, path):
        raise RuntimeError("AUTHENTICATION REQUIRED")

    print("HTTP:", response.status if response else None)

    start = page.get_by_label(
        "از تاریخ",
        exact=True
    )

    end = page.get_by_label(
        "تا تاریخ",
        exact=True
    )

    if start.count() != 1 or end.count() != 1:
        raise RuntimeError("DATE FILTER NOT UNIQUE")

    original_start = start.input_value()
    original_end = end.input_value()

    print(
        "ORIGINAL START:",
        normalize(original_start)
    )

    print(
        "ORIGINAL END:",
        normalize(original_end)
    )

    start.fill(persian_digits(START_DATE))
    start.press("Tab")

    page.wait_for_timeout(1000)

    page.keyboard.press("Escape")

    actual_start = normalize(
        start.input_value()
    )

    print("REQUESTED START:", START_DATE)
    print("ACTUAL START:", actual_start)
    print("ACTUAL END:", normalize(end.input_value()))

    if actual_start != START_DATE:
        raise RuntimeError("DATE FILTER REJECTED")

    search = page.get_by_role(
        "button",
        name="جستجو",
        exact=True
    )

    if search.count() != 1:
        raise RuntimeError("SEARCH BUTTON NOT UNIQUE")

    if not search.is_enabled():
        raise RuntimeError("SEARCH BUTTON DISABLED")

    print("========== APPLY DATE FILTER ==========")

    search.click(timeout=15000)

    page.wait_for_timeout(5000)

    show_messages(page)

    if normalize(start.input_value()) != START_DATE:
        raise RuntimeError("START DATE CHANGED")

    if normalize(end.input_value()) != normalize(original_end):
        raise RuntimeError("END DATE CHANGED")

    print("DATE FILTER: ACCEPTED BY UI")

    button = page.get_by_role(
        "button",
        name="خروجی اکسل",
        exact=True
    )

    if button.count() != 1:
        raise RuntimeError("EXPORT BUTTON NOT UNIQUE")

    if not button.is_enabled():
        raise RuntimeError("EXPORT BUTTON DISABLED")

    print("========== DOWNLOAD HISTORY ==========")

    with page.expect_download(timeout=90000) as event:

        button.click(timeout=20000)

    download = event.value

    if download.failure():
        raise RuntimeError("DOWNLOAD FAILED")

    source = download.path()

    if not source.is_file():
        raise RuntimeError("DOWNLOADED FILE NOT FOUND")

    if not zipfile.is_zipfile(source):
        raise RuntimeError("INVALID DOWNLOAD FORMAT")

    stamp = datetime.now().strftime(
        "%Y%m%d-%H%M%S"
    )

    destination = REPORTS / (
        category + "-history-" + stamp + ".xlsx"
    )

    temporary = destination.with_suffix(".part")

    shutil.copyfile(source, temporary)
    temporary.chmod(0o600)
    temporary.replace(destination)

    print("SAVED FILE:", destination.name)
    print("FILE SIZE:", destination.stat().st_size)

    inspect_report(destination)

    register_export(
        category,
        destination.name,
        START_DATE,
        normalize(end.input_value())
    )

    print("HISTORY EXPORT: PASS")

from run_telemetry import Run
telemetry_dir = Path.home() / "refresh" / "performance"
telemetry_dir.mkdir(mode=0o700, exist_ok=True)
run = Run(telemetry_dir, os.environ.get("ATLAS_RUN_ID"), engine="History Export")
run.sample(0, 2)
results = {}

with tempfile.TemporaryDirectory(
    prefix="history-", dir=WORK
) as work_dir:

    with sync_playwright() as p:

        context = p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE),
            executable_path="/snap/bin/chromium",
            headless=True,
            chromium_sandbox=True,
            ignore_https_errors=False,
            accept_downloads=True,
            downloads_path=work_dir,
            artifacts_dir=work_dir,
            viewport={
                "width": 1600,
                "height": 1000
            },
            timeout=60000
        )

        try:

            page = (
                context.pages[0]
                if context.pages
                else context.new_page()
            )

            for category, path in [
                ("transactions", "/transactions"),
                ("trades", "/reports")
            ]:

                try:

                    export_history(
                        page,
                        category,
                        path
                    )

                    results[category] = True
                    run.sample(sum(results.values()), 2)

                except Exception as exc:

                    results[category] = False

                    print(
                        "ERROR TYPE:",
                        type(exc).__name__
                    )

                    if isinstance(exc, RuntimeError):
                        print("ERROR:", str(exc)[:200])

                    show_messages(page)

        finally:
            context.close()

print("\n========== FINAL RESULTS ==========")

for category, result in results.items():

    print(
        category.upper() + ":",
        "PASS" if result else "FAIL"
    )

run.sample(sum(results.values()), 2, "COMPLETED" if len(results)==2 and all(results.values()) else "FAILED")
if len(results) != 2 or not all(results.values()):
    raise SystemExit(1)

print("STATUS: HISTORY EXPORT COMPLETED")
