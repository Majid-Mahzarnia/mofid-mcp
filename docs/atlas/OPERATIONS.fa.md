# راهنمای مدیریت و عیب‌یابی ATLAS

[English](OPERATIONS.en.md) · [نصب](INSTALL.fa.md) · [مرجع فنی](REFERENCE.fa.md)

## چک‌لیست روزانه

۱. باز شدن HTTPS در Origin تنظیم‌شده، سن Snapshot، آخرین موفقیت اسکنر و تاریخ داده‌ها را بررسی کن.

۲. وضعیت احراز هویت مفید را از Refresh گزارش مالی جداگانه بررسی کن. AUTHENTICATED ذخیره‌شده لزوماً تأیید ورود تازه نیست.

۳. پوشش بازار و کیفیت داده‌ها را بررسی کن. تعداد نمادهای دارای هر مقدار تاریخچه با نمادهای آماده پژوهش (حداقل ۶۰ کندل تعدیل‌شده) متفاوت است.

۴. MCP محلی و Tunnel را مستقل از هم بررسی کن. پنل برای کارکرد خود به Tunnel خارجی وابسته نیست.

۵. فضای دیسک، نتیجه Backup و خطاها را کنترل کن. غیرفعال بودن یک سرویس oneshot بین دو چرخه Timer لزوماً خطا نیست.

## بررسی فقط‌خواندنی روی سرور

در SSH معتبر روی میزبان واقعی اجرا کن. فایل متغیرهای محیطی، رمزها، Tokenها، Profile مرورگر یا گزارش خصوصی را عمومی نکن.

```bash
clear
portfolio-control-admin status
portfolio-control-admin inventory
portfolio verify
systemctl list-timers --all 'portfolio-*' 'mofid-*'
ss -ltn '( sport = :443 or sport = :8765 or sport = :8000 or sport = :8080 )'
df -h /
free -h
```

Inventory برای نمایش نام متغیرهای تنظیمات است، نه مقدار محرمانه آن‌ها. برای خطای سرویس:

```bash
clear
systemctl status portfolio-control-gateway.service --no-pager -l
journalctl -u portfolio-control-gateway.service -n 60 --no-pager
systemctl status portfolio-control-center.service --no-pager -l
journalctl -u portfolio-control-center.service -n 60 --no-pager
systemctl show portfolio-control-broker.service -p ActiveState -p SubState -p Result -p NRestarts
```

نام Unit را مطابق سرویس مورد بررسی تغییر بده. قبل از اشتراک‌گذاری خروجی، اطلاعات حساب، Token و URL حاوی Secret را حذف کن.

## جدول راهکار خطاها

| نشانه | بررسی | راهکار |
| --- | --- | --- |
| اتصال HTTPS برقرار نیست | Listener، وضعیت Gateway، Firewall/NAT | علت Gateway را بررسی و دسترسی شبکه را تأیید کن |
| هشدار SSL | Fingerprint، SAN، ساعت سیستم، Origin | فقط پس از تطبیق مستقل به گواهی اعتماد کن |
| Read-only file system در Nginx | Journal و RuntimeDirectory | مسیرهای موقت client/proxy/fastcgi/uwsgi/scgi در RuntimeDirectory باشند؛ ProtectSystem=strict حذف نشود |
| خطای PID هنگام nginx -t دستی | RuntimeDirectory توسط Systemd ساخته می‌شود | تست را در Sandbox سرویس انجام بده |
| HTTP 401 | نشست، ورود یا انقضای Cookie | مجدداً ورود کن و Origin را بررسی کن |
| HTTP 403 | Host/Origin، CSRF، نقش یا رمز تأیید | از آدرس ثبت‌شده و نقش مجاز استفاده کن؛ حفاظت حذف نشود |
| HTTP 429 | محدودیت دفعات درخواست | Cooldown را رعایت کن |
| HTTP 503 یا Request ID | نبود Snapshot یا خرابی IPC | شناسه را با بخش عیب‌یابی و Journal تطبیق بده |
| نبود کندل | نصب تازه، تاریخچه ناکافی، ISIN یا داده نامعتبر | وضعیت Collector و تاریخ و هویت نماد را بررسی کن |
| نقشه حرارتی خالی | بازه انتخابی فاقد داده کافی | بازه کوتاه‌تر و تاریخچه معتبر را بررسی کن |
| Snapshot قدیمی | Publisher یا منبع داده | portfolio-status.service/timer و دیسک را بررسی کن |
| AUTH_REQUIRED | انقضای نشست یا Auth Guard | ورود مجاز و OTP واقعی را تکمیل کن |
| CREDENTIALS_UNAVAILABLE | نبود اطلاعات رمزنگاری‌شده یا دسترسی | از Settings و وضعیت Browser استفاده کن |
| OTP نامعتبر یا منقضی | چالش جدید، کد یا زمان نامعتبر | کد واقعی چالش فعلی را وارد کن؛ در چت منتشر نکن |
| اسکنر منتظر/Cooldown | محدودیت منبع و زمان‌بندی | Diagnostics را بررسی کن؛ محدودیت‌ها دور زده نشوند |
| GET به MCP با 406 | پاسخ معمول GET بدون مذاکره پروتکل | portfolio verify را برای آزمون واقعی اجرا کن |
| Tunnel آماده نیست | ثبت Runtime، DNS، Route، TLS خروجی یا سیاست ارائه‌دهنده | Health محلی و مسیر رسمی ارائه‌دهنده را بررسی کن |
| Research/Backtest inactive | فاصله بین اجرای oneshot | Timer و آخرین نتیجه را بررسی کن |
| Database busy یا کمبود دیسک | نویسنده SQLite، WAL و Storage | فضای دیسک و پردازش‌ها را بررسی کن؛ WAL/SHM فعال حذف نشود |
| شکست Upgrade | Phase و فایل Log نصب | Rollback را تأیید کن؛ بدون بررسی مجدداً نصب نکن |

