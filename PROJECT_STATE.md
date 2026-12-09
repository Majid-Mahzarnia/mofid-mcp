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
