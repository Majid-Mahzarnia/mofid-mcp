# همگام‌سازی کد سرور staging — ۲۴ دسامبر ۲۰۲۶ / Staging source sync

این سند ثبت می‌کند چه کدی از سرور staging به مخزن منتقل شده است. وجود کد به معنای تأیید عملکرد آن نیست.
This records which source was imported from the staging host. Presence in the repository is not functional verification.

## مسیرها / Mapping

| Staging | Repository |
| --- | --- |
| `/opt/mofid-agent`, `/opt/portfolio-mcp`, `/opt/portfolio-research` | `production-src/<same name>` |
| `/opt/portfolio-codal-collector` | `production-src/portfolio-capital/codal` |
| `/opt/portfolio-mcp/capital_tools.py` | `production-src/portfolio-capital/mcp/capital_tools.py` |
| `tsetmc-collector-v1/code` | `production-src/portfolio-capital` |
| `/opt/portfolio-control-center` (deployed panel) | `production-src/portfolio-control-center` |
| `/opt/atlas-*` | `production-src/atlas-*` |
| `/usr/local/sbin` helpers | `production-src/host-tools` |
| systemd units and drop-ins absent from the repository | `config/systemd/*.example` |
| `history_retry_state` table, Codal schema | `database/` |

## عمداً منتقل نشده / Intentionally not imported

- Databases, reports, logs, credentials, sessions, keys, environment files and `.bak` copies.
- Private account values in `portfolio-mcp/monthly_identity_resolution.py`: emptied, the rule is inactive until configured privately.
- Deployment addresses in `portfolio-control-center/server.py`: replaced by `192.0.2.1` and `atlas.example.com`.
- `mofid-auth-web/auth_web.py`, `portfolio-cli/` and `portfolio-mcp/status_tools.py`: the repository versions are newer or free of fixed addresses, so they were kept.
- Existing systemd templates that differ only in host-specific entries were kept.

`src/` still mirrors an older snapshot. `production-src/` is canonical. `atlas-desk/manifest.json` holds the hashes of the unsanitized deployed files.

## وضعیت / Status

Market scanning, account report refresh and the Codal and TSETMC collectors had open faults on staging at export time. Do not deploy this snapshot as a release.

### ناسازگاری‌های شناخته‌شده با تست‌ها / Known test mismatches

The imported source was not altered to satisfy older tests:

- `test_capital_tsetmc_catalog_refresh.py`: staging no longer rejects a catalog older than 48 hours.
- `test_capital_mcp.py`: `portfolio-mcp/server.py` already contains the capital extension, so the patch step refuses it.
- Workflows with frozen-source guards are expected to fail until they are revised.

### افزوده در ۲۵ دسامبر / Added on 2026-12-25

- `production-src/host-tools/install-market-global-integration`: a one-off patcher dated 2026-12-08, missed by the first import. It is kept for the record and is not part of the `staging-snapshot-2026-12-24` tag. Do not run it as an installer.
