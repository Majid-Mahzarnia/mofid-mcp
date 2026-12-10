import os
import json
import getpass

from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

os.umask(0o077)

profile = Path.home() / "snap/chromium/common/mofid-auth"
profile.mkdir(parents=True, exist_ok=True, mode=0o700)

def trusted_origin(page, hostname):
    url = urlsplit(page.url)
    return (
        url.scheme == "https"
        and url.hostname == hostname
        and url.port in (None, 443)
    )

def show_status(page):

    print("\n========== PAGE STATUS ==========")
    print("HOST:", urlsplit(page.url).hostname)
    print("PATH:", urlsplit(page.url).path)
    print("TITLE:", page.title())

    if not trusted_origin(page, "login.emofid.com"):
        return

    result = page.evaluate("""
    () => {
        const visible = e => !!e.getClientRects().length;

        return {
            fields: [...document.querySelectorAll('input')]
                .filter(visible)
                .map(e => ({
                    id: e.id,
                    name: e.name,
                    type: e.type,
                    autocomplete: e.autocomplete
                })),

            buttons: [...document.querySelectorAll('button')]
                .filter(visible)
                .map(e => ({
                    text: e.innerText.trim(),
                    disabled: e.disabled
                })),

            captcha_detected:
                !!document.querySelector(
                    '[id*="captcha" i], ' +
                    '[class*="captcha" i], ' +
                    'iframe[src*="captcha" i]'
                )
        };
    }
    """)

    print(json.dumps(result, indent=2, ensure_ascii=False))

    print("\n========== SERVER MESSAGES ==========")

    messages = page.locator(
        '[role="alert"], '
        '.alert-danger, '
        '.alert-warning, '
        '.validation-summary-errors, '
        '.field-validation-error, '
        '.text-danger'
    )

    found = False

    for item in messages.all():
        if item.is_visible():
            text = item.inner_text().strip()
            if text:
                print("MESSAGE:", text[:300])
                found = True

    if not found:
        print("No standard error message detected")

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

        page.goto(
            "https://tg.mofidonline.com/",
            wait_until="domcontentloaded",
            timeout=60000
        )

        page.wait_for_timeout(3000)

        while True:

            if trusted_origin(page, "tg.mofidonline.com"):
                print("STATUS: TRADING SITE REACHED")
                print("Account access requires verification.")
                break

            if not trusted_origin(page, "login.emofid.com"):
                print("STATUS: UNEXPECTED ORIGIN")
                break

            show_status(page)

            username_field = page.locator("#user-name:visible")
            password_field = page.locator("#password:visible")

            otp_field = page.locator(
                'input[autocomplete="one-time-code"]:visible'
            )

            captcha = page.locator(
                'input[id*="captcha" i]:visible, '
                'iframe[src*="captcha" i]:visible'
            )

            if captcha.count():
                print("STATUS: CAPTCHA REQUIRES MANUAL COMPLETION")
                input("Press Enter to close safely...")
                break

            if username_field.count() == 1 and password_field.count() == 1:

                action = input(
                    "Submit username/password? (y/n): "
                ).strip().lower()

                if action != "y":
                    break

                username = getpass.getpass("Username: ")
                password = getpass.getpass("Password: ")

                username_field.fill(username)
                password_field.fill(password)

                del username
                del password

                page.get_by_role(
                    "button",
                    name="ورود",
                    exact=True
                ).click(timeout=15000)

                page.wait_for_timeout(5000)

            elif otp_field.count() == 1:

                action = input(
                    "Submit verification code? (y/n): "
                ).strip().lower()

                if action != "y":
                    break

                otp = getpass.getpass("Verification code: ")

                remember = page.locator(
                    "#RememberMe:visible"
                )

                if remember.count() == 1:
                    if remember.is_enabled():
                        remember.check(timeout=5000)
                        print("Remember Me: ENABLED")

                otp_field.fill(otp)

                del otp

                button = page.get_by_role(
                    "button",
                    name="ادامه",
                    exact=True
                )

                if button.count() != 1:
                    print("STATUS: CONTINUE BUTTON NOT FOUND")
                    break

                button.click(timeout=15000)

                print("OTP SUBMITTED")

                page.wait_for_timeout(5000)

                show_status(page)

                if trusted_origin(page, "tg.mofidonline.com"):
                    print("STATUS: TRADING SITE REACHED")
                    break

                action = input(
                    "Continue checking this session? (y/n): "
                ).strip().lower()

                if action != "y":
                    break

            else:
                print("STATUS: UNKNOWN AUTHENTICATION STEP")

                action = input(
                    "Check page again? (y/n): "
                ).strip().lower()

                if action != "y":
                    break

                page.wait_for_timeout(3000)

    finally:
        context.close()

    print("========== SESSION CLOSED ==========")

