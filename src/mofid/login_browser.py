import os
from pathlib import Path
from playwright.sync_api import sync_playwright

os.umask(0o077)

profile = Path.home() / "snap/chromium/common/mofid-login"
profile.mkdir(parents=True, exist_ok=True, mode=0o700)

with sync_playwright() as p:

    context = p.chromium.launch_persistent_context(
        user_data_dir=str(profile),
        executable_path="/snap/bin/chromium",
        headless=False,
        chromium_sandbox=True,
        ignore_https_errors=False,
        viewport=None,
        args=["--start-maximized"],
        timeout=60000
    )

    try:
        page = context.pages[0] if context.pages else context.new_page()

        page.goto(
            "https://d.easytrader.ir/",
            wait_until="domcontentloaded",
            timeout=60000
        )

        print("BROWSER READY", flush=True)
        print("Login manually through VNC.", flush=True)

        while context.pages:
            context.pages[0].wait_for_timeout(1000)

    finally:
        context.close()
