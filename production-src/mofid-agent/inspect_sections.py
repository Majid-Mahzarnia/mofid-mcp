import os
import json

from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

os.umask(0o077)

TARGET = "https://tg.mofidonline.com/"

PROFILE = (
    Path.home()
    / "snap/chromium/common/mofid-auth"
)

SECTIONS = [
    "پرتفوی",
    "معاملات",
    "گردش حساب",
    "گزارش"
]

def trusted(url):
    p = urlsplit(url)
    return (
        p.scheme == "https"
        and p.hostname == "tg.mofidonline.com"
        and p.port in (None, 443)
    )

def safe_url(url):
    p = urlsplit(url)
    return {
        "host": p.hostname,
        "path": p.path
    }

def inspect_frame(frame):

    if not trusted(frame.url):
        return {
            "location": safe_url(frame.url),
            "status": "SKIPPED_EXTERNAL_FRAME"
        }

    result = frame.evaluate("""
    () => {
        const visible = e =>
            !!e.getClientRects().length;

        const clean = s =>
            (s || "").trim().slice(0, 100);

        const tables = [
            ...document.querySelectorAll("table")
        ].filter(visible).map(t => ({
            headers: [
                ...t.querySelectorAll("thead th, thead td")
            ].map(e => clean(e.innerText)),
            row_count:
                t.querySelectorAll("tbody tr").length
        }));

        const grids = [
            ...document.querySelectorAll(
                '[role="grid"], .ag-root, .k-grid, .dx-datagrid'
            )
        ].filter(visible).map(g => ({
            headers: [
                ...g.querySelectorAll(
                    '[role="columnheader"], .ag-header-cell-text'
                )
            ].map(e => clean(e.innerText)),
            row_count:
                g.querySelectorAll('[role="row"]').length
        }));

        const fields = [
            ...document.querySelectorAll(
                'input, select'
            )
        ].filter(visible).map(e => ({
            tag: e.tagName,
            type: e.type || "",
            placeholder: clean(e.placeholder),
            label: clean(
                [...(e.labels || [])]
                .map(l => l.innerText)
                .join(" ")
            )
        }));

        const actions = [
            ...document.querySelectorAll(
                'button, a, [role="tab"]'
            )
        ].filter(visible).map(e => clean(
            e.innerText ||
            e.getAttribute("title") ||
            e.getAttribute("aria-label")
        )).filter(t =>
            [
                "تاریخ", "فیلتر", "جستجو",
                "خروجی", "اکسل", "گزارش",
                "پرتفوی", "گردش", "معاملات",
                "نمایش", "صفحه", "دوره"
            ].some(k => t.includes(k))
        );

        return {
            table_count: tables.length,
            tables: tables.slice(0, 20),
            grid_count: grids.length,
            grids: grids.slice(0, 20),
            fields: fields.slice(0, 40),
            actions: [...new Set(actions)].slice(0, 40)
        };
    }
    """)

    result["location"] = safe_url(frame.url)

    return result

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
        page = (
            context.pages[0]
            if context.pages
            else context.new_page()
        )

        page.goto(
            TARGET,
            wait_until="domcontentloaded",
            timeout=60000
        )

        page.wait_for_timeout(5000)

        if not trusted(page.url):
            print("STATUS: AUTHENTICATION REQUIRED")
            raise SystemExit(1)

        print("PASS: SESSION ACTIVE")

        print("\n========== NAVIGATION LINKS ==========")

        links = page.evaluate("""
        () => {
            const keywords = [
                "پرتفوی",
                "معاملات",
                "گردش حساب",
                "گزارش"
            ];

            return [...document.querySelectorAll('a')]
                .filter(e => e.getClientRects().length)
                .map(e => ({
                    label: (
                        e.innerText ||
                        e.getAttribute("title") ||
                        e.getAttribute("aria-label") ||
                        ""
                    ).trim(),
                    href: e.getAttribute("href")
                }))
                .filter(e =>
                    keywords.includes(e.label)
                );
        }
        """)

        for link in links:
            href = link.get("href") or ""
            parsed = urlsplit(href)

            print(json.dumps({
                "label": link["label"],
                "href_path": parsed.path
            }, ensure_ascii=False))

        for section in SECTIONS:

            print(
                "\n========== SECTION:",
                section,
                "=========="
            )

            try:
                page.goto(
                    TARGET,
                    wait_until="domcontentloaded",
                    timeout=30000
                )

                page.wait_for_timeout(3000)

                if not trusted(page.url):
                    print("STATUS: SESSION EXPIRED")
                    break

                link = page.get_by_role(
                    "link",
                    name=section,
                    exact=True
                )

                if link.count() != 1:
                    print("STATUS: LINK NOT UNIQUE")
                    continue

                link.click(timeout=10000)

                page.wait_for_timeout(5000)

                if not trusted(page.url):
                    print("STATUS: EXTERNAL NAVIGATION")
                    continue

                result = {
                    "section": section,
                    "location": safe_url(page.url),
                    "frames": []
                }

                for frame in page.frames:
                    try:
                        result["frames"].append(
                            inspect_frame(frame)
                        )
                    except Exception as exc:
                        result["frames"].append({
                            "error": type(exc).__name__
                        })

                print(json.dumps(
                    result,
                    indent=2,
                    ensure_ascii=False
                ))

            except Exception as exc:
                print("ERROR:", type(exc).__name__)

    finally:
        context.close()

print("\n========== INSPECTION COMPLETED ==========")
