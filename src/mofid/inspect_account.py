import os
import json

from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

os.umask(0o077)

profile = Path.home() / "snap/chromium/common/mofid-auth"

with sync_playwright() as p:

    context = p.chromium.launch_persistent_context(
        user_data_dir=str(profile),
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

        response = page.goto(
            "https://tg.mofidonline.com/",
            wait_until="domcontentloaded",
            timeout=60000
        )

        page.wait_for_timeout(8000)

        url = urlsplit(page.url)

        print("========== SESSION STATUS ==========")
        print("HTTP:", response.status if response else None)
        print("HOST:", url.hostname)
        print("TITLE:", page.title())

        if (
            url.scheme != "https"
            or url.hostname != "tg.mofidonline.com"
            or url.port not in (None, 443)
        ):
            print("STATUS: AUTHENTICATION REQUIRED")
            raise SystemExit(1)

        print("========== NAVIGATION STRUCTURE ==========")

        result = page.evaluate("""
        () => {
            const visible = e => !!e.getClientRects().length;

            const keywords = [
                "پرتفوی",
                "سبد",
                "دارایی",
                "معاملات",
                "گردش حساب",
                "گزارش",
                "تاریخچه",
                "سفارش",
                "عملکرد",
                "دیده بان",
                "دیده‌بان",
                "portfolio",
                "trade",
                "history",
                "report"
            ];

            const elements = [
                ...document.querySelectorAll(
                    'a, button, [role="menuitem"], [role="tab"], nav li'
                )
            ].filter(visible);

            const matched = [];

            for (const e of elements) {
                const text = (
                    e.innerText ||
                    e.getAttribute("aria-label") ||
                    e.getAttribute("title") ||
                    ""
                ).trim();

                if (!text || text.length > 100)
                    continue;

                const matches = keywords.filter(
                    k => text.toLowerCase().includes(k)
                );

                if (matches.length) {
                    matched.push({
                        tag: e.tagName,
                        keywords: matches,
                        id: e.id || "",
                        role: e.getAttribute("role") || ""
                    });
                }
            }

            return {
                navigation_matches: matched.slice(0, 100),
                table_count: document.querySelectorAll("table").length,
                grid_count: document.querySelectorAll('[role="grid"]').length,
                iframe_count: document.querySelectorAll("iframe").length,
                ready_state: document.readyState
            };
        }
        """)

        print(json.dumps(
            result,
            indent=2,
            ensure_ascii=False
        ))

        print("========== INSPECTION COMPLETED ==========")

    finally:
        context.close()
