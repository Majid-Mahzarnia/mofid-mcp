# نصب قدم‌به‌قدم روی سرور تازه / Fresh-host installation
**هشدار:** این دستورها برای یک میزبان تازه و اختصاصی هستند، نه سرور عملیاتی موجود. این دستورالعمل از سورس فعلی استخراج شده ولی نصب سرتاسری هنوز آزمایش نشده است. در صورت خطا توقف کنید. از مخزن عمومی فقط سورس پاک‌سازی‌شده دریافت می‌کنید. مسیرهای محرمانه و گواهی و اتصال تونل را خودتان ایجاد کنید.

## ۱. آماده‌سازی
ابتدا [راهنمای شروع](QUICKSTART.md) را اجرا کنید تا Git و Chromium نصب و مخزن Clone شود. تمام دستورها را در پوشه مخزن اجرا کنید. در همان Bash باقی بمانید. دستور زیر برای جلوگیری از نصب روی میزبان موجود است.
```bash
test -f production-src/portfolio-mcp/server.py || exit 1
for d in /opt/mofid-agent /opt/portfolio-mcp /opt/mofid-auth-web /home/mofid-agent; do
  if sudo test -e "$d"; then echo "STOP: existing deployment $d"; exit 1; fi
done
for u in mofid-agent portfolio-mcp mofid-auth-web; do
  if id "$u" >/dev/null 2>&1; then echo "STOP: existing user $u"; exit 1; fi
done
```
اگر نصب نیمه‌کاره دارید این بلوک را دور نزنید؛ ابتدا مدیر سیستم وضعیت را بررسی کند.

## ۲. کاربران و پوشه‌ها
```bash
sudo groupadd --system mofid-browser
sudo groupadd --system mofid-auth-ipc
sudo useradd --system --user-group --create-home --home-dir /home/mofid-agent --shell /usr/sbin/nologin mofid-agent
sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin portfolio-mcp
sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin mofid-auth-web
sudo usermod -aG mofid-browser portfolio-mcp
sudo usermod -aG mofid-auth-ipc mofid-auth-web
sudo usermod -aG mofid-browser,mofid-auth-ipc mofid-agent
sudo chmod 700 /home/mofid-agent
sudo install -d -m 755 /opt/mofid-agent /opt/portfolio-mcp /opt/mofid-auth-web
sudo install -d -m 700 -o mofid-agent -g mofid-agent /home/mofid-agent/{reports,reports/history,refresh,market,market/control,database,auth}
sudo cp -r production-src/mofid-agent/. /opt/mofid-agent/
sudo cp -r production-src/portfolio-mcp/. /opt/portfolio-mcp/
sudo cp -r production-src/mofid-auth-web/. /opt/mofid-auth-web/
sudo python3 -m venv /opt/mofid-agent/venv
sudo python3 -m venv /opt/portfolio-mcp/venv
sudo /opt/mofid-agent/venv/bin/python -m pip install -r dependencies/mofid-agent.installed.txt
sudo /opt/portfolio-mcp/venv/bin/python -m pip install -r dependencies/portfolio-mcp.installed.txt
sudo loginctl enable-linger mofid-agent
AGENT_UID=$(id -u mofid-agent)
sudo systemctl start "user@$AGENT_UID.service"
```
اگر پکیج ثبت‌شده برای سیستم شما موجود نیست، بدون بررسی نسخه جایگزین نصب نکنید. Auth Web فقط از کتابخانه استاندارد Python استفاده می‌کند. مسیرهای کد باید متعلق به root و برای کاربران سرویس غیرقابل‌نوشتن باشند.

## ۳. دیتابیس و لاگ
```bash
sudo -u mofid-agent -H python3 - <<'PY'
import sqlite3, pathlib
p=pathlib.Path.home()/"database/market.db"
if p.exists(): raise SystemExit("STOP: database already exists")
with sqlite3.connect(p) as c:
    # Schema is reconstructed by application modules; initialize from published schema separately.
    pass
p.chmod(0o600)
PY
sudo -u mofid-agent -H python3 -c 'import sqlite3,sys; from pathlib import Path; c=sqlite3.connect(Path.home()/"database/market.db"); c.executescript(sys.stdin.read()); c.close()' < database/schema.sql
sudo install -d -m 755 /var/log/portfolio-agent
sudo install -m 600 -o portfolio-mcp -g portfolio-mcp /dev/null /var/log/portfolio-agent/audit.log
for f in browser mcp refresh tunnel; do
  sudo install -m 600 /dev/null "/var/log/portfolio-agent/$f.log"
done
```
این مرحله فقط برای دیتابیس تازه است. دیتابیس واقعی را به GitHub ارسال نکنید.

