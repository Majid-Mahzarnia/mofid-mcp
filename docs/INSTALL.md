# راهنمای نصب


> **وضعیت نسخه فعلی (۹ دسامبر ۲۰۲۶):** [گزارش تطبیق](LIVE_SNAPSHOT_2026-12-09.md) و [قرارداد ۱۶ ابزار](TOOL_CONTRACT.md). سورس قابل انتشار در production-src و نسخه‌های همگام src است. راهنمای نصب قدیمی به‌تنهایی تمام سرویس‌های Auth Web و Scanner را پوشش نمی‌دهد؛ نمونه‌های config/systemd و تنظیمات خصوصی میزبان باید جداگانه بررسی شوند. نصب کامل از صفر و تست یکپارچه تأیید نشده‌اند. فعلاً هیچ ارتقای V2 یا استقرار عملیاتی انجام نشده است.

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

## راهنمای اجرایی نصب روی سرور تازه

دستورات زیر الگوی نصب پیشنهادی بر اساس سورس هستند؛ روی سرور عملیاتی موجود اجرا نکنید. نصب کامل روی سرور تازه هنوز بازآزمایی نشده است. در صورت خطا ادامه ندهید. دستورات نیازمند کاربر دارای sudo هستند.

### مرحله 1 — نصب بسته‌های پایه

```bash
clear
sudo apt update
sudo apt install -y git python3 python3-venv snapd logrotate
sudo snap install chromium
git clone https://github.com/Majid-Mahzarnia/mofid-mcp.git
cd mofid-mcp
```

### مرحله 2 — ایجاد کاربران و پوشه‌ها (روی سرور تازه)

```bash
clear
sudo groupadd --system mofid-browser
sudo useradd --system --user-group --create-home --home-dir /home/mofid-agent --shell /usr/sbin/nologin mofid-agent
sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin portfolio-mcp
sudo usermod -aG mofid-browser portfolio-mcp
sudo chmod 700 /home/mofid-agent
sudo install -d -m 755 /opt/mofid-agent /opt/portfolio-mcp
sudo install -d -o mofid-agent -g mofid-agent -m 700 /home/mofid-agent/reports /home/mofid-agent/reports/history /home/mofid-agent/refresh /home/mofid-agent/market
sudo loginctl enable-linger mofid-agent
sudo systemctl start "user@$(id -u mofid-agent).service"
```

### مرحله 3 — انتقال سورس و نصب وابستگی‌ها

```bash
clear
sudo cp -r src/mofid/. /opt/mofid-agent/
sudo cp -r src/mcp/. /opt/portfolio-mcp/
sudo python3 -m venv /opt/mofid-agent/venv
sudo python3 -m venv /opt/portfolio-mcp/venv
sudo /opt/mofid-agent/venv/bin/python -m pip install -r /opt/mofid-agent/requirements.txt
sudo /opt/portfolio-mcp/venv/bin/python -m pip install -r /opt/portfolio-mcp/requirements.txt
sudo chown -R root:root /opt/mofid-agent /opt/portfolio-mcp
```

### مرحله 4 — احراز هویت و ساخت گزارش اولیه

```bash
clear
agent_uid=$(id -u mofid-agent)
agent_run() {
  sudo -u mofid-agent -H env XDG_RUNTIME_DIR="/run/user/$agent_uid" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$agent_uid/bus" /opt/mofid-agent/venv/bin/python "/opt/mofid-agent/$1"
}
agent_run authenticate.py
agent_run check_auth.py
# Continue only after verifying successful authentication.
agent_run portfolio_final.py &&
agent_run export_history.py &&
agent_run build_report.py &&
agent_run validate_report.py
```
ورود و CAPTCHA یا OTP را شخصاً تکمیل کنید. در صورت نیاز به رابط گرافیکی، محیط تعاملی سازگار و امن فراهم کنید. خروجی گزارش را خصوصی نگه دارید.

### مرحله 5 — آماده‌سازی مسیر لاگ

```bash
clear
sudo install -d -o root -g root -m 755 /var/log/portfolio-agent
for name in mcp browser refresh tunnel; do
  sudo touch "/var/log/portfolio-agent/$name.log"
  sudo chown root:root "/var/log/portfolio-agent/$name.log"
  sudo chmod 600 "/var/log/portfolio-agent/$name.log"
done
sudo touch /var/log/portfolio-agent/audit.log
sudo chown portfolio-mcp:portfolio-mcp /var/log/portfolio-agent/audit.log
sudo chmod 600 /var/log/portfolio-agent/audit.log
```
Systemd فایل‌های خروجی سرویس‌ها را باز می‌کند؛ فقط audit.log مستقیماً توسط کاربر portfolio-mcp نوشته می‌شود.

### مرحله 6 — نصب تنظیمات Systemd

```bash
clear
# Run from the repository root, on a fresh host only.
agent_uid=$(id -u mofid-agent)
for unit in mofid-browser.service mofid-refresh.service mofid-refresh.timer portfolio-mcp.service; do
  sed "s/user@999/user@$agent_uid/g; s@/run/user/999@/run/user/$agent_uid@g" "deployment/systemd/$unit.txt" |
  sudo awk '/^# \/etc\/systemd\/system\// {f=substr($0,3); sub(/\/[^/]+$/, "", d=f); system("mkdir -p " d); next} f {print > f}'
done
sudo systemctl daemon-reload
sudo systemd-analyze verify mofid-browser.service mofid-refresh.service mofid-refresh.timer portfolio-mcp.service
```

### مرحله 7 — راه‌اندازی و بررسی سرویس‌ها

```bash
clear
sudo systemctl enable --now mofid-browser.service
sudo systemctl enable --now portfolio-mcp.service
sudo systemctl status mofid-browser.service portfolio-mcp.service --no-pager
sudo stat -c '%a %U %G %n' /run/mofid-browser/browser.sock
sudo ss -ltnp | grep ':8000'
sudo tail -n 30 /var/log/portfolio-agent/browser.log
# Enable only after the initial report is validated.
sudo systemctl enable --now mofid-refresh.timer
sudo systemctl list-timers mofid-refresh.timer
sudo install -m 644 deployment/logrotate/portfolio-agent /etc/logrotate.d/portfolio-agent
sudo logrotate -d /etc/logrotate.d/portfolio-agent
```

### مرحله ۸ — تونل خصوصی و اتصال به ChatGPT

[راهنمای تصویری اتصال](CHATGPT.md)

### مرحله ۹ — پایش و عیب‌یابی

[مسیر لاگ‌ها و نمونه خروجی](LOGS.md)
