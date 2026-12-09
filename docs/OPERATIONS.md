# عملیات، تست، عیب‌یابی و بازیابی
این راهنما برای مدیر سرور است. دستورهای بخش تست فقط خواندنی هستند. هیچ رمز، OTP، Cookie، گزارش پرتفوی، کلید TLS یا فایل ثبت تونل را در چت یا GitHub قرار ندهید.

## تست سرویس‌ها
```bash
systemctl status mofid-browser.service portfolio-mcp.service mofid-auth-web.service --no-pager
systemctl list-timers 'mofid-*' --all
sudo stat -c '%a %U %G %n' /run/mofid-browser/browser.sock /run/mofid-auth/auth.sock
sudo ss -ltnp | grep -E ':8000|:443'
systemctl show mofid-market.service mofid-refresh.service -p ActiveState -p Result -p ExecMainStatus
```
MCP فقط روی 127.0.0.1:8000 باید گوش بدهد. Auth Web روی 443 است و باید با فایروال محدود شود. سرویس oneshot در فاصله اجراها inactive/dead است؛ Result و زمان آخرین اجرا را بررسی کنید.

## تست واقعی MCP محلی (بدون Refresh یا Login)
اسکریپت زیر از SDK نصب‌شده برای Streamable HTTP استفاده می‌کند. ابتدا نسخه SDK را بررسی کنید. فقط initialize، tools/list و test_connection اجرا می‌شوند. اگر SDK تغییر کرده است، API آن را بررسی کنید.
```bash
/opt/portfolio-mcp/venv/bin/python - <<'PY'
import asyncio
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
EXPECTED = {
"test_connection","get_portfolio","browser_status","browser_open",
"get_login_status","browser_inspect","browser_screenshot",
"browser_session_status","get_mofid_report","refresh_mofid_report",
"get_mofid_refresh_status","request_mofid_login","get_mofid_auth_status",
"get_market_opportunities","refresh_market_scan","get_market_scan_status"}
async def main():
    async with streamablehttp_client("http://127.0.0.1:8000/mcp") as streams:
        async with ClientSession(streams[0],streams[1]) as session:
            await session.initialize()
            response=await session.list_tools()
            actual={t.name for t in response.tools}
            print("TOOLS:",len(actual))
            print("MISSING:",sorted(EXPECTED-actual))
            print("EXTRA:",sorted(actual-EXPECTED))
            if actual!=EXPECTED: raise SystemExit("FAIL: tool contract")
            result=await session.call_tool("test_connection",{})
            if result.isError: raise SystemExit("FAIL: test_connection")
            print("CONNECTION:",result)
            print("PASS: MCP protocol and tool inventory")
asyncio.run(main())
PY
```
این تست برای محیط ثبت‌شده پیشنهاد شده و اجرای واقعی آن هنوز در مستندات تأیید نشده است. پاسخ HTTP 406 به curl ساده فقط نشان می‌دهد HTTP پاسخ می‌دهد. اتصال خارجی را جداگانه با ChatGPT و test_connection آزمایش کنید.

## عیب‌یابی
| خطا | اقدام |
|---|---|
| Session terminated | ابتدا تست محلی بالا؛ سپس وضعیت تونل، مجوز افزونه و Session کلاینت را بررسی کنید. بدون تشخیص، Restart نکنید. |
| CREDENTIALS_UNAVAILABLE | نام و وجود دو credential رمزنگاری‌شده و Drop-in Browser را کنترل کنید؛ محتوا را چاپ نکنید. |
| OTP_REQUIRED | صفحه HTTPS معتبر Auth Web را باز کنید؛ OTP را به ChatGPT ندهید. |
| Auth Web 401 | نام کاربری و رمز مستقل Auth Web را وارد کنید؛ رمز مفید نیست. |
| Auth Web 403 | Host/Origin مجاز، نام واقعی و گواهی را بررسی کنید؛ کنترل Origin را حذف نکنید. |
| Auth Web 503 | سوکت auth.sock، گروه mofid-auth-ipc و Browser را بررسی کنید. |
| Scanner failed | زمان آخرین موفقیت، failed_stage و لاگ را بررسی کنید؛ از داده قدیمی به عنوان تحلیل زنده استفاده نکنید. |
| گزارش TEST | ابزار get_portfolio نمایشی است؛ get_mofid_report را درخواست کنید. |
| خطای Chromium | Snap، UID کاربر، user session و دسترسی شبکه مفید را بررسی کنید؛ Sandbox را خاموش نکنید. |
| CAPTCHA | توقف و احراز هویت دستی در محیط معتبر؛ دور زدن CAPTCHA انجام نشود. |

