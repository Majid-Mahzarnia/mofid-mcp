# Portfolio Monitor ATLAS — v3.0.0-rc.1

**Release candidate / pre-release — 2026-12-10.** Integrated ATLAS web interface with the existing Mofid MCP core v2.0.0-rc.2. The core VERSION remains unchanged for compatibility. Source on main includes the core, database schemas, CLI, research/validation/backtest, deployment templates, integrated authentication, ATLAS installer and tests. No real account data, keys, credentials, browser profiles or production databases are part of the release.

## What is new
- Responsive bilingual RTL/LTR interface, dark/light themes, global search.
- Real adjusted daily candlesticks, line/volume/MA20 charts, historical-return heatmap and portfolio allocation.
- Live scanner progress and animated states for actual running systemd jobs; no invented completion percentages.
- HTTPS port 443, self-signed certificate, four-character minimum panel password by request, optional MFA, separate Mofid OTP bridge, RBAC, encrypted credentials, diagnostics and restricted control broker.
- Automatic fresh-host or existing-Control-Center upgrade path, backups and rollback of supported operations. Existing core, data, users and TLS are preserved on upgrade.

## Installation
Download `one-click-install.sh` and `SHA256SUMS` from this release. Review the script, verify the checksum and run in an interactive root terminal on dedicated Ubuntu/systemd.

```bash
sha256sum --ignore-missing -c SHA256SUMS
sudo bash one-click-install.sh
```

The installer bootstraps necessary Ubuntu packages, Python environments, Chromium, core database schemas, CLI, MCP, services, timers, Nginx, TLS and Control Center. On a working deployment it updates Control Center only. Internet access to Ubuntu/Snap/Python/GitHub package sources is required. Fresh host starts with no market history. Configure the authorized broker account and complete any provider OTP; enroll an authorized OpenAI tunnel separately. No secrets from the old host are copied, no public MCP listener, no automatic trading. The installer does not change external NAT or firewall rules. A four-character password is insecure for an internet-facing administrator; use a strong unique password. Trust the self-signed certificate only after independently checking its fingerprint.

## Verified on Agent
- CONTROL_CENTER_ATLAS_UPGRADE: PASS
- ATLAS_HTTPS_ACCEPTANCE: PASS
- ATLAS_REAL_SNAPSHOT: PASS (1612 symbols)
- ATLAS_BROWSER_IPC / ATLAS_AUTH_IPC: PASS
- ATLAS_REAL_HEATMAP: PASS (1282 symbols)
- ATLAS_REAL_CANDLES: PASS (90 actual observations)
- ATLAS_HTTPS_LOGIN_RBAC_ASSETS: PASS
- Synthetic tests: SQLite query fixture, password rotation, optional MFA, RBAC/CSRF, search, OTP mock, diagnostics and broker allowlist.

## Limitations
Fresh Ubuntu VM end-to-end install, browser visual/mobile QA, actual new provider login/OTP, external tunnel enrollment and live rollback acceptance are not fully verified. Historical charts and cached prices are not verified live quotes. No independent investment strategy approval or comprehensive security audit. Full source is supplied as a source archive; dependencies are downloaded at install time, not vendored as an offline installer.

See [Control Center documentation](../control-center/README.md) and [core release notes](RELEASE_2.0.0-rc.2.md).
