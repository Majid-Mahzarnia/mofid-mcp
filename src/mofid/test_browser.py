from pathlib import Path
from playwright.sync_api import sync_playwright

profile = Path.home() / "snap/chromium/common/portfolio-test"
profile.mkdir(parents=True, exist_ok=True, mode=0o700)

with sync_playwright() as p:

    context = p.chromium.launch_persistent_context(
        user_data_dir=str(profile),
        executable_path="/snap/bin/chromium",
        headless=True,
        chromium_sandbox=True,
        ignore_https_errors=False,
        timeout=60000
    )

    try:
        print("BROWSER: PASS")

        page = context.pages[0] if context.pages else context.new_page()

        response = page.goto(
            "https://d.easytrader.ir/",
            wait_until="domcontentloaded",
            timeout=60000
        )

        print("HTTP STATUS:", response.status)
        print("FINAL URL:", page.url)
        print("PAGE TITLE:", page.title())

        if not response.ok:
            raise RuntimeError("HTTP test failed")

        print("EASYTRADER ACCESS: PASS")

    finally:
        context.close()
