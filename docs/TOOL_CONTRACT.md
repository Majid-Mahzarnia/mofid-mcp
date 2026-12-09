# MCP tool contract / قرارداد ابزارها

Source: `production-src/portfolio-mcp/server.py` (sanitized snapshot). All 16 tools take no arguments. No tool places orders. Return shapes are source-level contracts, not live integration test results.

| # | Tool | Return | توضیح |
|---:|---|---|---|
| 1 | `test_connection()` | dict | اتصال و زمان UTC سرور |
| 2 | `get_portfolio()` | dict | داده نمونه TEST؛ نه پرتفوی واقعی |
| 3 | `browser_status()` | dict | وضعیت Browser |
| 4 | `browser_open()` | dict | باز کردن صفحه عمومی در پروفایل آزمایشی |
| 5 | `get_login_status()` | dict | بررسی وضعیت احراز هویت |
| 6 | `browser_inspect()` | dict | بازرسی صفحه عمومی |
| 7 | `browser_screenshot()` | Image | تصویر JPEG صفحه عمومی |
| 8 | `browser_session_status()` | dict | وضعیت پروفایل آزمایشی |
| 9 | `get_mofid_report()` | dict | گزارش مالی کش‌شده واقعی به IRR |
| 10 | `refresh_mofid_report()` | dict | درخواست Refresh غیرهمزمان |
| 11 | `get_mofid_refresh_status()` | dict | وضعیت Refresh |
| 12 | `request_mofid_login()` | dict | شروع احراز هویت؛ OTP فقط در صفحه امن |
| 13 | `get_mofid_auth_status()` | dict | وضعیت احراز هویت |
| 14 | `get_market_opportunities()` | dict | کاندیداهای پژوهشی بازار و رتبه‌بندی افق‌ها |
| 15 | `refresh_market_scan()` | dict | صف درخواست اسکن بازار |
| 16 | `get_market_scan_status()` | dict | وضعیت اسکن و پیشرفت |

## Source docstrings

### `test_connection`

Check connectivity to Portfolio Server.

### `get_portfolio`

Return demonstration portfolio data.

### `browser_status`

Check connectivity to the isolated Mofid browser service.

### `browser_open`

Open the public EasyTrader page in an isolated test browser.

### `get_login_status`

Check whether Mofid authentication has been configured.

### `browser_inspect`

Inspect visible fields and text on the public Mofid login page.

### `browser_screenshot`

Capture a screenshot of the public Mofid page using a temporary profile.

### `browser_session_status`

Report public-test profile configuration. No real account session is used.

### `get_mofid_report`

Read the latest locally generated Mofid financial summary and portfolio in IRR. This is a cached report, not a live quote. No trading actions are available.

### `refresh_mofid_report`

Request a read-only refresh of Mofid portfolio and historical financial reports. Returns queue status without waiting for the browser operation to finish.

### `get_mofid_refresh_status`

Check the current Mofid refresh operation, last successful update, and authentication status.

### `request_mofid_login`

Start Mofid authentication when the user requests account information and the existing session has expired. Uses credentials stored on Agent. If OTP is required, direct the user to the protected authentication page. Never request OTP in chat. Authentication success automatically queues portfolio refresh.

### `get_mofid_auth_status`

Check authentication progress. If OTP_REQUIRED, ask the user to use the protected web page. If AUTHENTICATED, check refresh status and continue the original financial report request using the latest report.

### `get_market_opportunities`

Return research candidates for the Iran stock market. Includes ten eligible candidates per investment horizon, equities and funds, moderate risk profile, technical scores, fundamental scores where available, liquidity and risk scores. Check freshness and last trade date before using prices. Scores are not probabilities of future profit. No trading action is performed.

### `refresh_market_scan`

Queue an updated read-only market analysis. Returns immediately without waiting for the scan. Use get_market_scan_status to check completion.

### `get_market_scan_status`

Return market scanner status, latest successful report, report age, pending request and processing stage.

## Usage and safety

- Real holdings: `get_mofid_report`, never `get_portfolio` (demo).
- Refresh: `refresh_mofid_report` then `get_mofid_refresh_status`; authenticate only when needed. Never collect OTP in chat.
- Market: `refresh_market_scan` then `get_market_scan_status` (including live_progress when available) then `get_market_opportunities`. Inspect timestamps, scope, coverage, last trade date, evidence and limitations. Cached analysis is not a live quote; score is not a probability.
- IPC failures may return ERROR/error_type; screenshot can raise RuntimeError. Refresh requests do not guarantee success.
- Deployment-specific authentication URL is replaced with TEST-NET placeholder in public source; restore only on target host.
