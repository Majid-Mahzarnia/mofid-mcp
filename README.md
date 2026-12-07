# MCP مفید - بورس ایران | Mofid MCP

Target release: `v0.1.0-alpha.1` (alpha, not yet released).

## فارسی
پروژه مستقل برای اتصال هوش مصنوعی به گزارش‌های پرتفوی مفید و تحلیل بازار سرمایه ایران. امکانات سورس آلفا شامل گزارش ذخیره‌شده پرتفوی، تاریخچه معاملات، درخواست به‌روزرسانی و بررسی وضعیت آن است. ابزار تحلیل بازار به صورت مستقل و آزمایشی است؛ بک‌تست تاریخی ندارد. ثبت سفارش و مدیریت خودکار دارایی در نقشه راه آینده قرار دارند. این پروژه محصول رسمی کارگزاری مفید نیست.

## English
Independent experimental MCP integration for Mofid brokerage portfolio monitoring and Iranian stock-market research. The alpha source includes cached portfolio reports, transaction-history collection, refresh requests and refresh status. Market scanning is standalone and experimental, without historical backtesting. AI-assisted asset management and order placement are roadmap goals, not implemented trading features. Not an official Mofid product.

## Architecture | معماری

![Mofid MCP system architecture](docs/images/system-architecture.svg)

### Report refresh workflow | فرایند به‌روزرسانی گزارش

![Report refresh workflow](docs/images/report-workflow.svg)

### Security architecture | معماری امنیتی

![Security boundaries](docs/images/security-architecture.svg)

These diagrams describe the alpha source and recommended private deployment, not a verified production topology. / نمودارها معماری سورس آلفا و الگوی پیشنهادی نصب خصوصی را نمایش می‌دهند.

FastMCP streamable HTTP on loopback → Unix socket → isolated browser service → local financial reports and refresh worker. Python, Playwright, systemd and logrotate.

## Security | امنیت
Never publish credentials, OTPs, cookies, account reports or tunnel registration files. Keep the MCP endpoint private and authenticated. Do not use demo portfolio values as real account data.

## Installation support | پشتیبانی نصب
- Telegram: [@majid_mahzarnia](https://t.me/majid_mahzarnia)
- WhatsApp: `@nima_mahzarnia`
- Bale: `@majidmahzarnia`

## Documentation | مستندات

- [Installation guide | راهنمای نصب](docs/INSTALL.md)
- [Example prompts and responses | نمونه پرامپت و پاسخ](docs/EXAMPLES.md)
- [Security | امنیت](SECURITY.md)
- [Roadmap | نقشه راه](ROADMAP.md)
- [Changelog | تغییرات](CHANGELOG.md)

## Quick example | نمونه کاربرد

**FA:** آخرین گزارش معتبر پرتفوی را تحلیل کن و محدودیت تازگی داده‌ها را مشخص کن.

**EN:** Analyze the latest valid portfolio report and explain data freshness limitations.

Illustrative response / پاسخ نمونه (not actual account data):

| Field / فیلد | Example / نمونه |
|---|---|
| Portfolio value / ارزش دارایی | [MASKED] |
| Profit/loss / سود و زیان | [MASKED] |
| Report time / زمان گزارش | [REPORT_TIMESTAMP] |
| Source / منبع | Cached report |

See the examples guide for six bilingual use cases. No actual financial figures are disclosed.

## Publication status | وضعیت انتشار
Source code and bilingual documentation are published under the MIT License. Deployment validation on a clean server and the GitHub prerelease are pending.

سورس و مستندات دوزبانه با مجوز MIT منتشر شده‌اند. بازآزمایی نصب روی سرور تازه و ایجاد پیش‌انتشار GitHub باقی مانده است.

## License | مجوز
[MIT License](LICENSE) — Copyright (c) 2026 Majid Mahzarnia.
