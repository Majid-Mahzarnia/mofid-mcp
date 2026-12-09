# Production inventory / وضعیت عملیاتی ۹ دسامبر ۲۰۲۶

Operator-provided inventory and comparison, approximately 15:15 UTC. This is a point-in-time record, not a health guarantee. Baseline GitHub commit: `c4765c6fe03f380ef794559d256c6c8a14556e2f`.

- Ubuntu 26.04.1 LTS; Python 3.14.4; MCP 1.30.0; Playwright 1.65.3. See dependency manifests for installed package lists.
- 53 top-level source files (50 agent, 2 MCP, 1 Auth Web), 16 tools, 8 service/timer units. SQLite market.db observed 263299072 bytes; database contents excluded.
- 34 exact source matches; 17 equal after whitespace normalization (16 Python AST matches confirmed; one shell file whitespace-only, semantics not independently tested); two Python files have only string-value AST differences (2 MCP authentication URL literals, 4 Auth Web host/origin literals). Public source uses 192.0.2.1 placeholders; live values intentionally not collected. Exact equivalence after local placeholder restoration remains to be verified.
- No missing source files or parse errors in operator checks. Unit/integration tests and clean-host deployment not verified in this sync.
- `mofid-auth-web.service`, `mofid-browser.service`, `portfolio-mcp.service`, `portfolio-tunnel.service` active/running. Market scanner observed activating then failed; timer active/waiting. Refresh service inactive/dead between runs; timer active/waiting. Cause not diagnosed. No runtime change or restart requested.

## Source and deployment

`production-src/` is the canonical sanitized production snapshot. `src/mofid/`, `src/mcp/`, `src/mofid-auth-web/` mirror that snapshot (with existing dependency files retained); `src/market/` mirrors its existing market file subset for compatibility. Do not edit the mirrors independently. `config/systemd/` contains all eight sanitized examples; `deployment/systemd/` is an earlier partial export. Neither is an approved automated installer. Preserve actual users/groups, private credentials, socket permissions, TLS and tunnel configuration locally. Database schema and deployment manifests are earlier snapshot records; not newly extracted or verified on this date.

## Architecture

ChatGPT → authenticated private tunnel → loopback MCP (FastMCP) → Unix browser socket → Mofid agent. Auth Web handles protected authentication through separate IPC. Refresh timer/worker generates financial reports; market timer/worker runs scanner, optional money-flow enrichment, SQLite import, universe sync and global ranking. `market_manager.py` exposes queued requests, latest report and live progress; `market_global_runtime.py` filters fresh global analysis and falls back to latest batch when necessary. Backtest evidence and portfolio context are handled by market intelligence modules. No automatic order placement.

## Scope

Documentation and repository synchronization only. No competing MCP integration, new ranking strategy, V2, deployment, package installation, database change or production restart. Future upgrades require explicit operator request.
