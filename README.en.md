# Mofid MCP — Iranian Stock Market


> **Current snapshot (2026-12-09):** [live reconciliation](docs/LIVE_SNAPSHOT_2026-12-09.md) and [16-tool contract](docs/TOOL_CONTRACT.md). Canonical sanitized source is in production-src; src mirrors it. The earlier installation recipe alone does not cover all Auth Web and Scanner services; inspect config/systemd examples and restore private deployment configuration separately. Clean installation and integration tests remain unverified. No V2 upgrade or production deployment is part of this sync.

[فارسی](README.md)

**Version:** `v0.1.0-alpha.3` — experimental production-source snapshot.

An independent integration for AI-assisted Mofid brokerage portfolio monitoring and Iranian stock-market research. Current capabilities include cached portfolio reporting, transaction-history collection, refresh requests and status checks. Standalone market scanning is experimental and includes backtest modules whose validity remains unverified. AI-assisted asset management and order execution are roadmap goals, not current trading features. Not an official Mofid product.


## New in this snapshot

- Market scanning, incremental history, global analysis, NAV, money flow and MCP progress reporting.
- Three application components under [production-src](production-src/), [schema](database/schema.sql) and [systemd examples](config/systemd/).
- [Full changelog](CHANGELOG.en.md), [project state](PROJECT_STATE.md) and [handoff](docs/PROJECT_HANDOFF.md).
- Experimental snapshot; independent installation and complete operational validation remain unverified.

## Advantages and disadvantages

### Advantages

- Conversational access to cached Mofid portfolio and financial reports without repeatedly opening the brokerage website.
- Less manual work collecting information and preparing analytical reports, with automated refresh requests.
- Analysis of asset allocation, profit and loss, and concentration using available validated report data.
- Experimental market research and candidate discovery through the standalone market scanner.
- Local report storage on a user-managed server, configurable access controls, and separation of the browser and MCP services.
- Recovery of the last valid report after a failed refresh, with audit logging for monitoring and troubleshooting.
- MIT-licensed source code that can be inspected, customized and extended.
- Reduced risk of unintended order execution in this alpha because trading tools are not implemented.

### Disadvantages and limitations

- Alpha-stage software; long-term stability, clean-host deployment and load performance have not been independently validated.
- Portfolio data is cached rather than necessarily live; report timestamps and refresh status must be checked.
- Dependence on Mofid website structure and authentication; site changes, expired sessions, CAPTCHA or OTP challenges may interrupt refreshes.
- Requires hosting, technical installation, maintenance, monitoring, dependency updates and storage management.
- Potential hosting, network, ChatGPT subscription and OpenAI Platform costs, depending on connection method and account terms.
- Sensitive financial data may be exposed through misconfiguration, unauthorized access or unsanitized logs. AI processing is also subject to the selected provider's data policies; local report storage does not guarantee that all data remains local.
- AI may misinterpret data or produce incorrect analysis; outputs must be checked against official reports and reliable data.
- Standalone experimental market scanning includes backtest modules whose validity remains unverified and cannot guarantee returns or price predictions.
- Automated asset management and buy/sell order execution remain roadmap goals.
- Independent project without official Mofid support or guaranteed continued compatibility.

**Summary:** Intended for AI-assisted reporting, portfolio monitoring and research, not as a replacement for official trading systems or professional investment advice.

## Hardware, software and subscription requirements

Hardware figures are suggested starting estimates for a single user, not validated minimums or benchmark results. Recorded software versions do not guarantee compatibility.

