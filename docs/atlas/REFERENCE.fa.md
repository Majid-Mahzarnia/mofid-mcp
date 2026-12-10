# مرجع فنی ATLAS

[English](REFERENCE.en.md) · [محصول](PRODUCT.fa.md) · [نصب](INSTALL.fa.md) · [مدیریت](OPERATIONS.fa.md)

## معماری

```mermaid
flowchart TD
    U[کاربر مجاز] -->|HTTPS 443| G[Nginx]
    G -->|Loopback 8765| A[ATLAS API و UI]
    A --> S[Snapshot فقط خواندنی]
    A --> D[SQLite مستقل پنل]
    A --> B[Broker محدود]
    A --> H[OTP Bridge]
    A --> W[Browser IPC]
    B --> M[کوئری محدود کندل]
    B --> Y[عملیات مجاز Systemd و Credentials]
    H --> W
    W --> X[نشست مجاز مفید]
    C[CLI] --> L[MCP محلی 8000]
    T[Tunnel مجاز خارجی] --> L
    L --> S
    L --> W
    R[Scanner / Research / Validation] --> M
    R --> S
```

نمودار معماری مفهومی است، نه توپولوژی لحظه‌ای. API وب به MCP خارجی وابسته نیست. Broker با ISIN و سقف اعتبارسنجی‌شده از SQLite در حالت فقط‌خواندنی کندل می‌خواند. Broker و OTP Bridge از Unix Socket خصوصی و هویت جدا استفاده می‌کنند. Snapshot سند محدود منتشرکننده است؛ پنل کنسول اجرای SQL یا Shell دلخواه نیست.

## اجزای عملیاتی

| سرویس | مسئولیت |
| --- | --- |
| mofid-browser | مرورگر ایزوله، نشست و IPC حساب |
| mofid-market / timer | جمع‌آوری تاریخچه و اسکن تدریجی |
| mofid-refresh / timer | به‌روزرسانی گزارش مجاز |
| portfolio-mcp | ابزارهای MCP محلی |
| portfolio-tunnel | Runtime بیرونی مجاز و اختیاری |
| portfolio-status / timer | Snapshot محدود |
| portfolio-research / timer | شاخص‌های تاریخی و بازده |
| portfolio-fundamental / timer | پژوهش مقدماتی نسبت‌های مالی |
| portfolio-universe / timer | پوشش و طبقه‌بندی استنباطی |
| portfolio-quality / timer | کیفیت تحلیل و ریسک |
| portfolio-validation / timer | اعتبارسنجی زمانی اکتشافی |
| portfolio-backtest / timer | ارزیابی تاریخی مدل |
| portfolio-backup / timer | پشتیبان هسته |
| portfolio-wal-keeper | تداوم WAL |
| portfolio-control-center | API و UI |
| portfolio-control-broker | Broker محدود کنترل و کندل |
| portfolio-auth-bridge | IPC احراز هویت با هویت موجود |
| portfolio-control-gateway | Nginx HTTPS |

سرویس‌های oneshot بین چرخه‌های Timer می‌توانند inactive باشند. Auth Web قدیمی برای Rollback حفظ می‌شود و همزمان روی ۴۴۳ فعال نیست.

## منشأ داده‌ها

- دیتابیس بازار: /home/mofid-agent/database/market.db و Schema در database/market-schema.sql.
- دیتابیس پژوهش: /var/lib/portfolio-research/research.db و Schema در database/research-schema.sql.
- Snapshot: /var/lib/portfolio-status/latest.json با نسخه ساختار 1.31.0 و سقف ۱۲٬۰۰۰٬۰۰۰ بایت. Snapshot جریان قیمت لحظه‌ای نیست.
- وضعیت مستقل UI: /var/lib/portfolio-control-center/users.db شامل حساب، نشست، تنظیمات، MFA، Audit و خطا.
- آمار بازده از Close تعدیل‌شده جلسات مشاهده‌شده و داده معتبر حاصل می‌شود؛ تعداد مثبت، منفی، بدون تغییر، بازده، Drawdown و Profit Factor در صورت وجود.
- رتبه‌بندی براساس نامزدهای اصلی استنباطی، تازگی، بازده تاریخی، روزهای مثبت، حجم، EPS و نقدشوندگی است؛ وزن‌ها و مدل مستقلاً تأیید نشده‌اند.
- NAV و جریان پول با زمان داده و پرچم اعتبار تفسیر می‌شوند. داده تاریخی یا موقت به معنی NAV یا Flow جاری تأییدشده نیست.
- Backtest و اعتبارسنجی اکتشافی‌اند. Holdout مستقل، سوگیری بقا و شبیه‌سازی سبد نباید بدون مدرک تکمیل‌شده معرفی شوند.