## ۴. صفحه احراز هویت امن
یک نام DNS خصوصی یا IP ثابت قابل دسترس از دستگاه خودتان تعیین کنید. گواهی معتبر منطبق با همان نام یا IP تهیه کنید. پورت 443 فقط از شبکه مدیریت/VPN یا IPهای مجاز قابل دسترسی باشد؛ فایروال را پیش از شروع سرویس بررسی کنید. TLS را غیرفعال نکنید.
```bash
sudo install -d -m 750 -o root -g mofid-auth-web /etc/mofid-auth-web /etc/mofid-auth-web/ssl
```
گواهی کامل را در server.crt و کلید خصوصی را در server.key در مسیر بالا قرار دهید. مالک root، گروه mofid-auth-web، دسترسی 0640 برای کلید و گواهی مناسب است. سپس نام میزبان مورد اعتماد را در دو فایل نصب‌شده جایگزین کنید (فقط نسخه محلی، نه GitHub). نام را بدون scheme یا port وارد کنید.
```bash
read -r -p "Private authentication hostname or IPv4: " AUTH_HOST
sudo python3 - "$AUTH_HOST" <<'PY'
import sys,re,pathlib
host=sys.argv[1]
if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}",host) or host=="192.0.2.1":
    raise SystemExit("Invalid host")
for f in ("/opt/portfolio-mcp/server.py","/opt/mofid-auth-web/auth_web.py"):
    p=pathlib.Path(f)
    s=p.read_text()
    if "192.0.2.1" not in s: raise SystemExit("STOP: placeholder missing")
    p.write_text(s.replace("192.0.2.1",host))
PY
sudo python3 - <<'PY'
import getpass, hashlib, secrets, json, os, grp
from pathlib import Path
p=Path("/etc/mofid-auth-web/basic-auth.json")
if p.exists(): raise SystemExit("STOP: existing basic auth")
u=input("Auth Web username (not Mofid): ").strip()
a=getpass.getpass("New unique Auth Web password: ")
b=getpass.getpass("Repeat: ")
if not u or ":" in u or len(a)<16 or a!=b: raise SystemExit("Invalid credentials")
salt=secrets.token_bytes(32)
n=600000
data=dict(username=u,salt=salt.hex(),iterations=n,digest=hashlib.pbkdf2_hmac("sha256",a.encode(),salt,n).hex())
fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o640)
with os.fdopen(fd,"w") as f: json.dump(data,f)
os.chown(p,0,grp.getgrnam("mofid-auth-web").gr_gid)
PY
```
برای بررسی TLS از مرورگر با گواهی معتبر استفاده کنید. در صورت هشدار گواهی، اطلاعات ورود وارد نکنید.

## ۵. اعتبارنامه مفید (اختیاری برای ورود مجدد خودکار)
برای ورود دستی مرحله بعد کافی است. برای request_mofid_login، سرویس Browser باید دو credential با نام دقیق mofid-username و mofid-password داشته باشد. به صورت تعاملی با systemd-creds رمزنگاری کنید؛ رمز را در command line یا history قرار ندهید. نوع کلید و امکان بازیابی به میزبان وابسته است.
```bash
sudo install -d -m 700 /etc/credstore.encrypted
sudo bash -c 'set -e; umask 077; read -rs -p "Mofid username: " v; echo >&2; printf "%s" "$v" | systemd-creds encrypt --name=mofid-username - /etc/credstore.encrypted/mofid-username; unset v'
sudo bash -c 'set -e; umask 077; read -rs -p "Mofid password: " v; echo >&2; printf "%s" "$v" | systemd-creds encrypt --name=mofid-password - /etc/credstore.encrypted/mofid-password; unset v'
```
اگر systemd-creds روی میزبان پشتیبانی نمی‌شود، توقف کنید و به جای ذخیره رمز آشکار از ورود دستی استفاده کنید.

