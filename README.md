# MCP مفید - بورس ایران | Mofid MCP

Target release: `v0.1.0-alpha.1` (alpha, not yet released).

## فارسی
پروژه مستقل برای اتصال هوش مصنوعی به گزارش‌های پرتفوی مفید و تحلیل بازار سرمایه ایران. امکانات سورس آلفا شامل گزارش ذخیره‌شده پرتفوی، تاریخچه معاملات، درخواست به‌روزرسانی و بررسی وضعیت آن است. ابزار تحلیل بازار به صورت مستقل و آزمایشی است؛ بک‌تست تاریخی ندارد. ثبت سفارش و مدیریت خودکار دارایی در نقشه راه آینده قرار دارند. این پروژه محصول رسمی کارگزاری مفید نیست.

## English
Independent experimental MCP integration for Mofid brokerage portfolio monitoring and Iranian stock-market research. The alpha source includes cached portfolio reports, transaction-history collection, refresh requests and refresh status. Market scanning is standalone and experimental, without historical backtesting. AI-assisted asset management and order placement are roadmap goals, not implemented trading features. Not an official Mofid product.

## Architecture | معماری
FastMCP streamable HTTP on loopback → Unix socket → isolated browser service → local financial reports and refresh worker. Python, Playwright, systemd and logrotate.

## Security | امنیت
Never publish credentials, OTPs, cookies, account reports or tunnel registration files. Keep the MCP endpoint private and authenticated. Do not use demo portfolio values as real account data.

## Installation support | پشتیبانی نصب
- Telegram: [@majid_mahzarnia](https://t.me/majid_mahzarnia)
- WhatsApp: `@nima_mahzarnia`
- Bale: `@majidmahzarnia`

## Publication status | وضعیت انتشار
Initial documentation commit only. Source upload, deployment review and GitHub prerelease are pending.
