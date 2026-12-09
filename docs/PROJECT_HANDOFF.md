# Project Handoff

Repository: Majid-Mahzarnia/mofid-mcp
Default development branch: main

## Production architecture

Agent host components:
- /opt/mofid-agent
- /opt/portfolio-mcp
- /opt/mofid-auth-web

Database:
- /home/mofid-agent/database/market.db

Production data is excluded from publication.

## Source layout

The production-src directory contains the sanitized
production snapshot. The src directories mirror the sanitized snapshot; src/market is a compatibility subset.

## Services

- mofid-auth-web.service
- mofid-browser.service
- mofid-market.service
- mofid-market.timer
- mofid-refresh.service
- mofid-refresh.timer
- portfolio-mcp.service
- portfolio-tunnel.service

Systemd examples are not deployment-ready configurations.

## Patch history

- V1: Shared browser lock waiting.
- V3: Market coverage optimization.
- V4: Standard analysis priority.
- V5: Market validation diagnostics.
- V6: Transient API retry.
- V7: Independent historical research.
  V7 integration and executable source remain pending.

Marker presence does not establish operational correctness.

## Development priorities

P0:
- Synchronize authentication state.
- Avoid scanner retry loops during expired sessions.
- Investigate Auth Web hangs.
- Improve scanner error reporting.

P1:
- Separate historical analysis and trading eligibility.
- Integrate and test V7.
- Improve MCP diagnostics and coverage reporting.
- Optimize incremental processing.

P2:
- Backtesting and walk-forward validation.
- Portfolio risk and correlation analysis.
- Validate money flow and ranking models.
- Complete CI and deployment validation.

## Starting a new development session

Read AGENTS.md, PROJECT_STATE.md, this document,
the source manifests and actual application source.

Check live authentication, financial refresh and
scanner status through Portfolio Monitor MCP.

Do not infer production health from cached reports.
Do not deploy the sanitized snapshot without restoring
required deployment-specific configuration and testing.

## Current operator decision (2026-12-09)

Only document and synchronize the existing system directly on main. Do not implement upgrades, create a new development environment, install dependencies, restart services, or change live databases without explicit authorization. Future priorities above are deferred, not approved work. Read [live inventory](LIVE_SNAPSHOT_2026-12-09.md) and [tool contract](TOOL_CONTRACT.md). The latest scanner failure remains undiagnosed. Do not expose private runtime configuration.