```bash
sudo journalctl -u mofid-market.service -n 50 --no-pager
sudo journalctl -u mofid-auth-web.service -n 50 --no-pager
sudo journalctl -u portfolio-tunnel.service -n 50 --no-pager
sudo tail -n 30 /var/log/portfolio-agent/{browser,mcp,refresh,tunnel}.log
```
لاگ‌ها را محلی بررسی کنید؛ پیش از اشتراک‌گذاری، اطلاعات خصوصی را حذف کنید.

## پشتیبان‌گیری
GitHub تنها سورس عمومی پاک‌سازی‌شده و Schema است، نه پشتیبان داده مالی. پیش از هر تغییر، نسخه دقیق Commit و پشتیبان خصوصی رمزنگاری‌شده از سه پوشه سورس، تنظیمات systemd و drop-inها، تنظیمات TLS و Auth Web، credentialهای رمزنگاری‌شده، وضعیت تونل، گزارش‌ها و پروفایل Chromium تهیه کنید. کپی زنده فایل SQLite ممکن است ناسازگار باشد؛ از SQLite backup API برای DB فعال استفاده کنید. پروفایل Browser و سایر فایل‌های در حال تغییر به Snapshot سازگار یا پنجره نگهداری مجاز نیاز دارند. کلیدهای systemd-creds ممکن است به میزبان وابسته باشند؛ برای میزبان جدید باید دوباره اعتبارنامه بسازید.
نمونه پشتیبان SQLite در مسیر خصوصی مدیر (هیچ آپلودی انجام نمی‌شود):
```bash
sudo bash -c 'umask 077; install -d -m 700 /root/mofid-private-backup; python3 - <<'"'"'PY'"'"'
import sqlite3, datetime
from pathlib import Path
src=Path("/home/mofid-agent/database/market.db")
dst=Path("/root/mofid-private-backup")/("market-"+datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")+".db")
if dst.exists(): raise SystemExit("STOP: backup exists")
with sqlite3.connect(src.as_uri()+"?mode=ro",uri=True) as a, sqlite3.connect(dst) as b:
    a.backup(b)
    if b.execute("PRAGMA quick_check").fetchone()[0]!="ok": raise SystemExit("Backup check failed")
dst.chmod(0o600)
print("Local backup verified:",dst)
PY'
```
این فایل حاوی اطلاعات شخصی است؛ آن را فقط در فضای امن رمزنگاری‌شده نگه دارید.

## بازیابی
روی میزبان تازه ابتدا همان Commit را دریافت کنید و FRESH_INSTALL.md را دنبال کنید. برای بازیابی داده واقعی، پس از توقف مجاز نویسنده‌ها و قبل از فعال کردن Timerها، پشتیبان معتبر و سازگار را با مالک mofid-agent و مجوز محدود بازگردانید. کلید TLS، تنظیمات خصوصی، credentials و تونل را به روش مناسب میزبان بازیابی یا دوباره ثبت کنید. مالکیت، Schema، صحت داده، گزارش، احراز هویت، ۱۶ ابزار و اسکن را کنترل کنید. بدون تست موفق، ترافیک را منتقل نکنید. بازگردانی کامل هنوز مستقلاً آزمایش نشده است.

## استفاده روزمره
برای مشاهده وضعیت از ابزارهای status استفاده کنید. Refresh و Scan را فقط در صورت نیاز درخواست کنید؛ تکرار درخواست به معنی داده بهتر نیست. در تصمیم‌گیری مالی تاریخ، واحد IRR، سن داده، نقدشوندگی و محدودیت رتبه‌بندی را بررسی کنید. ابزار معامله واقعی وجود ندارد.
