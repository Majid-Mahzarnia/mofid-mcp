# ATLAS technical reference

[فارسی](REFERENCE.fa.md) · [Product](PRODUCT.en.md) · [Install](INSTALL.en.md) · [Operations](OPERATIONS.en.md)

## Architecture

```mermaid
flowchart TD
    U[Authorized web users] -->|HTTPS 443| G[Nginx gateway]
    G -->|Loopback 8765| A[ATLAS API and static UI]
    A --> S[Read-only status snapshot]
    A --> D[Separate UI SQLite state]
    A --> B[Restricted service broker]
    A --> H[Private OTP bridge]
    A --> W[Browser agent IPC]
    B --> M[Bounded read-only candle SQL]
    B --> Y[Allowlisted systemd and credential operations]
    H --> W
    W --> X[Authorized Mofid session]
    C[CLI] --> L[Local MCP 8000]
    T[Authorized external tunnel] --> L
    L --> S
    L --> W
    R[Scheduled research, scanner and validation] --> M
    R --> S
```

The diagram is a logical architecture, not a network route or live topology. The web API does not depend on external MCP connectivity. Market candles are read by a fixed broker operation from SQLite with query-only mode, validated ISIN/limit and bounded response. Broker and OTP bridge use private Unix sockets and identities. Snapshot publisher exports a restricted document; the web UI is not a generic SQL or shell console.

## Components and processes

| Component | Responsibility |
| --- | --- |
| mofid-browser | Isolated browser/session and account IPC |
| mofid-market / timer | Market history and incremental scanning |
| mofid-refresh / timer | Authorized report refresh |
| portfolio-mcp | Local MCP tool service |
| portfolio-tunnel | Optional authorized external runtime |
| portfolio-status / timer | Restricted snapshot publication |
| portfolio-research / timer | Historical indicators and returns |
| portfolio-fundamental / timer | Preliminary financial ratio research |
| portfolio-universe / timer | Coverage and inferred classifications |
| portfolio-quality / timer | Research quality and risk summaries |
| portfolio-validation / timer | Exploratory temporal validation |
| portfolio-backtest / timer | Historical model evaluation |
| portfolio-backup / timer | Core backup |
| portfolio-wal-keeper | SQLite WAL continuity |
| portfolio-control-center | UI and HTTP API |
| portfolio-control-broker | Privileged, fixed-action control and candle broker |
| portfolio-auth-bridge | OTP IPC under the existing auth identity |
| portfolio-control-gateway | Nginx HTTPS front door |

Timers invoke scheduled work; inactive oneshots between executions are normal. The old mofid-auth-web service is retained for migration rollback, not exposed simultaneously on 443.

## Data provenance

- Market source: /home/mofid-agent/database/market.db; schemas in database/market-schema.sql.
- Research source: /var/lib/portfolio-research/research.db; schema in database/research-schema.sql.
- Status snapshot: /var/lib/portfolio-status/latest.json, schema version 1.31.0, publisher limit 12,000,000 bytes. Snapshot is not an immutable live quote stream.
- Independent UI state: /var/lib/portfolio-control-center/users.db; users, sessions, settings, MFA, audit and error records.
- Historical research uses observed adjusted closes; window statistics include positive/negative/flat observations, return, drawdown and daily profit factor where valid.
- Ranking uses inferred primary equity candidates, data freshness, historical return/positive-day filters, volume, EPS and liquidity. Ranking weights and model evidence are not independently validated.
- NAV and money-flow quality must be interpreted using source timestamps and verification flags; historical or provisional values are not current verified NAV/flow.
- Backtest/validation evidence is exploratory. Do not represent an unverified holdout, survivorship treatment or portfolio simulation as completed.

## MCP catalog (31 registered tools in the deployed core)

The CLI reads the local MCP. Inspect runtime schema rather than guessing parameters: `portfolio tools`, `portfolio schema TOOL`, `portfolio call TOOL --args '{"key":"value"}'`.

| Group | Tool names |
| --- | --- |
| Connection / browser | test_connection, browser_status, browser_open, get_login_status, browser_inspect, browser_screenshot, browser_session_status |
| Account | get_portfolio, get_mofid_report, refresh_mofid_report, get_mofid_refresh_status, request_mofid_login, get_mofid_auth_status |
| Scanner / opportunities | get_market_opportunities, refresh_market_scan, get_market_scan_status |
| Snapshot / research | get_system_health, get_research_status, get_financial_coverage, get_universe_coverage, get_scan_diagnostics, get_market_dashboard, get_symbol_research, get_quality_status, get_release_status |
| Decision support | get_portfolio_analysis, get_portfolio_risk, get_position_size, get_strategy_status, get_operational_status, get_action_plan |

