# راهنمای نصب

[English](INSTALL.en.md)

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

نصب روی سرور تازه مستقلاً بازآزمایی نشده است.
