import os
import json
import shutil
import zipfile
import tempfile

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

KNOWN_HEADERS = [
    "نماد", "تعداد", "قیمت", "ارزش",
    "سود", "زیان", "تاریخ", "زمان",
    "شرح", "مانده", "بدهکار", "بستانکار",
    "مبلغ", "وضعیت", "نوع", "حجم",
    "کارمزد", "خرید", "فروش", "ردیف"
]

def identify_format(path):

    with path.open("rb") as stream:
        sample = stream.read(4096)

    if zipfile.is_zipfile(path):

        with zipfile.ZipFile(path) as archive:

            if "xl/workbook.xml" in archive.namelist():
                return ".xlsx"

        return "UNKNOWN_ZIP"

    if sample.startswith(
        bytes.fromhex("D0CF11E0A1B11AE1")
    ):
        return ".xls"

    for encoding in (
        "utf-8-sig",
        "utf-16",
        "cp1256"
    ):

        try:
            text = sample.decode(encoding)

            if "<html" in text.lower():
                return ".html"

            if "," in text or ";" in text or "\t" in text:
                return ".csv"

        except UnicodeError:
            continue

    return "UNKNOWN"

def inspect_reports():

    print("\n========== REPORT HEADERS ==========")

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
            print(category.upper(), ": NO XLSX FILE")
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
                print("TOTAL ROWS:", sheet.max_row)
                print("TOTAL COLUMNS:", sheet.max_column)

                for index, row in enumerate(
                    sheet.iter_rows(
                        min_row=1,
                        max_row=min(15, sheet.max_row),
                        values_only=True
                    ),
                    start=1
                ):

                    matches = []

                    for column, cell in enumerate(
                        row, start=1
                    ):

                        if not isinstance(cell, str):
                            continue

                        value = cell.strip()

                        if len(value) > 60 or ":" in value:
                            continue

                        if any(
                            word in value
                            for word in KNOWN_HEADERS
                        ):
                            matches.append({
                                "column": column,
                                "header": value
                            })

                    if len(matches) >= 3:

                        print("HEADER CANDIDATE ROW:", index)

                        print(json.dumps(
                            matches,
                            ensure_ascii=False
                        ))

                        break

                else:
                    print("HEADER ROW: NOT IDENTIFIED")

        finally:
            wb.close()

from run_telemetry import Run
telemetry_dir = Path.home() / "refresh" / "performance"
telemetry_dir.mkdir(mode=0o700, exist_ok=True)
run = Run(telemetry_dir, os.environ.get("ATLAS_RUN_ID"))
run.sample(0, 1)
success = False

with tempfile.TemporaryDirectory(
    prefix="portfolio-final-", dir=WORK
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
            viewport={"width": 1600, "height": 1000},
            timeout=60000
        )

        try:

            page = (
                context.pages[0]
                if context.pages else context.new_page()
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
                    "AUTHENTICATION OR LOCATION INVALID"
                )

            print("HTTP:", response.status if response else None)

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
                    "EXPORT BUTTON NOT UNIQUE"
                )

            if not button.is_enabled():
                raise RuntimeError(
                    "EXPORT BUTTON DISABLED"
                )

            print("EXPORT BUTTON: READY")

            try:

                button.click(timeout=15000)

            except TimeoutError:

                print("CLICK TIMEOUT: CHECKING DOWNLOAD")

            for _ in range(30):

                if downloads:
                    break

                page.wait_for_timeout(1000)

            if not downloads:
                raise RuntimeError("NO DOWNLOAD EVENT")

            print("DOWNLOAD EVENT: PASS")

            download = downloads[0]

            suffix = Path(
                download.suggested_filename
            ).suffix.lower()

            print("SUGGESTED EXTENSION:", suffix)

            failure = download.failure()

            print(
                "DOWNLOAD FAILURE:",
                str(failure)[:200] if failure else "NONE"
            )

            if failure:
                raise RuntimeError("DOWNLOAD FAILED")

            source = download.path()

            print("SOURCE EXISTS:", source.is_file())

            if not source.is_file():
                raise RuntimeError("SOURCE FILE MISSING")

            print("SOURCE SIZE:", source.stat().st_size)

            actual_format = identify_format(source)

            print("ACTUAL FORMAT:", actual_format)

            if actual_format not in (
                ".xlsx", ".xls", ".csv", ".html"
            ):
                raise RuntimeError("UNKNOWN FILE FORMAT")

            stamp = datetime.now().strftime(
                "%Y%m%d-%H%M%S"
            )

            destination = REPORTS / (
                "portfolio-" + stamp + actual_format
            )

            temporary = destination.with_suffix(".part")

            shutil.copyfile(source, temporary)
            temporary.chmod(0o600)
            temporary.replace(destination)

            if actual_format == ".xlsx":

                workbook = load_workbook(
                    destination,
                    read_only=True,
                    data_only=True
                )

                workbook.close()

            print("SAVED FILE:", destination.name)
            print("SAVED SIZE:", destination.stat().st_size)
            print("PORTFOLIO EXPORT: PASS")

            success = True
            run.sample(1, 1)

            # Read options via confirmed route in existing context; never authenticate.
            try:
                from options_context_provider import capture_context
                capture_context(context, Path.home() / "refresh", owner=os.geteuid(), page=page)
            except Exception as exc:
                print("OPTIONS STATUS ERROR:", type(exc).__name__)

        except Exception as exc:

            print("ERROR TYPE:", type(exc).__name__)

            if isinstance(exc, RuntimeError):
                print("ERROR DETAIL:", str(exc)[:300])

            print("PORTFOLIO EXPORT: FAIL")

        finally:

            context.close()

inspect_reports()

run.sample(int(success), 1, "COMPLETED" if success else "FAILED")
if not success:
    raise SystemExit(1)

print("\n========== COMPLETED ==========")
