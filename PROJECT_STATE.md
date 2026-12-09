# Project State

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