## فهرست ۳۱ ابزار MCP هسته

CLI به MCP محلی متصل می‌شود. از portfolio tools، portfolio schema TOOL و portfolio call TOOL --args برای بررسی پارامتر واقعی استفاده کن.

| گروه | نام ابزارها |
| --- | --- |
| اتصال و مرورگر | test_connection, browser_status, browser_open, get_login_status, browser_inspect, browser_screenshot, browser_session_status |
| حساب | get_portfolio, get_mofid_report, refresh_mofid_report, get_mofid_refresh_status, request_mofid_login, get_mofid_auth_status |
| بازار و اسکن | get_market_opportunities, refresh_market_scan, get_market_scan_status |
| Snapshot و پژوهش | get_system_health, get_research_status, get_financial_coverage, get_universe_coverage, get_scan_diagnostics, get_market_dashboard, get_symbol_research, get_quality_status, get_release_status |
| پشتیبان تصمیم | get_portfolio_analysis, get_portfolio_risk, get_position_size, get_strategy_status, get_operational_status, get_action_plan |

ابزار Browser Screenshot مربوط به پروفایل آزمایش صفحه عمومی است، نه استخراج تصویر حساب خصوصی. ابزارهای Refresh و Login برای درخواست مجاز داده و احراز هویت‌اند، نه معامله. هر ۳۱ ابزار در هسته وجود دارند؛ UI فراخوان عمومی همه ابزارها نیست.

```bash
portfolio verify
portfolio health
portfolio dashboard --once
portfolio report
portfolio call get_symbol_research --args '{"symbol":"وبملت"}'
portfolio schema get_position_size
portfolio schema get_action_plan
portfolio call get_quality_status
```

در محاسبه فرضی حجم معامله واحد ریال است. نقدینگی معتبر را کاربر وارد می‌کند. get_position_size قیمت ورود، حد ضرر، هدف و محدودیت ریسک و تمرکز را دریافت می‌کند. Schema نسخه در حال اجرا را بررسی کن؛ قیمت ذخیره‌شده را معادل قیمت قابل اجرا در سفارش ندان.

## نقشه API وب

APIهای خصوصی نشست پنل می‌خواهند. درخواست‌های تغییردهنده نیازمند Origin دقیق و CSRF هستند؛ عملیات حساس مجوز و رمز تأیید نیز می‌خواهند. پورت ۸۷۶۵ عمومی نشود.

| Endpoint | کاربرد / دسترسی |
| --- | --- |
| GET /healthz | سلامت سرویس؛ نه تأیید حساب یا Provider |
| POST /api/login | ورود با رمز و TOTP در صورت فعال بودن |
| GET /api/me | اطلاعات کاربر و CSRF |
| POST /api/logout, /api/password | خروج و تغییر رمز خود |
| GET /api/overview, /api/search, /api/symbol | Snapshot بازار و جست‌وجو برای کاربر مجاز |
| GET /api/market-map?window=30 | نقشه بازده تاریخی؛ 1,3,5,10,30,90,240,all |
| GET /api/candles?key=ISIN&limit=120 | تاریخچه روزانه تعدیل‌شده؛ ۱ تا ۵۰۰ |
| GET /api/live-scanner | وضعیت اسکنر محلی |
| GET /api/services | زیرساخت برای Admin/Operator |
| GET /api/portfolio, /api/auth-status | اطلاعات خصوصی حساب و OTP فقط مدیر |
| GET /api/mcp-tools | فهرست ابزارها فقط مدیر |
| GET /api/settings, /api/users, /api/audit, /api/errors, /api/journal-summary | تنظیمات و عیب‌یابی مدیر |
| POST /api/settings, /api/rotate-user, /api/users | مدیریت کاربران و تنظیمات |
| POST /api/credentials, /api/tunnel-secret | تعویض اطلاعات ورود و Secret |
| POST /api/browser, /api/otp, /api/collection | ورود و جمع‌آوری مجاز |
| POST /api/service | درخواست محدود عملیات سرویس |