## ۶. ورود اولیه و گزارش
قبل از شروع Browser و Timerها، در همان shell اجرا کنید:
```bash
AGENT_UID=$(id -u mofid-agent)
agent_run() {
  sudo -u mofid-agent -H env XDG_RUNTIME_DIR="/run/user/$AGENT_UID" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$AGENT_UID/bus" /opt/mofid-agent/venv/bin/python "/opt/mofid-agent/$1"
}
agent_run authenticate.py
agent_run check_auth.py
```
فقط پس از احراز موفق ادامه دهید. کد ورود و رمز فقط در ترمینال خصوصی وارد شوند. در CAPTCHA یا Origin غیرمنتظره توقف کنید. سپس:
```bash
agent_run portfolio_final.py &&
agent_run export_history.py &&
agent_run build_report.py &&
agent_run validate_report.py
```
نتیجه اعتبارسنجی را شخصاً بررسی کنید. گزارش شامل داده مالی خصوصی است.

## ۷. ساخت Unitهای Systemd
نمونه‌های config/systemd نسخه‌های سانسورشده هستند، مستقیماً قابل نصب نیستند. دستور زیر نمونه پیشنهادی برای نصب تازه را از مسیرهای واقعی می‌سازد. مدیر باید ابتدا محتوا را بررسی کند؛ هیچ تونلی خودکار ثبت نمی‌شود. سرویس Browser دو سوکت می‌سازد؛ مسیر auth با مالک و گروه درست توسط tmpfiles ایجاد می‌شود.
```bash
AGENT_UID=$(id -u mofid-agent)
sudo tee /etc/tmpfiles.d/mofid-auth.conf >/dev/null <<'EOF'
d /run/mofid-auth 0750 mofid-agent mofid-auth-ipc -
EOF
sudo systemd-tmpfiles --create /etc/tmpfiles.d/mofid-auth.conf

sudo tee /etc/systemd/system/mofid-browser.service >/dev/null <<EOF
[Unit]
Description=Mofid Browser Service
Wants=network-online.target
Requires=user@$AGENT_UID.service
After=network-online.target user@$AGENT_UID.service systemd-tmpfiles-setup.service
[Service]
User=mofid-agent
Group=mofid-browser
SupplementaryGroups=mofid-agent mofid-auth-ipc
Environment=HOME=/home/mofid-agent
Environment=XDG_RUNTIME_DIR=/run/user/$AGENT_UID
Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$AGENT_UID/bus
Environment=PYTHONUNBUFFERED=1
WorkingDirectory=/home/mofid-agent
RuntimeDirectory=mofid-browser
RuntimeDirectoryMode=0750
UMask=0077
ExecStart=/opt/mofid-agent/venv/bin/python /opt/mofid-agent/browser_service.py
Restart=on-failure
RestartSec=5
StandardOutput=append:/var/log/portfolio-agent/browser.log
StandardError=append:/var/log/portfolio-agent/browser.log
[Install]
WantedBy=multi-user.target
EOF

if sudo test -f /etc/credstore.encrypted/mofid-username && sudo test -f /etc/credstore.encrypted/mofid-password; then
  sudo install -d /etc/systemd/system/mofid-browser.service.d
  sudo tee /etc/systemd/system/mofid-browser.service.d/credentials.conf >/dev/null <<'EOF'
[Service]
LoadCredentialEncrypted=mofid-username:/etc/credstore.encrypted/mofid-username
LoadCredentialEncrypted=mofid-password:/etc/credstore.encrypted/mofid-password
EOF
fi

sudo tee /etc/systemd/system/portfolio-mcp.service >/dev/null <<'EOF'
[Unit]
Description=Portfolio MCP Server
After=mofid-browser.service
Requires=mofid-browser.service
[Service]
User=portfolio-mcp
Group=portfolio-mcp
SupplementaryGroups=mofid-browser
WorkingDirectory=/opt/portfolio-mcp
ExecStart=/opt/portfolio-mcp/venv/bin/python /opt/portfolio-mcp/server.py
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/var/log/portfolio-agent
CapabilityBoundingSet=
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
StandardOutput=append:/var/log/portfolio-agent/mcp.log
StandardError=append:/var/log/portfolio-agent/mcp.log
[Install]
WantedBy=multi-user.target
EOF

sudo tee /etc/systemd/system/mofid-auth-web.service >/dev/null <<'EOF'
[Unit]
Description=Mofid Authentication Web
After=mofid-browser.service
Requires=mofid-browser.service
[Service]
User=mofid-auth-web
Group=mofid-auth-web
SupplementaryGroups=mofid-auth-ipc
WorkingDirectory=/opt/mofid-auth-web
ExecStart=/usr/bin/python3 /opt/mofid-auth-web/auth_web.py
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
AmbientCapabilities=CAP_NET_BIND_SERVICE
RestrictAddressFamilies=AF_INET AF_UNIX
[Install]
WantedBy=multi-user.target
EOF

for task in market refresh; do
  if [ "$task" = market ]; then limit=960; else limit=800; fi
  sudo tee "/etc/systemd/system/mofid-$task.service" >/dev/null <<EOF
[Unit]
Description=Mofid $task Worker
Wants=network-online.target
Requires=user@$AGENT_UID.service
After=network-online.target user@$AGENT_UID.service
[Service]
Type=oneshot
User=mofid-agent
Group=mofid-agent
WorkingDirectory=/home/mofid-agent
Environment=HOME=/home/mofid-agent
Environment=XDG_RUNTIME_DIR=/run/user/$AGENT_UID
Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$AGENT_UID/bus
Environment=PYTHONUNBUFFERED=1
UMask=0077
TimeoutStartSec=$limit
ExecStart=/opt/mofid-agent/venv/bin/python -u /opt/mofid-agent/${task}_worker.py
EOF
  sudo install -m 644 "config/systemd/mofid-$task.timer.example" "/etc/systemd/system/mofid-$task.timer"
done
sudo systemctl daemon-reload
sudo systemd-analyze verify mofid-browser.service portfolio-mcp.service mofid-auth-web.service mofid-market.service mofid-refresh.service mofid-market.timer mofid-refresh.timer
```
اگر Verify خطا داد ادامه ندهید. این Unitها پیشنهاد نصب تازه هستند، نه ادعای تطابق کامل با تمام Drop-inهای تولید.

