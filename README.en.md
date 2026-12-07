# Mofid MCP — Iranian Stock Market

[فارسی](README.md)

**Version:** `v0.1.0-alpha.1` — public experimental alpha.

An independent integration for AI-assisted Mofid brokerage portfolio monitoring and Iranian stock-market research. Current capabilities include cached portfolio reporting, transaction-history collection, refresh requests and status checks. Standalone market scanning is experimental and has no historical backtest. AI-assisted asset management and order execution are roadmap goals, not current trading features. Not an official Mofid product.

## Architecture

![System architecture](docs/images/system-architecture.svg)

![Report refresh workflow](docs/images/report-workflow.svg)

![Security architecture](docs/images/security-architecture.svg)

These diagrams describe the alpha source and recommended private deployment, not a verified production topology. FastMCP uses streamable HTTP on loopback and communicates through a Unix socket with an isolated browser service. The stack uses Python, Playwright, systemd and logrotate.

## Documentation

- [Step-by-step installation](docs/INSTALL.en.md)
- [Illustrated ChatGPT setup](docs/CHATGPT.en.md)
- [Server logs and troubleshooting](docs/LOGS.en.md)
- [Example prompts and responses](docs/EXAMPLES.en.md)
- [Security](SECURITY.en.md)
- [Roadmap](ROADMAP.en.md)
- [Changelog](CHANGELOG.en.md)

## Quick example

**Prompt:** Analyze the latest valid portfolio report and explain data freshness limitations.

**Illustrative response (not actual financial data):**

| Field | Example |
|---|---|
| Portfolio value | [MASKED] |
| Profit/loss | [MASKED] |
| Report time | [REPORT_TIMESTAMP] |
| Source | Cached report |

## Security

Never publish credentials, OTPs, cookies, account reports or tunnel registration files. Keep the MCP endpoint private and authenticated. Do not use demo portfolio values as real account data.

## Installation support

- Telegram: [@majid_mahzarnia](https://t.me/majid_mahzarnia)
- WhatsApp: `@nima_mahzarnia`
- Bale: `@majidmahzarnia`

## Status

[Public alpha release](https://github.com/Majid-Mahzarnia/mofid-mcp/releases/tag/v0.1.0-alpha.1). Clean-server deployment has not been independently validated. Documentation on main may be newer than the release tag.

## License

[MIT License](LICENSE) — Copyright (c) 2026 Majid Mahzarnia.