برای ساختار دقیق Body و Validation به server.py استخراج‌شده مراجعه کن. Endpoint اجرای Shell، SQL دلخواه یا ثبت سفارش وجود ندارد.

## امنیت

رمز پنل با PBKDF2-HMAC-SHA256 و ۶۰۰٬۰۰۰ تکرار و Salt تصادفی هش می‌شود. Session Token هش‌شده، انقضای هشت‌ساعته، Cookie دارای HttpOnly و SameSite و Secure در HTTPS واقعی، RBAC، Rate Limit، CSRF و TOTP اختیاری با Seed رمزنگاری‌شده و جلوگیری از Replay وجود دارند. Credential مفید از مسیر Systemd رمزنگاری‌شده است. Backend و MCP فقط Loopback هستند. Broker عملیات محدود دارد و کاربر API، root نیست. این امکانات جای ممیزی جامع امنیت را نمی‌گیرند. رمز قوی، اعتماد صحیح TLS، محدودیت شبکه، به‌روزرسانی وابستگی‌ها و Backup ضروری‌اند. تعویض Secretهای پشتیبانی‌شده به معنی ویرایش آزاد همه متغیرهای میزبان یا ثبت خودکار Tunnel جدید نیست.

## ساختار سورس

| مسیر | محتوا |
| --- | --- |
| production-src/ | سورس مرجع هسته |
| database/ | Schema دیتابیس‌های خالی |
| config/systemd/ | نمونه Unitها و Timerها |
| install.sh | نصب هسته و عملیات نگهداری |
| control-center/one-click-install.sh | برنامه، تست و Installer خودکفا |
| one-click-install.sh | Bootstrap نسخه ثابت |
| tests/ | آزمون‌های هسته |
| docs/atlas/ | راهنماهای فارسی و انگلیسی |
| docs/screenshots/ | تصویر واقعی Demo و مولد آزمایشی |
| .github/workflows/ | خودکارسازی انتشار و تصاویر |

سورس UI را بدون نصب با bash portfolio-atlas.sh --extract "$PWD/atlas-source" استخراج کن. محیط تست جدا، Loopback و داده ساختگی داشته باشد؛ هیچ Secret واقعی را وارد Fixture نکن. تصاویر توسط مرورگر از UI واقعی منتشرشده با داده مصنوعی تهیه شده‌اند. Tag منتشرشده را ثابت نگه دار؛ تغییرات کد با Release تازه منتشر شوند. مستندات main می‌توانند از آرشیو Release جدیدتر باشند.

## وضعیت آزمون‌ها

| آزمون | وضعیت |
| --- | --- |
| Self-test و SHA256 فایل‌های Release | موفق |
| HTTPS و RBAC و IPC و کندل واقعی روی Agent | موفق در ۱۰ دسامبر ۲۰۲۶ |
| مرورگر واقعی Demo، زبان، تم، نمودار، نقشه، پرتفوی و اسکنر | موفق در GitHub Actions ایزوله |
| نصب سرتاسری Ubuntu خام | هنوز تأیید نشده |
| ورود تازه واقعی مفید و ثبت Tunnel خارجی | هنوز سرتاسری تأیید نشده |
| ممیزی جامع امنیت و تأیید استراتژی معاملاتی | تکمیل نشده |
