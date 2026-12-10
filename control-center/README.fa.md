# پنل ATLAS Control Center

[English](README.md) · [معرفی محصول](../docs/atlas/PRODUCT.fa.md) · [نصب](../docs/atlas/INSTALL.fa.md) · [مدیریت](../docs/atlas/OPERATIONS.fa.md) · [مرجع فنی](../docs/atlas/REFERENCE.fa.md)

نسخه 3.0.0-rc.1 رابط تحلیل بازار و مدیریت زیرساخت را با هسته موجود یکپارچه می‌کند. از [Release تأییدشده](https://github.com/Majid-Mahzarnia/mofid-mcp/releases/tag/v3.0.0-rc.1) برای نصب یا ارتقای پشتیبانی‌شده استفاده کن.

[![داشبورد واقعی Demo](../docs/screenshots/overview-fa.png)](../docs/screenshots/README.fa.md)

تصویر با داده مصنوعی تهیه شده است. هشت اسکرین‌شات واقعی در [GitHub Actions](https://github.com/Majid-Mahzarnia/mofid-mcp/actions/runs/48597619717) ثبت شدند.

## سورس و استقرار

Installer خودکفا شامل server.py، broker.py، bridge.py، admin.py، index.html، style.css، app.js و test.py است. برای استخراج و آزمایش در محیط مستقل:

```bash
bash one-click-install.sh --extract "$PWD/atlas-source"
bash one-click-install.sh --self-test
```

مسیر استخراج باید جدید باشد. تست مستقل به Python cryptography نیاز دارد و در صورت وجود Node.js، Syntax جاوااسکریپت بررسی می‌شود. نصب عملیاتی را از Release انجام بده، نه با استخراج دستی.

ارتقای عملیاتی Agent و نمایش Demo در مرورگر موفق است. نصب کامل از صفر، QA موبایل، ورود تازه واقعی مفید و ثبت Tunnel خارجی هنوز تأیید نشده‌اند. ثبت سفارش، Shell یا SQL دلخواه و حساب کارگزاری مستقل برای هر کاربر پنل وجود ندارد.

Auth Web قدیمی صرفاً برای Rollback مهاجرت حفظ شده است. دستور بازگشت مهاجرت جایگزین عمومی Undo ارتقای UI نیست؛ راهنمای مدیریت را مطالعه کن.
