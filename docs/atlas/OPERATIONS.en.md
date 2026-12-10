# ATLAS operations and troubleshooting

[فارسی](OPERATIONS.fa.md) · [Install](INSTALL.en.md) · [Technical reference](REFERENCE.en.md)

## Daily operational checklist

1. Confirm the panel opens on the configured HTTPS origin. Confirm the snapshot age, scanner's last success, and source observation dates.
2. Check Mofid authentication and financial-report refresh separately. Cached AUTHENTICATED is not proof of a new provider login.
3. Check market coverage and quality. Distinguish **any history** from history ready for research (at least 60 stored adjusted candles); an inactive timer-triggered oneshot between runs can be normal.
4. Check local MCP and tunnel independently. A working panel does not require the external tunnel.
5. Check disk free space, scheduled backup results and diagnostic events. Investigate sustained failures rather than repeatedly restarting a service.

## Read-only host diagnostics

Run on the actual Ubuntu host over trusted SSH. Do not paste credentials, raw browser profiles, runtime environment files or unreviewed private logs into issues.

```bash
clear
portfolio-control-admin status
portfolio-control-admin inventory
portfolio verify
systemctl list-timers --all 'portfolio-*' 'mofid-*'
ss -ltn '( sport = :443 or sport = :8765 or sport = :8000 or sport = :8080 )'
df -h /
free -h
```

The inventory is intended to show configuration names, not values. For specific service failures:

```bash
clear
systemctl status portfolio-control-gateway.service --no-pager -l
journalctl -u portfolio-control-gateway.service -n 60 --no-pager
systemctl status portfolio-control-center.service --no-pager -l
journalctl -u portfolio-control-center.service -n 60 --no-pager
systemctl show portfolio-control-broker.service -p ActiveState -p SubState -p Result -p NRestarts
```

Use the equivalent unit name for scanner, browser, publisher, research, validation or tunnel. Inspect logs locally; redact identifiers, account data, URLs containing secrets and tokens before sharing.

## Troubleshooting decision table

| Symptom | Diagnose | Next action |
| --- | --- | --- |
| HTTPS connection refused | Listener, gateway state, firewall/NAT | Restore gateway only after configuration check; verify upstream routing |
| Certificate warning | Fingerprint, SAN, system clock, origin | Establish trust after independent verification; use appropriate TLS if browser rejects lifetime |
| Nginx permission or read-only error | Gateway journal, sandbox runtime paths | Keep ProtectSystem=strict; check that client/proxy/fastcgi/uwsgi/scgi temp paths are inside the writable runtime directory |
| PID path missing during manual nginx -t | RuntimeDirectory created by systemd | Test in the service's sandbox; do not conclude that valid syntax is a failed live gateway |
| HTTP 401 | Panel login/session or expired cookie | Sign in again; confirm role and exact origin |
| HTTP 403 | Host/Origin, CSRF, role or reauthentication failure | Use configured origin, reload session, verify permission; do not disable checks |
| HTTP 429 | Rate limiting | Wait for cooldown; do not repeatedly retry passwords |
| HTTP 503 or request ID | Missing snapshot or IPC/service failure | Correlate request ID in Troubleshooting and service journal |
| No candles | New host, insufficient history, bad ISIN or rejected rows | Check collector state, freshness and symbol identity; allow history collection |
| Empty heatmap | Selected interval lacks sufficient observations | Try a shorter interval; inspect actual valid history |
| Snapshot stale | Publisher or data source problem | Check portfolio-status.service/timer and logs; check disk and worker health |
| Mofid AUTH_REQUIRED | Session expired or guard blocked | Initiate authorized login; complete real OTP when requested |
| CREDENTIALS_UNAVAILABLE | Encrypted credentials missing or inaccessible | Configure through supported Settings workflow, inspect browser service |
| OTP rejected/expired | Challenge changed or code invalid | Check current challenge, clock and provider SMS; never paste OTP into support tickets |
| Scanner waiting / cooldown | Provider quota, retry state, timer cycle | Inspect diagnostics; do not remove rate safeguards or force repeated requests |
| MCP GET returns 406 | Normal for a GET without expected negotiation | Run portfolio verify for actual MCP tool discovery and checks |
| Tunnel not ready | Runtime registration, DNS, route, outbound TLS, provider policy | Check local health and official provider instructions; no bypass of regional or account restrictions |
| Research/backtest service inactive | Scheduled oneshot is between runs | Check corresponding timer and last result before restarting |
| Database busy or low disk | SQLite writer contention, storage, WAL, backup | Inspect current jobs and free space; never delete active WAL/SHM files |
| Upgrade fails | Installer phase and upgrade log | Verify rollback and old UI; preserve evidence, do not rerun blindly |

