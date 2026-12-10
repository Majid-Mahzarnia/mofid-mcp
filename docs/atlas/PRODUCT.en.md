# ATLAS — Product guide

[فارسی](PRODUCT.fa.md) · [Installation](INSTALL.en.md) · [Operations](OPERATIONS.en.md) · [Technical reference](REFERENCE.en.md)

Portfolio Monitor ATLAS is a self-hosted research and operations workspace for the Iranian capital market and an authorized Mofid brokerage account. It brings together historical market collection, portfolio monitoring, research and model diagnostics, and infrastructure control. The system is independent of Mofid; it does not place orders or guarantee returns.

**Version:** Control Center 3.0.0-rc.1, with core 2.0.0-rc.2. The release is a pre-release.

## Who uses ATLAS?

| Role | Typical task |
| --- | --- |
| Viewer | Explore public market data, stored charts and research reports |
| Analyst | Investigate securities, historical statistics and preliminary financial ratios |
| Operator | Inspect services, scanner and local infrastructure health |
| Administrator | Access the shared private brokerage report, manage users, start authentication, change supported settings, inspect audit and control allowed services |

Viewer and Analyst currently share the public-market access boundary; Analyst is not an entitlement to a private brokerage account. Operator may inspect infrastructure but only an admin can submit the sensitive service actions. UI users are not independent broker accounts.

## What the product includes

| Module | What it provides |
| --- | --- |
| Overview | Data coverage, adjusted price chart, return heatmap, ranking and scanner status |
| Market & scanner | Direct local scanner status, historical coverage counts, stage and live activity |
| Market explorer | Symbol/ISIN search, normalization of Persian/Arabic characters, pagination and drill-down |
| Symbol research | Daily OHLC chart, line mode, MA20, volume, pointer/keyboard inspection and 30/90/120/240/500 stored-observation ranges |
| Historical research | Technical indicators and historical return statistics where validated source data exists |
| Heatmap | Equal-size historical adjusted-return tiles; interval and asset type filter; click to inspect |
| Portfolio | Cached real holdings, allocation donut and summary for the authorized admin |
| Fundamentals | Validated financial-cache fields and preliminary ratio research, not full company valuation |
| Statistical ranking | Exploratory candidate scores, positive-day filters, liquidity and risk context from stored sources |
| Quality & validation | Model evidence, backtest and temporal-validation summaries, risk, NAV and money-flow quality where available |
| Universe | Market coverage and inferred instrument classification |
| Scanner diagnostics | Aggregate error categories and coverage gaps |
| Infrastructure | Local service topology, actual systemd state, RAM/disk, sampled load average and active job indicators |
| MCP tools | Admin-visible tool inventory and local endpoint checks; full callable tools are exposed through MCP/CLI |
| Mofid login | Start authorized login, check status, submit provider OTP when required, enable collection after authentication |
| Settings | Refresh interval, stale threshold, search limit; broker credential and supported existing tunnel-secret rotation |
| Users | Create users, assign roles, rotate passwords; optional TOTP during creation |
| Audit / errors | Recent bounded audit records, diagnostic identifiers and JSON export |
| My account | Change panel password; sessions are invalidated on rotation |

## A first tour

1. Install using the [release installer](INSTALL.en.md), verify the TLS fingerprint, and sign in to the panel.
2. On Overview, inspect the snapshot status and timestamp before interpreting any chart. A fresh snapshot can still contain older source observations.
3. Search a symbol using its name or ISIN (Ctrl+K). Select a result. In a symbol view switch between candle and line modes, toggle MA20, choose a range, and inspect OHLC/volume.
4. Use the return map to compare observed historical sessions. A green tile represents a positive return for the chosen historical interval; it is not a buy signal.
5. Check the private Portfolio after the administrator has completed Mofid authentication and requested a report refresh.
6. In Market & scanner distinguish current worker activity from cumulative market coverage. The bar is based on actual counts; an indeterminate animation means a running job without a measured completion percentage.
7. Open Infrastructure to inspect local MCP response, tunnel health, service states and machine resources. Use the error center to correlate a request ID.

## Reading charts correctly

- OHLC and volume are adjusted daily history from the local database. Data is bounded to 500 observations per request. A chart does not imply live quotes.
- Monetary values are Iranian rial (IRR), unless a source explicitly states otherwise. One toman is ten rial.
- Return intervals use observed trading sessions, not calendar days. Zero-volume sessions are excluded by the historical research engine; chart data and research statistics may use different eligibility filters.
- Positive-day percentage is not probability of future profit. Historical drawdown and daily profit factor are descriptive.
- Heatmap tiles are equal-sized, not weighted by market capitalization. Classification is inferred where the data source does not establish official identity.
- Missing or stale information must remain visible as such. A newly installed system can legitimately show no history.

## Decision support

The MCP/CLI can report portfolio concentration, hypothetical position sizing, strategy readiness and conditional action plans. Cash input is supplied by the user unless independently verified. An action plan can reject every candidate; this is a valid result. No automatic order placement, execution monitoring or stop-loss execution is supplied. Backtest and model validation remain exploratory, including survivorship and independent holdout limitations.

## Screenshots and evidence

[Gallery](../screenshots/README.md) contains captures of the actual released UI using isolated synthetic demonstration data, not account records. The Agent upgrade on 2026-12-10 passed the HTTPS/RBAC, 1,612-symbol snapshot, 1,282-symbol return-map and 90-candle query tests. These are deployment observations, not promises of current market coverage. See [release notes](../RELEASE_3.0.0-rc.1.md).
