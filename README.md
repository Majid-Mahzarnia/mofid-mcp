# Portfolio Monitor ATLAS

> [!WARNING]
> **این پروژه در حال نوسازی اساسی است.** ساختار، نصب‌کننده و قابلیت‌ها در حال بازبینی هستند و ممکن است بدون سازگاری با نسخه‌های قبلی تغییر کنند. بعضی بخش‌ها ناقص‌اند یا هنوز تست نشده‌اند. شاخه `main` فعلاً برای نصب عملیاتی توصیه نمی‌شود. [جزئیات آخرین همگام‌سازی](docs/STAGING_SYNC_2026-12-24.md)

**پلتفرم مستقل پایش بازار سرمایه ایران، بررسی پرتفوی مفید و مدیریت زیرساخت روی سرور شخصی.**

[English](README.en.md) · [نسخه v3.0.0-rc.1](https://github.com/Majid-Mahzarnia/mofid-mcp/releases/tag/v3.0.0-rc.1) · [گالری تصاویر](docs/screenshots/README.fa.md) · [راهنمای محصول](docs/atlas/PRODUCT.fa.md)

![نسخه](https://img.shields.io/badge/ATLAS-v3.0.0--rc.1-6366f1) ![هسته](https://img.shields.io/badge/core-v2.0.0--rc.2-64748b) ![استقرار](https://img.shields.io/badge/deployment-Ubuntu%20%2F%20systemd-0f766e)

[![داشبورد فارسی ATLAS](docs/screenshots/overview-fa.png)](docs/screenshots/README.fa.md)

تصویر واقعی مرورگر با داده آزمایشی؛ اطلاعات حساب یا قیمت واقعی بازار نیست.

## معرفی و قابلیت‌ها

ATLAS رابط گرافیکی دوزبانه، MCP محلی با ۳۱ ابزار ثبت‌شده، CLI مستقل از Tunnel، گردآوری دوره‌ای اطلاعات بازار، پژوهش مالی، Backtest اکتشافی و مدیریت محدود زیرساخت را یکپارچه می‌کند. قطع Tunnel خارجی مانع کار مستقل پنل نمی‌شود. پروژه محصول رسمی کارگزاری مفید نیست.

| حوزه | قابلیت‌ها |
| --- | --- |
| تحلیل بازار | کندل روزانه تعدیل‌شده، حجم، حالت خطی، MA20، صفحه نماد، نقشه حرارتی تاریخی |
| جست‌وجو | نام نماد و ISIN، یکسان‌سازی حروف فارسی و عربی، صفحه‌بندی و جست‌وجوی بخش‌ها |
| پرتفوی | گزارش مجاز ذخیره‌شده حساب، دارایی‌ها، ترکیب و خلاصه مالی |
| پژوهش | بازده تاریخی، شاخص‌های تکنیکال، نسبت‌های بنیادی، رتبه‌بندی، NAV، پوشش و کیفیت |
| ارزیابی مدل | Backtest و اعتبارسنجی زمانی و پشتیبان تصمیم‌گیری مشروط از MCP/CLI |
| پردازش زنده | شمارنده واقعی اسکنر، حرکت پردازش‌ها، توپولوژی، سرویس و Timer، RAM، Disk و Load |
| کاربران و امنیت | چهار نقش، MFA اختیاری، ورود و OTP مفید، اطلاعات رمزنگاری‌شده، Audit و Request ID |
| استقرار | نصب یکپارچه روی Ubuntu اختصاصی یا ارتقای پنل کامل موجود، HTTPS، Backup و تست پذیرش |

سفارش خودکار وجود ندارد. بازده تاریخی و قیمت ذخیره‌شده به معنی قیمت زنده یا سود تضمین‌شده نیستند.

## نصب یکپارچه با One-Click Installer

```bash
clear
(
set -Eeuo pipefail
sudo apt-get update
sudo apt-get install -y curl ca-certificates
BASE=https://github.com/Majid-Mahzarnia/mofid-mcp/releases/download/v3.0.0-rc.1
curl -fL --retry 3 "$BASE/one-click-install.sh" -o one-click-install.sh
echo "21222d88c36a51666cc897aa79535991d233bdd2716fa928ab3cbbff1921db92  one-click-install.sh" | sha256sum -c -
bash -n one-click-install.sh
sudo bash one-click-install.sh
)
```

Installer سورس ثابت هسته و UI، وابستگی‌های سیستم‌عامل، محیط‌های Python، Chromium/Snap، Schema دیتابیس‌ها، سرویس‌ها، Timerها، Nginx، TLS و پنل را نصب می‌کند. آدرس عمومی، حساب مدیر و تأییدهای لازم به‌صورت تعاملی وارد می‌شوند. روی Control Center کامل و فعال، ارتقا اطلاعات بازار، کاربران، TLS و هسته را حفظ می‌کند. ورود مفید و ثبت Tunnel جدید نیازمند مجوز ارائه‌دهنده‌اند.

[راهنمای کامل نصب، شبکه و ورود اولیه](docs/atlas/INSTALL.fa.md). نصب آنلاین است، نه بسته آفلاین همه وابستگی‌ها. آزمون سرتاسری VM خام هنوز تأیید نشده است. پورت‌های محلی Backend و MCP نباید عمومی شوند.

## تصاویر امکانات

| تحلیل نماد | ترکیب پرتفوی |
| --- | --- |
| [![نمودار نماد](docs/screenshots/symbol-en.png)](docs/screenshots/symbol-en.png) | [![پرتفوی](docs/screenshots/portfolio-en.png)](docs/screenshots/portfolio-en.png) |
| **اسکنر زنده** | **زیرساخت** |
| [![اسکنر](docs/screenshots/scanner-en.png)](docs/screenshots/scanner-en.png) | [![زیرساخت](docs/screenshots/infrastructure-en.png)](docs/screenshots/infrastructure-en.png) |

[مشاهده هر هشت تصویر، از جمله تم روشن و ورود](docs/screenshots/README.fa.md).

## مستندات تفصیلی

| راهنما | فارسی | English |
| --- | --- | --- |
| معرفی محصول، فهرست قابلیت‌ها و آموزش کاربران | [مطالعه](docs/atlas/PRODUCT.fa.md) | [Read](docs/atlas/PRODUCT.en.md) |
| نصب، پیش‌نیازها، شبکه و ورود اولیه | [مطالعه](docs/atlas/INSTALL.fa.md) | [Read](docs/atlas/INSTALL.en.md) |
| مدیریت، راهکار خطاها، Backup و Recovery | [مطالعه](docs/atlas/OPERATIONS.fa.md) | [Read](docs/atlas/OPERATIONS.en.md) |
| معماری، سرویس‌ها، ۳۱ ابزار MCP، API و امنیت | [مطالعه](docs/atlas/REFERENCE.fa.md) | [Read](docs/atlas/REFERENCE.en.md) |
| گالری تصاویر | [مشاهده](docs/screenshots/README.fa.md) | [View](docs/screenshots/README.md) |

[یادداشت انتشار](docs/RELEASE_3.0.0-rc.1.md) · [سورس هسته](production-src/) · [Schema دیتابیس](database/) · [نمونه Systemd](config/systemd/) · [آزمون هسته](tests/).

## CLI و بررسی وضعیت

```bash
portfolio verify
portfolio health
portfolio dashboard --once
portfolio report
portfolio call get_symbol_research --args '{"symbol":"وبملت"}'
portfolio schema get_action_plan
portfolio-control-admin status
```

CLI محلی و پنل به فعال بودن Tunnel خارجی وابسته نیستند. پاسخ Endpoint محلی MCP به‌تنهایی اتصال موفق افزونه بیرونی را تأیید نمی‌کند.

## شواهد عملیاتی و محدودیت‌ها

- ارتقای ATLAS روی Agent: موفق؛ HTTPS/RBAC، Snapshot شامل ۱۶۱۲ نماد، نقشه بازده ۱۲۸۲ نماد، خواندن ۹۰ کندل و IPC مرورگر و Auth.
- [فرایند انتشار](https://github.com/Majid-Mahzarnia/mofid-mcp/actions/runs/48596572754): Self-test، بسته‌بندی سورس، هش و آپلود پنج فایل موفق.
- [فرایند تصویربرداری](https://github.com/Majid-Mahzarnia/mofid-mcp/actions/runs/48597619717): اجرای واقعی Chromium دسکتاپ با داده آزمایشی، ناوبری و ثبت هشت تصویر موفق.
- نصب کامل Ubuntu خام، تست موبایل، ورود تازه واقعی مفید، ثبت Tunnel خارجی و ممیزی جامع امنیت باقی مانده‌اند. تأیید مستقل استراتژی معاملاتی ادعا نمی‌شود.

رمز مدیر را قوی و یکتا انتخاب کن، Fingerprint گواهی Self-Signed را مستقل تطبیق بده و دسترسی شبکه را محدود کن. رمز، Token، کلید خصوصی، گزارش واقعی حساب و دیتابیس عملیاتی نباید در GitHub قرار گیرند.

نسخه هسته برای سازگاری 2.0.0-rc.2 باقی مانده است. مستندات قدیمی نصب هسته و Release نسخه 2 برای مراجعه تاریخی‌اند؛ مسیر نصب یکپارچه جدید، Release نسخه 3 است. مستندات main می‌توانند از آرشیو ثابت Release جدیدتر باشند.

## مشارکت و مجوز

[راهنمای مشارکت](CONTRIBUTING.fa.md) · [سیاست امنیت](SECURITY.md) · [مجوز MIT](LICENSE) · [اتصال ChatGPT](docs/CHATGPT.md)