| Requirement | Specification | Status |
|---|---|---|
| CPU | 2 vCPU starting estimate; 4 recommended | Suggested; not benchmarked |
| RAM | 4 GB starting estimate; 8 GB recommended | Suggested; Chromium workload dependent |
| Storage | 20 GB free SSD starting estimate; 40 GB recommended | Suggested; depends on report and log growth |
| Host | Dedicated physical host, VM or VPS with sudo | For documented deployment |
| Operating system | Ubuntu Server AMD64 with systemd; recorded environment 26.04.1 | Other versions not validated |
| Python environment | Recorded Python 3.14.4, pip and separate venvs | Minimum version unknown |
| Dependencies | MCP 1.30.0, Playwright 1.65.3, OpenPyXL 3.1.5; two requirements.txt files | Source-pinned; verify installability |
| Browser | Chromium Snap and suitable interactive authentication environment | Required for current approach |
| System utilities | Git, snapd, logrotate, systemd, loginctl | Required for documented deployment |
| Network | DNS and HTTPS to Mofid, market sources, package repositories and api.openai.com:443 for tunnel | Required by enabled feature |
| Mofid account | Active account with report access; personal authentication and OTP when required | Required for real reports |
| ChatGPT subscription | Business or Enterprise/Edu for full MCP; Pro for supported read/fetch connections | Official availability; workspace permission required |
| Workspace permission | Business admin/owner; Enterprise/Edu role-dependent RBAC | Required to create or publish connection |
| OpenAI Platform account | Organization with Secure MCP Tunnel access, tunnel ID and runtime API key | For private tunnel method |
| Tunnel permissions | Tunnels Read + Manage to create; Tunnels Read + Use to run/select; target workspace association | For private tunnel method |
| Costs | MIT source has no license fee; hosting, network, subscriptions and Platform services depend on account terms | No fixed price or free tunnel guarantee |
| AI-assisted installation | Authorized terminal or SSH tool; otherwise user executes commands | Optional for assisted installation |
| Public domain and IP | Private tunnel needs no inbound firewall opening or public MCP domain | Recommended private approach; public plugin submission differs |
| Database and GPU | No external database or GPU requirement in current source; local reports | Current architecture |
| Backups and monitoring | Private report storage, log growth control, encrypted backups and service monitoring | Recommended operational practice |

[Official MCP connection documentation](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt) · [Secure MCP Tunnel documentation](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)

## Install using your own AI assistant

Give your AI assistant the prompt below together with the repository URL. Actual execution depends on authorized terminal or SSH access and the assistant's capabilities. Personal authentication and permissions require your participation.

```text
Securely install and configure Mofid MCP — Iranian Stock Market from this repository on my own server:
https://github.com/Majid-Mahzarnia/mofid-mcp

Act as a Linux, Python, security and MCP specialist. Inspect the actual source, release, dependency files and deployment configuration before executing anything. Read README.en.md, docs/INSTALL.en.md, docs/CHATGPT.en.md and docs/LOGS.en.md.
1. Perform read-only checks of OS, architecture, CPU, RAM, free disk, network, sudo access, existing services and version compatibility. Report prerequisites and gaps in a table. Verify current ChatGPT, OpenAI Platform and tunnel eligibility against official documentation.
2. Present an installation plan, exact file paths, risks and rollback before changes. Prefer an isolated host. Do not modify existing services without authorization.
3. If you have authorized terminal or SSH execution, carry out safe steps; otherwise provide complete copyable commands one step at a time. Start each shell script with clear. Verify each step and stop on failures.
4. Configure separate service users, venvs, Chromium, dependencies, private reports and logs, file permissions and systemd. Derive the target UID dynamically. Validate initial authentication and report before enabling the timer and logrotate.
5. Require me to complete passwords, OTP, CAPTCHA and tunnel registration through trusted official interfaces. Never expose credentials in chat, Git, public logs or visible commands. Do not bypass security challenges.
6. Keep MCP on loopback, configure an authenticated private tunnel using official instructions and guide me through the authorized ChatGPT workspace connection. Do not open public inbound ports. Obtain approval before subscriptions, charges, firewall changes or access grants.
7. Test test_connection, browser_status, get_mofid_report and refresh tools. Treat get_portfolio as demo data. Check report timestamps and refresh status. Do not submit buy or sell orders.
8. Document all five log paths, service status, masked examples, updates, backups and rollback. Deliver a final PASS/FAIL table with actual evidence; never claim an unexecuted or unverified step succeeded.
Goal: complete deployment within your actual tools and permissions, identifying any personal actions or unavailable access explicitly.
```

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