Browser inspection/screenshot refers to a public test browser profile, not a way to export private account screenshots. Refresh/login tools initiate authorized work, not trades. All 31 tools remain in the core; the web UI is not a generic callable interface to each tool.

```bash
portfolio verify
portfolio health
portfolio dashboard --once
portfolio report
portfolio call get_symbol_research --args '{"symbol":"وبملت"}'
portfolio schema get_position_size
portfolio schema get_action_plan
portfolio call get_quality_status
```

For hypothetical sizing, use IRR inputs and verified available cash; get_position_size also accepts entry, stop, target, risk and concentration limits. Do not use fabricated cash or stale price as an executable order. Use schema discovery for version-specific fields.

## HTTP API map

Browser session is required for private API calls. Requests that change state require exact Origin and CSRF header; sensitive operations additionally require admin permission and password reauthentication. Do not directly expose port 8765.

| Method / endpoint | Access / purpose |
| --- | --- |
| GET /healthz | Service liveness, not account or provider verification |
| POST /api/login | Panel username/password, optional configured TOTP |
| GET /api/me | Current user and CSRF |
| POST /api/logout, /api/password | Session termination and own password rotation |
| GET /api/overview, /api/search, /api/symbol | Authorized public market snapshot and search |
| GET /api/market-map?window=30 | Historical map; 1,3,5,10,30,90,240,all |
| GET /api/candles?key=ISIN&limit=120 | Adjusted daily history; 1–500 |
| GET /api/live-scanner | Local scanner status |
| GET /api/services | Admin/operator local infrastructure |
| GET /api/portfolio, /api/auth-status | Admin-only private account/OTP state |
| GET /api/mcp-tools | Admin-only tool inventory |
| GET /api/settings, /api/users, /api/audit, /api/errors, /api/journal-summary | Admin-only configuration and diagnostics |
| POST /api/settings, /api/rotate-user, /api/users | Admin management |
| POST /api/credentials, /api/tunnel-secret | Admin credential rotation |
| POST /api/browser, /api/otp, /api/collection | Admin authentication and collection |
| POST /api/service | Admin allowlisted service request |

See embedded server.py for exact validation and request shapes. No arbitrary shell execution, SQL, trade or order endpoint.

## Security model and limitations

PBKDF2-HMAC-SHA256 password hashing, 600,000 iterations, random salts; hashed session tokens, eight-hour expiry, HttpOnly/SameSite cookies and Secure on real HTTPS; role checks; login/reauth rate limits; CSRF; optional TOTP with encrypted seeds and replay protection. Systemd credentials protect broker credentials at rest. Nginx binds public HTTPS; backend and MCP remain loopback. Privileged broker accepts allowlisted operations rather than shell input; web user is not root. These controls are not a comprehensive security audit. Restrict access, choose strong credentials, keep dependencies patched, verify TLS and backups. Supported secret rotation is not unrestricted editing of all environment variables. New provider enrollment and unsupported host configuration remain administrator workflows.

## Source layout and development

| Path | Content |
| --- | --- |
| production-src/ | Canonical core source |
| database/ | Empty database schemas |
| config/systemd/ | Reviewable service/timer templates |
| install.sh | Core installer and maintenance entry points |
| control-center/one-click-install.sh | Self-contained ATLAS app, tests and installer |
| one-click-install.sh | Pinned release bootstrap |
| tests/ | Core tests |
| docs/atlas/ | Bilingual product, installation and operations guides |
| docs/screenshots/ | Actual demo browser captures and reproducible fixture |
| .github/workflows/ | Release and screenshot automation |

Extract UI source without installation: `bash portfolio-atlas.sh --extract "$PWD/atlas-source"`. Use an isolated environment, synthetic datasets and loopback. Never copy production secrets into a fixture. The screenshot generator uses the actual released static assets/API with synthetic market/account/system data and no live IPC. CI source and artifact hashes are recorded in the release. Preserve immutable release tags; publish new releases for code changes. Documentation on main can be newer than a release archive.

## Acceptance matrix

| Evidence | Status |
| --- | --- |
| Core/ATLAS synthetic tests and artifact checks | Passed |
| Agent HTTPS, RBAC, IPC and actual market queries | Passed 2026-12-10 |
| Actual browser demo captures, RTL/LTR, theme, chart, map, portfolio and scanner navigation | Passed in isolated GitHub Actions |
| Fresh Ubuntu VM end-to-end install | Not yet verified |
| Actual new provider login/OTP and external tunnel registration | Not yet verified end-to-end |
| Comprehensive security audit / production trading approval | Not completed |
