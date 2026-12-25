# Changelog

[فارسی](CHANGELOG.md)

## staging-snapshot-2026-12-24 — Major overhaul begins

- The project has entered a major overhaul.
- Imported source that existed only on staging: decision desk, market intelligence, options, monthly reports, administration tools and collector updates.
- This is not a stable release. [Details](docs/STAGING_SYNC_2026-12-24.md)

## v0.1.0-alpha.3 — Production source synchronization (2026-12-09)

- Publishes 53 source files across Agent, MCP and Auth Web, including Global Runtime.
- Includes batch selection, incremental history storage, global analysis and ranking, NAV and money-flow modules where valid data is available.
- Includes patch sources V1 (browser lock waiting), V3 (coverage), V4 (analysis priority), V5 (diagnostics), V6 (bounded GET retries). Source presence is not functional verification.
- Adds SQLite schema with 53 objects, eight systemd examples, source, publication and dependency manifests, and project handoff documents.
- SHA256, syntax and schema reconstruction passed; Gitleaks reported no leaks.
- V7 is not integrated; unit/integration tests, clean-host deployment, backtest validation and authentication stability remain unverified.
- Deployment-specific addresses are replaced; systemd examples are not deployment-ready. No real order execution is implemented in MCP.

## v0.1.0-alpha.2 — prepared for release

- Separate Persian and English documentation.
- Expanded installation, prerequisites and AI-assisted deployment prompt.
- Architecture diagrams, illustrated ChatGPT setup and masked log examples.
- Advantages, limitations and maintainer name correction.
- No runtime code changes since alpha.1; clean-host deployment and load tests remain unverified.

## v0.1.0-alpha.1 — public alpha
- Initial source snapshot: portfolio and history collection, report generation and validation, isolated browser service, refresh worker, MCP tools, audit logging, and experimental market scanning.
- First bilingual installation and security documentation.
- Known limitations: demo portfolio tool, cached data, market scanner not historically backtested, host-specific service configuration.
