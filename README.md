# Mofid MCP — Portfolio Monitor

## نصب یکپارچه Atlas (رابط وب + هسته + MCP)

نسخه جدید رابط گرافیکی، نمودارها و نصب یکپارچه روی همان شاخه main است. Installer بین نصب تازه و ارتقای Control Center فعال تشخیص می‌دهد. نصب کامل از صفر هنوز روی VM تازه تأیید نشده است. ثبت Tunnel خارجی و ورود مفید نیازمند مجوز و اطلاعات حساب هستند. [راهنمای Atlas](control-center/README.md).

```bash
sudo apt-get update && sudo apt-get install -y curl ca-certificates
curl -fL --retry 3 https://raw.githubusercontent.com/Majid-Mahzarnia/mofid-mcp/384b12d2e160d27d13bae83f22a5ca0df8d55d79/control-center/one-click-install.sh -o portfolio-atlas.sh
echo "501e70f1a7a33bd7187b2049369345bc91d7bdbad705609e221287296ac2b667  portfolio-atlas.sh" | sha256sum -c - && sudo bash portfolio-atlas.sh
```

## نصب خودکار از صفر

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/Majid-Mahzarnia/mofid-mcp.git
cd mofid-mcp
sudo bash install.sh
```

[راهنمای نصب خودکار](docs/AUTO_INSTALL.md). فقط روی Ubuntu تازه؛ نصب سرتاسری هنوز آزمایش نشده است.

[English](README.en.md) | [Release notes / limitations](docs/RELEASE_2.0.0-rc.2.md)

**نسخه:** `2.0.0-rc.2` — Release Candidate عملیاتی، بدون ثبت سفارش.

این پروژه مستقل از کارگزاری مفید است و برای دریافت و پایش پرتفوی، جمع‌آوری اطلاعات بازار سرمایه ایران و ارائه تحلیل و برنامه تصمیم‌گیری مشروط از طریق MCP و CLI طراحی شده است.

## امکانات

- گزارش ذخیره‌شده پرتفوی واقعی، تحلیل دارایی‌ها و تمرکز سرمایه.
- Market Scanner، تاریخچه SQLite/WAL، تحقیق تکنیکال، نسبت‌های بنیادی و NAV.
- ۳۱ ابزار MCP در استقرار آزموده‌شده، CLI مستقل از Tunnel.
- محاسبه حجم فرضی معامله، بودجه مشترک نقدینگی و ریسک معاملات جدید، کنترل تازگی و تطبیق سطوح معاملاتی.
- Action Plan مشروط؛ امکان توقف و اعلام نبود فرصت واجد شرایط.
- Authentication Guard، پنل HTTPS، WAL Keeper، Backup و Recovery.

## استفاده روی میزبان پیکربندی‌شده

```bash
portfolio verify
portfolio report
portfolio analysis
portfolio risk
portfolio operational
portfolio strategies
portfolio plan
portfolio call get_release_status
```

`portfolio dashboard` یک نمایش زنده است؛ با Ctrl+C خارج شوید.
همه مبالغ ورودی CLI به ریال هستند. برای برنامه با نقدینگی، پارامتر `available_cash_irr` را از مبلغ قابل تخصیص معتبر وارد کنید. سیستم نقدینگی کارگزاری را حدس نمی‌زند.

## سورس و استقرار

- [سورس مرجع](production-src/): شش مؤلفه Production و CLI.
- [نمونه‌های systemd](config/systemd/): فقط الگوهای قابل بازبینی؛ آماده نصب کورکورانه نیستند.
- [تنظیمات نمونه](config/auth-url.env.example): آدرس HTTPS باید در میزبان به‌صورت خصوصی پیکربندی شود.
- [طرح دیتابیس بازار](database/market-schema.sql) و [طرح دیتابیس Research](database/research-schema.sql): فاقد اطلاعات حساب.
- [راهنمای انتشار و استقرار](docs/RELEASE_2.0.0-rc.2.md).
- [تست‌های آفلاین](tests/test_operational_release.py).

مستندات و اسکریپت‌های نصب قدیمی مخزن برای نسخه‌های قبلی هستند. نصب کامل از صفر با این RC هنوز تأیید نشده است. پیش از نصب روی میزبان تازه، وابستگی‌ها، مسیرها، هویت سرویس‌ها، تنظیمات خصوصی، TLS و دسترسی‌ها را بررسی کنید.

## محدودیت‌های مهم

داده‌ها ممکن است ذخیره‌شده یا قدیمی باشند. این نسخه فقط پشتیبان تصمیم‌گیری است؛ سفارش خرید یا فروش واقعی ثبت نمی‌کند. قیمت اجرایی، نقدینگی حساب، اجرای حد ضرر، هزینه‌های واقعی و سودآوری آینده تضمین نشده‌اند. اعتبارسنجی تاریخی اکتشافی است و تأیید مستقل استراتژی معاملاتی، ممیزی جامع امنیت و نصب تازه هنوز تکمیل نشده‌اند.

در آزمون عملیاتی گزارش‌شده، Action Plan ده نامزد را بررسی و همه را رد کرد: نه سهم به دلیل نبود مقاومت تاریخی مناسب و یک صندوق به دلیل نبود مدل اختصاصی. این نتیجه نباید با تضمین کیفیت یا سودآوری الگوریتم اشتباه شود.

این پروژه محصول رسمی کارگزاری مفید نیست.


## نصب تک‌دستوری

```bash
curl -fsSLo one-click-install.sh https://github.com/Majid-Mahzarnia/mofid-mcp/releases/download/v2.0.0-rc.2/one-click-install.sh && sudo bash one-click-install.sh
```

Dedicated fresh Ubuntu host only. Interactive authentication is required. No automatic trading or public MCP exposure.