## مدیریت کنترل‌شده سرویس‌ها

مدیر از بخش Infrastructure می‌تواند Start، Stop، Restart یا Enable/Disable مجاز تایمرها را درخواست کند. رمز فعلی و تأیید Unit لازم است. QUEUED به معنی موفقیت اجرای نهایی نیست؛ وضعیت سرویس و زمان آخرین گزارش را بررسی کن. توقف برخی سرویس‌های حیاتی محدود است و اجرای Shell دلخواه در پنل وجود ندارد.

تغییر گواهی، Origin، کلید SSH، تنظیمات پشتیبانی‌نشده و ثبت Tunnel جدید از مسیر مدیریتی میزبان انجام می‌شوند. قبل از تغییر مسیر دقیق فایل و Backup را مشخص کن.

## تنظیمات و اطلاعات ورود

| متغیر | محدوده / پیش‌فرض |
| --- | --- |
| refresh_seconds | ۵ تا ۱۲۰ / ۱۵ |
| snapshot_stale_seconds | ۶۰ تا ۳۶۰۰ / ۳۶۰ |
| search_limit | ۱۰ تا ۲۵۰ / ۱۰۰ |

در Settings اطلاعات مجاز ورود مفید و Secretهای موجود و پشتیبانی‌شده Tunnel را تعویض کن. مقدار قبلی Secret در UI نمایش داده نمی‌شود. در عملیات پشتیبانی‌شده، سلامت محلی بررسی و در صورت شکست امکان بازگردانی پیش‌بینی شده است. ثبت Tunnel جدید نیازمند مجوز ارائه‌دهنده است.

```bash
portfolio-control-admin status
portfolio-control-admin inventory
portfolio-control-admin rotate-tls
portfolio-control-admin change-origin
```

تعویض گواهی و Origin عملیات تغییردهنده‌اند. دسترسی SSH را حفظ و پس از تغییر، HTTPS و ورود را تأیید کن. Origin در کنترل Host و CSRF و لینک ورود مفید اهمیت دارد. رمز پنل با PBKDF2 هش می‌شود و تغییر رمز نشست‌های کاربر را باطل می‌کند.

## Backup و Recovery

| مسیر | کاربرد |
| --- | --- |
| /var/backups/portfolio | پشتیبان هسته |
| /var/backups/portfolio-control-center | پشتیبان مهاجرت و ارتقای UI |
| /var/log/portfolio-control-center | گزارش Installer |
| /var/lib/portfolio-control-center/users.db | کاربران، نشست، تنظیمات و Audit |
| /home/mofid-agent/database/market.db | تاریخچه بازار |
| /var/lib/portfolio-research/research.db | داده پژوهشی |
| /etc/portfolio-control-center | تنظیمات و TLS خصوصی |
| /etc/credstore.encrypted | اطلاعات ورود رمزنگاری‌شده وابسته به میزبان |

Backup را خصوصی، رمزنگاری‌شده و با دسترسی محدود نگهدار. از سرویس Backup یا SQLite Backup API سازگار استفاده کن؛ کپی ساده دیتابیس زنده تضمین سازگاری نمی‌دهد. بازیابی را در محیط جداگانه آزمایش کن و اطلاعات ورود وابسته به میزبان را در صورت نیاز دوباره ثبت کن.

- Rollback ارتقا: مسیر شکست Installer در حالت پشتیبانی‌شده فایل‌های UI قبلی را بازمی‌گرداند. قبل از اقدام بیشتر Log و پوشه atlas-upgrade را بررسی کن.
- Rollback مهاجرت: دستور portfolio-control-admin rollback آرایش Auth Web قدیمی و پورت ۴۴۳ را بازیابی می‌کند؛ بازگشت عمومی آخرین Upgrade نیست و ممکن است پنل جدید را متوقف کند.
- بازیابی پیش از Enrollment: CC_RECOVER_PRE_ENROLL=1 فقط برای وضعیت محافظت‌شده نصب نیمه‌تمام اولیه، Auth Web قدیمی فعال، نبود Unitهای جدید، عدم تغییر Origin و دیتابیس بدون کاربر است.
- بازیابی کامل: سرور جایگزین اختصاصی، Backup معتبر، سازگاری Schema و نسخه، TLS و ورود و Tunnel مجاز، سپس آزمون پذیرش.

## گزارش مشکل

نسخه Release، نسخه Ubuntu، صفحه، زمان UTC، Request ID، متن خطای بدون Secret، وضعیت Unit و مراحل بازتولید را گزارش کن. تصاویر پرتفوی واقعی و Log خام را عمومی نکن. مشکلات امنیتی را خصوصی به نگهدارنده پروژه گزارش بده.