## Controlled service management

Use Infrastructure as admin to request allowed start/stop/restart or timer enable/disable. Reauthenticate and confirm the exact unit. Requests can be queued; a successful request is not proof that the next job succeeded. Monitor the unit and the actual report timestamp. Critical browser/WAL stop operations are restricted. No arbitrary shell command is provided by the panel.

Use SSH for host-level changes: TLS, public origin, SSH keys, unsupported service configuration, and new tunnel enrollment. Before modifying files, back up exact paths and record the old service states.

## Settings and credentials

| Setting | Range/default |
| --- | --- |
| refresh_seconds | 5–120 / 15 |
| snapshot_stale_seconds | 60–3600 / 360 |
| search_limit | 10–250 / 100 |

Use Settings to rotate authorized Mofid username/password and supported existing tunnel secret variables. Existing secrets are not revealed by the UI. A supported secret rotation verifies local health and may restore the previous file on failure. New tunnel enrollment requires the provider's authorized workflow.

Admin host commands:

```bash
portfolio-control-admin status
portfolio-control-admin inventory
portfolio-control-admin rotate-tls
portfolio-control-admin change-origin
```

Rotation/change operations are mutating; review the prompts and keep SSH available. Changing origin affects browser Host/Origin checks and the MCP auth link. Verify HTTPS fingerprint and sign-in afterward. Panel passwords are hashed with PBKDF2; password rotation invalidates the user's sessions.

## Backups and recovery

| Location | Purpose |
| --- | --- |
| /var/backups/portfolio | Core backup area |
| /var/backups/portfolio-control-center | UI migration and upgrade backups |
| /var/log/portfolio-control-center | Installer and upgrade logs |
| /var/lib/portfolio-control-center/users.db | UI account, session, setting and audit state |
| /home/mofid-agent/database/market.db | Market history |
| /var/lib/portfolio-research/research.db | Research history |
| /etc/portfolio-control-center | Private panel configuration and TLS |
| /etc/credstore.encrypted | Host-bound encrypted credentials |

Keep backups private, encrypted and access-controlled. Use the supported backup service or a consistent SQLite backup API; do not copy live database files as though a raw copy were a consistent backup. Verify restore on an isolated host, do not restore a live broker profile onto a second active host, and re-provision host-bound credentials when required.

- Upgrade rollback: installer failure handling restores previous UI files and services where supported. Inspect its log and the specific atlas-upgrade backup before further action.
- Migration rollback: `portfolio-control-admin rollback` restores the previous Auth Web arrangement; it is **not** a generic latest-upgrade undo. It can stop the new panel and move 443 back to legacy Auth Web.
- Initial enrollment recovery: CC_RECOVER_PRE_ENROLL=1 is only for the guarded pre-enrollment case (old Auth Web active, new units absent, core origin unchanged, zero UI users). The installer refuses other cases.
- Complete disaster recovery: use a dedicated replacement host and verified backups; restore data according to schema/version, reconfigure TLS, credentials and tunnel, and run acceptance checks.

## Report a reproducible issue

Include release, Ubuntu version, affected page, UTC timestamp, request ID, exact non-secret error, relevant unit status, whether data is cached or live, and a minimal reproduction. Include a redacted screenshot only if it reveals no private account details. Use the public issue tracker for non-sensitive reports; report security issues privately to the maintainer.
