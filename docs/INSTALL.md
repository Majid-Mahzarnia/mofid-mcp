# Deployment guide | راهنمای نصب

## English
1. Prepare an AMD64 Ubuntu host with systemd, Python, venv, Git, Chromium Snap and network access to Mofid. The export records an existing installation, not a minimum supported version.
2. Create separate system identities `mofid-agent`, `portfolio-mcp` and group `mofid-browser`. Keep the account home and financial reports mode 0700. Grant MCP only the browser socket group.
3. Install `src/mofid` under `/opt/mofid-agent` and `src/mcp` under `/opt/portfolio-mcp`, with separate virtual environments. Run each venv's `python -m pip install -r requirements.txt` in the corresponding directory.
4. Install Chromium Snap. Enable linger for mofid-agent and use its actual UID in systemd user-session paths; never assume UID 999 on a new host.
5. Run `authenticate.py` interactively as mofid-agent using its own HOME and runtime session. Enter credentials only at the trusted login origin; complete challenges yourself. Run `check_auth.py` to verify.
6. Create private `reports`, `reports/history`, `refresh` and `market` directories in the agent home. Run `portfolio_final.py`, `export_history.py`, `build_report.py`, then `validate_report.py` with the mofid-agent venv. Do not start automatic refresh before a valid initial report exists.
7. Review the exported systemd configuration snapshots; split base units and drop-ins into separate files, replace host-specific UID references, and create `/var/log/portfolio-agent` with a writable private audit.log owned by portfolio-mcp. Review the permissions of all log files.
8. Run `systemctl daemon-reload`; start mofid-browser and portfolio-mcp; verify their logs and socket mode 0660. Enable the refresh timer only after initial report validation. Install the supplied logrotate configuration after checking paths and ownership.
9. MCP listens on loopback port 8000, using streamable HTTP. Use a supported authenticated private tunnel; register it yourself and keep its runtime configuration private. The included root tunnel unit is an operational snapshot, not a universally safe default. Verify client authorization before allowing access.
10. In a compatible MCP client, register the private MCP endpoint and test `test_connection`, `browser_status`, `get_mofid_report`, `refresh_mofid_report` and `get_mofid_refresh_status`. Never treat `get_portfolio` as actual holdings; it returns demo values.

## فارسی
۱. سرور Ubuntu با معماری AMD64، Systemd، Python، Venv، Git، Chromium Snap و دسترسی شبکه مفید آماده کنید. نسخه‌های ثبت‌شده محیط قبلی الزام حداقل نسخه نیستند.
۲. کاربران سیستمی mofid-agent و portfolio-mcp و گروه mofid-browser بسازید. اطلاعات مالی و Home را خصوصی نگه دارید؛ دسترسی MCP تنها به گروه سوکت باشد.
۳. سورس مفید را در /opt/mofid-agent و MCP را در /opt/portfolio-mcp با محیط مجازی جداگانه قرار دهید. وابستگی‌های requirements.txt هر بخش را در همان محیط نصب کنید.
۴. Chromium Snap را نصب و Linger کاربر mofid-agent را فعال کنید. شناسه واقعی کاربر را در مسیرهای Runtime و Systemd جایگزین کنید.
۵. authenticate.py را با هویت و محیط کاربر mofid-agent به صورت تعاملی اجرا کنید. رمز و چالش امنیتی را شخصاً در مسیر معتبر وارد کنید. سپس check_auth.py را اجرا کنید.
۶. پوشه‌های خصوصی گزارش، تاریخچه، Refresh و Market بسازید. به ترتیب portfolio_final.py، export_history.py، build_report.py و validate_report.py را اجرا کنید. پیش از اعتبارسنجی اولیه Timer فعال نشود.
۷. فایل‌های نمونه Systemd را به Unit و Drop-inهای جدا تبدیل کنید. UID و مسیرها را بررسی کنید. مسیر Log را بسازید و audit.log را به portfolio-mcp با دسترسی محدود واگذار کنید.
۸. پس از daemon-reload سرویس Browser و MCP را راه‌اندازی و سوکت و لاگ را بررسی کنید. پس از تأیید گزارش اولیه Timer و Logrotate را فعال کنید.
۹. MCP روی 127.0.0.1:8000 با Streamable HTTP اجرا می‌شود. از تونل خصوصی احراز هویت‌شده استفاده کنید؛ فایل ثبت تونل را منتشر نکنید. نمونه سرویس تونل با root نیازمند بازبینی امنیتی است.
۱۰. در کلاینت سازگار MCP آدرس خصوصی را ثبت کنید و ابزارهای اتصال، گزارش، درخواست Refresh و وضعیت Refresh را تست کنید. get_portfolio فقط داده نمایشی دارد.

Installation has not been independently reproduced on a clean server. / نصب روی سرور تازه مستقلاً بازآزمایی نشده است.
