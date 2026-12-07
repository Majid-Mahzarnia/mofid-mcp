# Logs and troubleshooting

[فارسی](LOGS.md)

| Path | Purpose |
|---|---|
| `/var/log/portfolio-agent/mcp.log` | MCP server |
| `/var/log/portfolio-agent/browser.log` | Browser service |
| `/var/log/portfolio-agent/refresh.log` | Refresh |
| `/var/log/portfolio-agent/tunnel.log` | Tunnel |
| `/var/log/portfolio-agent/audit.log` | Tool audit |

Logrotate rotates daily and retains 90 rotations. The following are synthetic excerpts based on source fields, with values masked and some field types changed for illustration. They are not real logs. Tunnel and MCP library messages depend on the installed version and are not simulated here.

## Browser, audit and refresh examples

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

## Diagnostics on the project server

```bash
clear
sudo ls -l /var/log/portfolio-agent/
sudo tail -n 50 /var/log/portfolio-agent/audit.log
sudo tail -n 50 /var/log/portfolio-agent/refresh.log
sudo tail -n 50 /var/log/portfolio-agent/tunnel.log
sudo journalctl -u portfolio-mcp -u mofid-browser -u mofid-refresh -u portfolio-tunnel -n 100 --no-pager
sudo logrotate -d /etc/logrotate.d/portfolio-agent
```

On AUTH_REQUIRED, stop refresh and check authentication. RETURNED is not proof of business success. Never publish unsanitized logs.
