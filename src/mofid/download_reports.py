import os
import json
import shutil
import zipfile
import tempfile

from pathlib import Path
from datetime import datetime
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from openpyxl import load_workbook

os.umask(0o077)

BASE = "https://tg.mofidonline.com"

COMMON = Path.home() / "snap/chromium/common"
PROFILE = COMMON / "mofid-auth"
WORK = COMMON / "download-work"
REPORTS = Path.home() / "reports"

STAMP = datetime.now().strftime("%Y%m%d-%H%M%S")

def trusted(url):
    p = urlsplit(url)
    return (
        p.scheme == "https"
        and p.hostname == "tg.mofidonline.com"
        and p.port in (None, 443)
    )

def verify_excel(path):

    if not zipfile.is_zipfile(path):
        raise RuntimeError("INVALID XLSX FILE")

    with zipfile.ZipFile(path) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("CORRUPTED XLSX FILE")

        if "xl/workbook.xml" not in archive.namelist():
            raise RuntimeError("INVALID WORKBOOK")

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

        print("EXCEL VALIDATION: PASS")

    finally:
        workbook.close()

def export_report(page, name, path):

    print(
        "\n========== EXPORT:",
        name,
        "==========",
        flush=True
    )

    response = page.goto(
        BASE + path,
        wait_until="domcontentloaded",
        timeout=60000
    )

    page.wait_for_timeout(5000)

    if not trusted(page.url):
        raise RuntimeError("AUTHENTICATION REQUIRED")

    print("HTTP:", response.status if response else None)

    button = page.get_by_role(
        "button",
        name="خروجی اکسل",
        exact=True
    )

    button.wait_for(
        state="visible",
        timeout=20000
    )

    if button.count() != 1:
        raise RuntimeError("EXPORT BUTTON NOT UNIQUE")

    if not button.is_enabled():
        raise RuntimeError("EXPORT BUTTON DISABLED")

    print("EXPORT BUTTON: READY", flush=True)

    with page.expect_download(timeout=60000) as event:

        button.click(timeout=15000)

    download = event.value

    print("DOWNLOAD EVENT: PASS", flush=True)

    suffix = Path(
        download.suggested_filename
    ).suffix.lower()

    print("FILE EXTENSION:", suffix)

    if suffix != ".xlsx":
        download.cancel()
        raise RuntimeError("UNEXPECTED FILE FORMAT")

    failure = download.failure()

    if failure:
        print("DOWNLOAD FAILURE:", failure)
        raise RuntimeError("BROWSER DOWNLOAD FAILED")

    print("BROWSER DOWNLOAD: COMPLETE")

    source = download.path()

    print("SOURCE EXISTS:", source.exists())

    if not source.is_file():
        raise RuntimeError("DOWNLOADED FILE NOT ACCESSIBLE")

    print("SOURCE SIZE:", source.stat().st_size)

    destination = REPORTS / (
        name + "-" + STAMP + ".xlsx"
    )

    temporary = destination.with_suffix(".part")

    try:
        shutil.copyfile(source, temporary)
        temporary.chmod(0o600)

        verify_excel(temporary.open("rb").name
                     if False else temporary.with_suffix(".xlsx")
                     ) if False else None

        if not zipfile.is_zipfile(temporary):
            raise RuntimeError("INVALID DOWNLOADED FILE")

        temporary.replace(destination)

        verify_excel(destination)

    except Exception:
        temporary.unlink(missing_ok=True)
        destination.unlink(missing_ok=True)
        raise

    print("SAVED FILE:", destination.name)
    print("SAVED SIZE:", destination.stat().st_size)
    print("EXPORT: PASS")

    return True

results = {}

with tempfile.TemporaryDirectory(
    prefix="report-", dir=WORK
) as work_dir:

    work_dir = Path(work_dir)

    with sync_playwright() as p:

        context = p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE),
            executable_path="/snap/bin/chromium",
            headless=True,
            chromium_sandbox=True,
            ignore_https_errors=False,
            accept_downloads=True,
            downloads_path=str(work_dir),
            artifacts_dir=str(work_dir),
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

            for name, path in [
                ("portfolio", "/portfolio"),
                ("transactions", "/transactions"),
                ("trades", "/reports")
            ]:

                try:
                    results[name] = (
                        export_report(page, name, path)
                    )

                except Exception as exc:

                    results[name] = False

                    print(
                        "ERROR TYPE:",
                        type(exc).__name__
                    )

                    print(
                        "ERROR DETAIL:",
                        str(exc).splitlines()[0][:300]
                    )

                    print(
                        "WORK FILE COUNT:",
                        len(list(work_dir.iterdir()))
                    )

        finally:
            context.close()

print("\n========== FINAL RESULTS ==========")

for name, success in results.items():
    print(name.upper() + ":",
          "PASS" if success else "FAIL")

if not all(results.values()):
    print("STATUS: PARTIAL OR FAILED EXPORT")
    raise SystemExit(1)

print("STATUS: ALL REPORTS EXPORTED")
