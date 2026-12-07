# لاگ‌ها و عیب‌یابی

[English](LOGS.en.md)

| مسیر | کاربرد |
|---|---|
| `/var/log/portfolio-agent/mcp.log` | سرور MCP |
| `/var/log/portfolio-agent/browser.log` | سرویس مرورگر |
| `/var/log/portfolio-agent/refresh.log` | به‌روزرسانی |
| `/var/log/portfolio-agent/tunnel.log` | تونل |
| `/var/log/portfolio-agent/audit.log` | ثبت فراخوانی ابزارها |

چرخش روزانه و نگهداری ۹۰ نسخه با Logrotate. نمونه‌های زیر ساختگی و مبتنی بر فیلدهای سورس هستند؛ مقادیر پوشانده شده‌اند و نوع برخی فیلدها برای نمایش تغییر کرده است. خروجی واقعی سرور نیستند. پیام‌های اختصاصی تونل و کتابخانه MCP به نسخه نرم‌افزار وابسته‌اند و در اینجا شبیه‌سازی نشده‌اند.

## نمونه خروجی مرورگر، ثبت وقایع و به‌روزرسانی

```text
BROWSER IPC READY
```

```json
{"timestamp":"[TIME]","timestamp_utc":"[UTC]","service":"portfolio-mcp","pid":"[PID]","event":"TOOL_START","request_id":"[ID]","tool":"get_mofid_report"}
{"timestamp":"[TIME]","timestamp_utc":"[UTC]","service":"portfolio-mcp","pid":"[PID]","event":"TOOL_END","request_id":"[ID]","tool":"get_mofid_report","status":"RETURNED","duration_ms":"[MASKED]","result_type":"dict"}
```

```json
{"timestamp":"[UTC]","service":"mofid-refresh","event":"REFRESH_START","request_id":"[ID]","trigger":"MCP_REQUEST"}
{"timestamp":"[UTC]","service":"mofid-refresh","event":"STAGE_START","stage":"PORTFOLIO"}
{"timestamp":"[UTC]","service":"mofid-refresh","event":"STAGE_END","stage":"PORTFOLIO","status":"PASS","duration_seconds":"[MASKED]"}
{"timestamp":"[UTC]","service":"mofid-refresh","event":"SOURCE_VALIDATION","status":"PASS"}
{"timestamp":"[UTC]","service":"mofid-refresh","event":"REFRESH_END","request_id":"[ID]","status":"SUCCESS","duration_seconds":"[MASKED]","portfolio_rows":"[MASKED]","transaction_records":"[MASKED]","order_records":"[MASKED]"}
```

```json
{"timestamp":"[UTC]","service":"mofid-refresh","event":"PREVIOUS_REPORT_RESTORED"}
{"timestamp":"[UTC]","service":"mofid-refresh","event":"REFRESH_END","request_id":"[ID]","status":"AUTH_REQUIRED","error_type":"RuntimeError"}
```

## دستورات بررسی روی سرور پروژه

```bash
clear
sudo ls -l /var/log/portfolio-agent/
sudo tail -n 50 /var/log/portfolio-agent/audit.log
sudo tail -n 50 /var/log/portfolio-agent/refresh.log
sudo tail -n 50 /var/log/portfolio-agent/tunnel.log
sudo journalctl -u portfolio-mcp -u mofid-browser -u mofid-refresh -u portfolio-tunnel -n 100 --no-pager
sudo logrotate -d /etc/logrotate.d/portfolio-agent
```

در صورت AUTH_REQUIRED، به‌روزرسانی را متوقف و احراز هویت را بررسی کنید. RETURNED به معنای موفقیت قطعی تجاری نیست. لاگ‌ها را بدون پالایش منتشر نکنید.
