import os
import json
import shutil
import tempfile
import zipfile

from pathlib import Path
from datetime import datetime
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from playwright.sync_api import TimeoutError
from openpyxl import load_workbook

os.umask(0o077)

COMMON = Path.home() / "snap/chromium/common"
PROFILE = COMMON / "mofid-auth"
WORK = COMMON / "download-work"
REPORTS = Path.home() / "reports"

TARGET = "https://tg.mofidonline.com/portfolio"

def inspect_reports():

    print("\n========== REPORT STRUCTURE ==========")

    for category in (
        "portfolio",
        "transactions",
        "trades"
    ):

        files = sorted(
            REPORTS.glob(category + "-*.xlsx"),
            key=lambda f: f.stat().st_mtime,
            reverse=True
        )

        if not files:
            print(category.upper(), ": MISSING")
            continue

        file = files[0]

        print("\nREPORT:", category.upper())
        print("FILE:", file.name)

        wb = load_workbook(
            file,
            read_only=True,
            data_only=True
        )

        try:
            for sheet in wb.worksheets:

                print("SHEET:", sheet.title)
                print("ROWS:", sheet.max_row)
                print("COLUMNS:", sheet.max_column)

                headers = next(
                    sheet.iter_rows(
                        min_row=1,
                        max_row=1,
                        values_only=True
                    ),
                    ()
                )

                print(
                    "HEADERS:",
                    json.dumps(
                        list(headers),
                        ensure_ascii=False,
                        default=str
                    )
                )
        finally:
            wb.close()

success = False

with tempfile.TemporaryDirectory(
    prefix="portfolio-", dir=WORK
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

            print("========== OPEN PORTFOLIO ==========")

            response = page.goto(
                TARGET,
                wait_until="domcontentloaded",
                timeout=60000
            )

            page.wait_for_timeout(5000)

            url = urlsplit(page.url)

            if (
                url.scheme != "https"
                or url.hostname != "tg.mofidonline.com"
                or url.port not in (None, 443)
                or url.path.rstrip("/") != "/portfolio"
            ):
                raise RuntimeError(
                    "Unexpected portfolio location"
                )

            print(
                "HTTP:",
                response.status if response else None
            )

            downloads = []

            page.on(
                "download",
                lambda d: downloads.append(d)
            )

            button = page.get_by_role(
                "button",
                name="خروجی اکسل",
                exact=True
            )

            button.wait_for(
                state="visible",
                timeout=30000
            )

            if button.count() != 1:
                raise RuntimeError(
                    "Export button not unique"
                )

            if not button.is_enabled():
                raise RuntimeError(
                    "Export button disabled"
                )

            print("EXPORT BUTTON: READY")
            print("========== REQUEST EXPORT ==========")

            try:
                button.click(timeout=15000)

            except TimeoutError:
                print(
                    "CLICK TIMEOUT: "
                    "Checking download event independently"
                )

            for _ in range(30):

                if downloads:
                    break

                page.wait_for_timeout(1000)

            if not downloads:
                raise RuntimeError(
                    "No download event received"
                )

            print("DOWNLOAD EVENT: PASS")

            download = downloads[0]

            if (
                Path(download.suggested_filename)
                .suffix.lower() != ".xlsx"
            ):
                raise RuntimeError(
                    "Unexpected file extension"
                )

            failure = download.failure()

            if failure:
                raise RuntimeError(
                    "Browser download failed"
                )

            source = download.path()

            if not source.is_file():
                raise RuntimeError(
                    "Download file not accessible"
                )

            if not zipfile.is_zipfile(source):
                raise RuntimeError(
                    "Invalid Excel format"
                )

            with zipfile.ZipFile(source) as archive:

                if archive.testzip() is not None:
                    raise RuntimeError(
                        "Corrupted Excel file"
                    )

                if "xl/workbook.xml" not in archive.namelist():
                    raise RuntimeError(
                        "Workbook not found"
                    )

            stamp = datetime.now().strftime(
                "%Y%m%d-%H%M%S"
            )

            destination = REPORTS / (
                "portfolio-" + stamp + ".xlsx"
            )

            shutil.copyfile(source, destination)
            destination.chmod(0o600)

            print("SAVED FILE:", destination.name)
            print("FILE SIZE:", destination.stat().st_size)
            print("PORTFOLIO EXPORT: PASS")

            success = True

        except Exception as exc:

            print("ERROR TYPE:", type(exc).__name__)
            print("PORTFOLIO EXPORT: FAIL")

        finally:
            context.close()

inspect_reports()

if not success:
    raise SystemExit(1)

print("\n========== ALL CHECKS COMPLETED ==========")
