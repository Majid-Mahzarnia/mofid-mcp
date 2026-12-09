import os
import json

from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

os.umask(0o077)

BASE = "https://tg.mofidonline.com"
PROFILE = Path.home() / "snap/chromium/common/mofid-auth"
REPORTS = Path.home() / "reports"

def safe_url(url):
    p = urlsplit(url)
    return {
        "host": p.hostname,
        "path": p.path
    }

def trusted(url):
    p = urlsplit(url)
    return (
        p.scheme == "https"
        and p.hostname == "tg.mofidonline.com"
        and p.port in (None, 443)
    )

def output(label, data):
    print(label, json.dumps(
        data, ensure_ascii=False
    ), flush=True)

def inspect_structure(page):

    return page.evaluate("""
    () => {
        const visible = e =>
            !!e.getClientRects().length;

        const buttons = [
            ...document.querySelectorAll(
                'button, a, [role="button"]'
            )
        ].filter(visible).map(e => ({
            tag: e.tagName,
            text: (e.innerText || "").trim(),
            title: e.getAttribute("title"),
            aria: e.getAttribute("aria-label"),
            disabled:
                !!e.disabled ||
                e.getAttribute("aria-disabled") === "true"
        })).filter(e => {
            const s = [
                e.text, e.title, e.aria
            ].join(" ");

            return [
                "اکسل", "خروجی", "گزارش",
                "جستجو", "فیلتر", "دانلود",
                "تاریخ", "معاملات"
            ].some(k => s.includes(k));
        });

        const fields = [
            ...document.querySelectorAll("input, select")
        ].filter(visible).map(e => ({
            id: e.id,
            type: e.type,
            readonly: e.readOnly,
            label: [...(e.labels || [])]
                .map(l => l.innerText)
                .join(" "),
            has_value: !!e.value
        }));

        const grids = [
            ...document.querySelectorAll(
                'table, [role="table"], [role="grid"], [role="row"], [role="columnheader"]'
            )
        ].filter(visible);

        return {
            buttons,
            fields,
            grid_elements: grids.length,
            visible_div_count:
                [...document.querySelectorAll("div")]
                .filter(visible).length,
            ready_state: document.readyState
        };
    }
    """)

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
            if context.pages else context.new_page()
        )

        for section, path in [
            ("PORTFOLIO", "/portfolio"),
            ("TRANSACTIONS", "/transactions"),
            ("REPORTS", "/reports")
        ]:

            print(
                "\n========== " + section + " ==========",
                flush=True
            )

            try:
                response = page.goto(
                    BASE + path,
                    wait_until="domcontentloaded",
                    timeout=30000
                )

                page.wait_for_timeout(5000)

                if not trusted(page.url):
                    print("STATUS: AUTHENTICATION REQUIRED")
                    break

                print("HTTP:", response.status if response else None)

                output("STRUCTURE:", inspect_structure(page))

                candidates = page.get_by_text(
                    "خروجی اکسل", exact=True
                )

                visible = [
                    item for item in candidates.all()
                    if item.is_visible()
                ]

                print("EXPORT MATCHES:", len(visible))

                if len(visible) != 1:
                    print("STATUS: EXPORT CONTROL NOT UNIQUE")
                    continue

                button = visible[0]

                print("EXPORT ENABLED:", button.is_enabled())

                if not button.is_enabled():
                    print("STATUS: EXPORT DISABLED")
                    continue

                if button.evaluate("""
                    e => !!e.closest(
                        '[disabled], [aria-disabled="true"]'
                    )
                """):
                    print("STATUS: EXPORT PARENT DISABLED")
                    continue

                events = []
                downloads = []

                def on_response(response):

                    if response.request.resource_type not in (
                        "xhr", "fetch", "document"
                    ):
                        return

                    events.append({
                        "url": safe_url(response.url),
                        "method": response.request.method,
                        "status": response.status,
                        "content_type":
                            response.headers.get("content-type", ""),
                        "has_attachment":
                            "attachment" in response.headers.get(
                                "content-disposition", ""
                            ).lower()
                    })

                def on_download(download):
                    downloads.append(download)
                    print("DOWNLOAD EVENT: DETECTED", flush=True)

                def on_error(error):
                    events.append({
                        "event": "javascript_error"
                    })

                page.on("response", on_response)
                page.on("download", on_download)
                page.on("pageerror", on_error)

                try:

                    print("CLICKING EXPORT", flush=True)

                    button.click(timeout=10000)

                    for i in range(15):

                        page.wait_for_timeout(1000)

                        if downloads:
                            break

                    for download in downloads:

                        suffix = Path(
                            download.suggested_filename
                        ).suffix.lower()

                        if suffix not in (
                            ".xlsx", ".xls", ".csv"
                        ):
                            print("UNEXPECTED FORMAT:", suffix)
                            download.cancel()
                            continue

                        target = REPORTS / (
                            section.lower() + "-diagnostic" + suffix
                        )

                        download.save_as(target)
                        target.chmod(0o600)

                        print("DOWNLOAD: PASS")
                        print("FORMAT:", suffix)
                        print("SIZE:", target.stat().st_size)

                    if not downloads:
                        print("STATUS: NO DOWNLOAD EVENT")

                    output("NETWORK EVENTS:", events[:80])

                    print("OPEN PAGES:", len(context.pages))

                    output(
                        "FINAL LOCATION:",
                        safe_url(page.url)
                    )

                    output(
                        "FINAL STRUCTURE:",
                        inspect_structure(page)
                    )

                except Exception as exc:

                    print(
                        "EXPORT ERROR TYPE:",
                        type(exc).__name__
                    )

                    output("NETWORK EVENTS:", events[:80])

                    output(
                        "CURRENT LOCATION:",
                        safe_url(page.url)
                    )

                finally:

                    page.remove_listener(
                        "response", on_response
                    )

                    page.remove_listener(
                        "download", on_download
                    )

                    page.remove_listener(
                        "pageerror", on_error
                    )

            except Exception as exc:

                print(
                    "SECTION ERROR:",
                    type(exc).__name__
                )

    finally:
        context.close()

print("\n========== DIAGNOSTIC COMPLETED ==========")
