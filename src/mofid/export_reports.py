import os
import json
import zipfile

from pathlib import Path
from datetime import datetime
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from openpyxl import load_workbook

os.umask(0o077)

BASE = "https://tg.mofidonline.com"

PROFILE = (
    Path.home()
    / "snap/chromium/common/mofid-auth"
)

REPORTS = Path.home() / "reports"

STAMP = datetime.now().strftime("%Y%m%d-%H%M%S")

def trusted(url):
    p = urlsplit(url)
    return (
        p.scheme == "https"
        and p.hostname == "tg.mofidonline.com"
        and p.port in (None, 443)
    )

def navigate(page, path):

    response = page.goto(
        BASE + path,
        wait_until="domcontentloaded",
        timeout=60000
    )

    page.wait_for_timeout(3000)

    if not trusted(page.url):
        raise RuntimeError("AUTHENTICATION_REQUIRED")

    print("HTTP:", response.status if response else None)
    print("PATH:", urlsplit(page.url).path)

def inspect_excel(path):

    print("FILE SIZE:", path.stat().st_size)

    if not zipfile.is_zipfile(path):
        print("STATUS: NOT_XLSX_FORMAT")
        return

    workbook = load_workbook(
        path,
        read_only=True,
        data_only=True
    )

    try:
        for sheet in workbook.worksheets:

            print("SHEET:", sheet.title)
            print("ROWS:", sheet.max_row)
            print("COLUMNS:", sheet.max_column)

    finally:
        workbook.close()

def export_report(page, name, path):

    print("\n========== EXPORT:", name, "==========")

    navigate(page, path)

    button = page.get_by_text(
        "خروجی اکسل",
        exact=True
    ).filter(visible=True)

    button.first.wait_for(
        state="visible",
        timeout=30000
    )

    if button.count() != 1:
        print("STATUS: EXPORT CONTROL NOT UNIQUE")
        return

    with page.expect_download(timeout=60000) as info:
        button.click(timeout=15000)

    download = info.value

    suffix = Path(
        download.suggested_filename
    ).suffix.lower()

    if suffix not in (".xlsx", ".xls", ".csv"):
        print("STATUS: UNEXPECTED FILE FORMAT")
        download.cancel()
        return

    destination = REPORTS / (
        name + "-" + STAMP + suffix
    )

    download.save_as(destination)

    os.chmod(destination, 0o600)

    print("DOWNLOAD: PASS")
    print("FILE:", destination.name)

    if suffix == ".xlsx":
        inspect_excel(destination)
    else:
        print("FORMAT:", suffix)
        print("FILE SIZE:", destination.stat().st_size)

def inspect_navigation(page):

    print("\n========== REPORT NAVIGATION ==========")

    navigate(page, "/")

    result = page.evaluate("""
    () => [...document.querySelectorAll("a")]
        .filter(e => e.getClientRects().length)
        .map(e => ({
            label: (e.innerText || "").trim(),
            href: e.getAttribute("href") || ""
        }))
        .filter(e => [
            "معاملات سهام",
            "گزارشات",
            "پرتفوی",
            "گردش حساب"
        ].includes(e.label))
    """)

    for item in result:

        print(json.dumps({
            "label": item["label"],
            "path": urlsplit(item["href"]).path
        }, ensure_ascii=False))

def inspect_dates(page):

    print("\n========== TRANSACTION DATE FILTERS ==========")

    navigate(page, "/transactions")

    fields = page.evaluate("""
    () => [...document.querySelectorAll("input")]
        .filter(e => e.getClientRects().length)
        .map(e => ({
            id: e.id,
            name: e.name,
            type: e.type,
            readonly: e.readOnly,
            label: [...(e.labels || [])]
                .map(l => l.innerText)
                .join(" ")
        }))
    """)

    print(json.dumps(
        fields,
        indent=2,
        ensure_ascii=False
    ))

with sync_playwright() as p:

    context = p.chromium.launch_persistent_context(
        user_data_dir=str(PROFILE),
        executable_path="/snap/bin/chromium",
        headless=True,
        chromium_sandbox=True,
        ignore_https_errors=False,
        accept_downloads=True,
        viewport={"width": 1600, "height": 1000},
        timeout=60000
    )

    try:

        page = (
            context.pages[0]
            if context.pages
            else context.new_page()
        )

        inspect_navigation(page)

        for name, path in [
            ("portfolio", "/portfolio"),
            ("transactions", "/transactions")
        ]:

            try:
                export_report(page, name, path)

            except Exception as exc:
                print(
                    "EXPORT ERROR:",
                    name,
                    type(exc).__name__
                )

        inspect_dates(page)

    finally:
        context.close()

print("\n========== COMPLETED ==========")
