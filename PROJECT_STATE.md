# Project State

**2026-12-24: major overhaul in progress.** `production-src/` now includes the sanitized staging source. See [the sync record](docs/STAGING_SYNC_2026-12-24.md). Entries below are historical.

Production source export: 2026-12-09.
This repository contains a sanitized production snapshot.

Components:
- Mofid Agent
- Portfolio MCP
- Mofid Auth Web
- Global Market Runtime
- SQLite schema
- Sanitized systemd configuration
- Dependency manifests

Verification:
- Source archive integrity checked.
- Python syntax checked.
- SQLite schema reconstruction checked.
- Unit and integration testing not verified.

Known issues:
- Authentication status may become stale.
- Scanner may retry while authentication is expired.
- Auth Web stability requires investigation.
- Standard analysis coverage requires improvement.
- Historical Research V7 is not integrated.
- Ranking models require backtesting.

See manifests for source identity and publication hashes.
Published IP placeholders require deployment configuration.

Release version: v0.1.0-alpha.3 (experimental pre-release).
Production snapshot commit: 47e363d5fc02118c965bb3cde3e212a5c1e0ff3f.
53 source files, 8 systemd examples, 53 schema objects. Gitleaks reported no leaks in the staged publication scan. 18 files had trailing blank lines normalized; two files had deployment-specific IP placeholders. No production service changes.

## 2026-12-09 live inventory reconciliation

See [live snapshot](docs/LIVE_SNAPSHOT_2026-12-09.md) and [16-tool contract](docs/TOOL_CONTRACT.md). 34 exact, 17 whitespace-only (16 Python AST equal), 2 string-only AST differences in deployment-placeholder files; 53/53 present. The install-source mirrors are synchronized to the sanitized snapshot. The current scanner was observed failed after starting; root cause remains open. No V2 work or production modifications. Earlier schema/deployment checks are historical, not repeated. Integration testing remains NOT_VERIFIED.