## ۸. راه‌اندازی مرحله‌ای
```bash
sudo systemctl enable --now mofid-browser.service
sudo stat -c '%a %U %G %n' /run/mofid-browser/browser.sock /run/mofid-auth/auth.sock
sudo systemctl enable --now portfolio-mcp.service
sudo ss -ltnp | grep ':8000'
```
مطمئن شوید MCP فقط روی 127.0.0.1 گوش می‌دهد. قبل از شروع Auth Web، گواهی، basic-auth.json، فایروال و دسترسی خصوصی را کنترل کنید.
```bash
sudo systemctl enable --now mofid-auth-web.service
sudo systemctl status mofid-browser.service portfolio-mcp.service mofid-auth-web.service --no-pager
```
آزمون کامل پروتکل در [راهنمای عملیات](OPERATIONS.md) را انجام دهید. بعد از گزارش معتبر و تست موفق:
```bash
sudo systemctl enable --now mofid-refresh.timer
sudo systemctl enable --now mofid-market.timer
sudo systemctl list-timers 'mofid-*' --all
sudo install -m 644 deployment/logrotate/portfolio-agent /etc/logrotate.d/portfolio-agent
sudo logrotate -d /etc/logrotate.d/portfolio-agent
```
Timerها درخواست‌ها را بررسی می‌کنند؛ هر اجرا لزوماً به معنی اسکن تازه نیست. وضعیت نتیجه و سن گزارش را بررسی کنید.

## ۹. تونل و پایان نصب
[اتصال ChatGPT](CHATGPT.md) را انجام دهید. دستور ثبت تونل را فقط از محیط رسمی حساب خود بگیرید؛ ExecStart و فایل‌های ثبت محرمانه وابسته به ارائه‌دهنده هستند. نمونه portfolio-tunnel.service فقط مرجع است، به عنوان Unit آماده اجرا نصب نشود. پس از تست موفق، ۱۶ ابزار را با [قرارداد ابزار](TOOL_CONTRACT.md) مقایسه کنید. در پایان [راهنمای استفاده](QUICKSTART.md) را بخوانید.
