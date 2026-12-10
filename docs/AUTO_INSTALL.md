# نصب خودکار از صفر / Automated fresh installation

روی Ubuntu اختصاصی تازه با systemd و sudo:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/Majid-Mahzarnia/mofid-mcp.git
cd mofid-mcp
sudo bash install.sh
```

نصب‌کننده شش مؤلفه، CLI، کاربران، Chromium Snap، venv، دیتابیس خالی، WAL Keeper، MCP محلی و Timerهای پژوهش و پشتیبان‌گیری را آماده می‌کند. در پایان ورود اولیه و دریافت اولین گزارش پیشنهاد می‌شود. در صورت رد کردن، بعداً `sudo bash install.sh --login` را اجرا کنید. برای ذخیره رمزنگاری‌شده اختیاری اعتبارنامه مفید `sudo bash install.sh --credentials` و برای پنل HTTPS اختیاری `sudo bash install.sh --auth-web` را اجرا کنید. پنل به گواهی معتبر خودتان و محدودیت شبکه نیاز دارد. تونل اختیاری ChatGPT از طریق [راهنما](CHATGPT.md) با مجوز حساب خودتان ثبت می‌شود. OTP و CAPTCHA خودکار دور زده نمی‌شوند. `portfolio verify` و `portfolio operational` را برای بررسی اجرا کنید. روی نصب موجود یا نیمه‌کاره اجرا نکنید. اعتبارسنجی تاریخی خودکار اجرا نمی‌شود. نصب سرتاسری روی میزبان تازه هنوز آزمایش نشده است؛ خطای وابستگی یا سرویس باعث توقف می‌شود.

## English

Run the commands above on a dedicated fresh Ubuntu systemd host. The installer provisions six components, CLI, pinned dependencies, SQLite schemas in table-before-index order, service users, WAL keeper, local MCP, and research/backup timers. Use `--login` for interactive initial brokerage login and report, `--credentials` for optional encrypted credentials, and `--auth-web` for optional HTTPS with your own trusted certificate and restricted network. Tunnel enrollment, account permissions and OTP/CAPTCHA require owner involvement. Fresh-host integration is not yet verified. No orders are submitted.


## One-Click Installation

```bash
curl -fsSLo one-click-install.sh https://github.com/Majid-Mahzarnia/mofid-mcp/releases/download/v2.0.0-rc.2/one-click-install.sh && sudo bash one-click-install.sh
```

Dedicated fresh Ubuntu host only. Interactive authentication is required. No automatic trading or public MCP exposure.
