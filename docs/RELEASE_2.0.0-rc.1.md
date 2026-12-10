# Portfolio Monitor 2.0.0-rc.1

Source release candidate based on production export dated 2026-12-10 and the subsequent operational delta. The deployed host reported successful MCP initialization with 31 discovered tools, real portfolio analysis, sizing tests, action-plan tests, WAL recovery and a healthy status snapshot. The final acceptance observed 637 instruments with four trade-level horizon records each (2,548 records); ten ranked candidates were evaluated and none passed the setup gate. This is operational decision support, not an approved trading strategy.

## What is new
- Real cached Mofid portfolio replaces demo `get_portfolio`.
- `get_portfolio_analysis`, `get_portfolio_risk`, `get_position_size`, `get_strategy_status`, `get_operational_status`, `get_action_plan`.
- CLI aliases: `analysis`, `risk`, `position-size`, `strategies`, `operational`, `plan`.
- Trade-level index from the read-only status publisher, matching ISIN, horizon, source run and dates; explicit rejection reasons.
- Shared hypothetical cash and new-position risk budgets; no orders or automatic trading.
- SQLite WAL keeper with systemd dependencies, retained read-only research readers and bounded retry.
- Market/refresh systemd hardening examples.
- Release API version 2.0.0-rc.1; compatible snapshot schema 1.31.0.

## Repository layout
- `production-src/`: canonical source for mofid-agent, mofid-auth-web, portfolio-mcp, portfolio-cli, portfolio-research, portfolio-status and the CLI wrapper.
- `src/`: compatibility mirrors for previously published components; do not use old scripts as a verified new installer.
- `database/`: schema-only market and research snapshots, not account or market records.
- `config/systemd/`: examples split from unit/drop-in structure, with host-specific environment/credentials omitted; not complete deployment configuration.
- `production-src/*/requirements.txt`: observed dependency pins, not proof of installation compatibility.
- `tests/test_operational_release.py`: isolated synthetic tests, no network, brokerage or real account data.

## Deployment and configuration checklist
1. Existing configured host: use the CLI; do not reinstall or replace live files blindly. Back up source, configuration and databases before changes.
2. Fresh host: provision Ubuntu/systemd, Python and appropriate virtual environments, Chromium/Snap with sandbox enabled, the service users/groups, private state/log directories, SQLite databases and credentials. Use the actual source and systemd examples to plan service dependencies. A complete new-host installer and fresh-host integration test are not part of this RC.
3. Source directories map to `/opt/<component>` and the wrapper to `/usr/local/bin/portfolio`. Review the original component path assumptions and permissions. The local MCP listens at 127.0.0.1:8000. Do not expose it directly.
4. Set `PORTFOLIO_AUTH_URL` to your own valid HTTPS origin (port 443, no query, fragment, credentials or non-root path) in a private root-owned mode-0600 `/etc/portfolio/auth-url.env`. The example is not a real endpoint. Configure both MCP and Auth Web using the provided `95-auth-url.conf.example` drop-ins. The public source removes the deployed hardcoded host from Auth Web; it fails closed if the origin is invalid or missing. This sanitization is offline tested, not deployed to the original host.
5. Restore TLS certificates/private keys, encrypted systemd credentials (`mofid-username`, `mofid-password`), browser profile, required service environment and authorized tunnel configuration locally, never in Git. Review redacted settings before enabling a unit. Tunnel is optional for local CLI.
6. Verify permissions, authentication, backup/recovery, actual unit invocations, listener readiness, health and data timestamps on the target system. Prefer a separate test host. Do not disable Chromium sandbox or relax database access globally. Existing install guides describe earlier versions and are not an acceptance-tested RC installer.

## Example CLI
```sh
portfolio analysis
portfolio risk
portfolio strategies
portfolio plan
portfolio plan --args '{"available_cash_irr":0,"horizon":"medium","max_candidates":5}'
portfolio call get_release_status
```
Use explicit valid available cash in IRR when calculating a hypothetical allocation. Zero cash produces zero purchase quantity. A conditional candidate is not an order recommendation or authorization.

## Known evidence and limitations
- All strategies remain unapproved for trading; independent holdout, survivorship-bias removal, point-in-time universe and complete ranking validation are not established.
- The reported retrospective three-fold validation evaluated 1,275 history symbols with 8,121 simulated trades. Base-cost results: Short 4,732 (negative mean in all folds); Swing 2,144 (unstable); Medium 1,150 (positive means in all folds, exploratory); Long 95 (limited sample, one empty fold).
- Adjusted historical prices are not verified executable prices. Historical queues/price limits, actual fees, stop execution, and capital-constrained portfolio-level drawdown remain unverified. Costs are illustrative assumptions.
- `get_action_plan` reviews current holdings; it does not have a verified holding-specific sell engine. Only conditional equity entries may pass; asset-specific fund models are required. The observed acceptance rejected nine equities with `SETUP_NO_HISTORICAL_RESISTANCE` and one fund with `ASSET_SPECIFIC_GATE_REQUIRED`.
- User-supplied available cash is not broker-verified. Existing portfolio risk and outstanding orders are not fully represented by the new-position risk budget.
- Financial analysis is ratio-based; complete financial statements are missing. NAV coverage is partial, money-flow scoring evidence is unverified.
- Cached report freshness, source-run matching and trade-date checks do not constitute a verified live executable quote.
- Security audit is incomplete. Browser and Tunnel isolation, host/network firewall, externally listening print service and authentication controls need deployment-specific review. Market/refresh hardening configuration was installed, but complete scheduled-workload verification was not established in the provided logs.
- The existing production host is not changed by publishing this source. The public Auth Web origin configuration must be applied and tested separately when upgrading or deploying.
- No automatic order submission; no profitability guarantee. No full fresh-install or long-term production validation claim.

## Offline check
From the repository root, run:
```sh
python3 -m unittest discover -s tests -p test_operational_release.py
```
These tests do not call the brokerage, start MCP, read live data or test fresh deployment.
