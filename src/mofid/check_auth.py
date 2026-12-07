import os
import json

from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

os.umask(0o077)

profile = (
    Path.home()
    / "snap/chromium/common/mofid-auth"
)

with sync_playwright() as p:

    context = p.chromium.launch_persistent_context(
        user_data_dir=str(profile),
        executable_path="/snap/bin/chromium",
        headless=True,
        chromium_sandbox=True,
        ignore_https_errors=False,
        accept_downloads=False,
        timeout=60000
    )

    try:
        page = context.pages[0] if context.pages else context.new_page()

        response = page.goto(
            "https://tg.mofidonline.com/",
            wait_until="domcontentloaded",
            timeout=60000
        )

        page.wait_for_timeout(5000)

        url = urlsplit(page.url)

        print("========== AUTH STATUS ==========")
        print("HTTP:", response.status if response else None)
        print("HOST:", url.hostname)
        print("PATH:", url.path)
        print("TITLE:", page.title())

        if url.hostname != "login.emofid.com":
            print("STATUS: LOGIN PAGE NOT DETECTED")
            print("Account authentication requires verification.")

        else:
            result = page.evaluate("""
            () => ({
                fields: [...document.querySelectorAll('input')]
                    .filter(e => e.getClientRects().length)
                    .map(e => ({
                        type: e.type,
                        id: e.id,
                        name: e.name,
                        required: e.required
                    })),
                alerts: [...document.querySelectorAll(
                    '[role="alert"], .validation-summary-errors, .field-validation-error'
                )]
                    .filter(e => e.getClientRects().length)
                    .map(e => e.innerText.trim())
                    .filter(Boolean),
                captcha_detected:
                    !!document.querySelector(
                        '[id*="captcha" i], [class*="captcha" i], iframe[src*="captcha" i]'
                    )
            })
            """)

            print(json.dumps(
                result,
                indent=2,
                ensure_ascii=False
            ))

            print("STATUS: AUTHENTICATION REQUIRED")

    finally:
        context.close()
