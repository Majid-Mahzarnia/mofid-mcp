# ATLAS Capital MCP Extension — 0.1.0

This is an additive extension for an already installed ATLAS Capital Engine 0.3.0-research. It does not change original repository MCP/core/ranking files or the existing 31 tools. The guarded existing-host installer adds a registration block to the actual installed server, preserves the original bytes and backs them up, installs one module, restarts only portfolio-mcp.service, checks all original tool schemas and calls all eleven new tools locally. A failed acceptance restores the previous server source. External connector discovery is separate.

All eleven tools are read-only and use the existing audited registration:

| Tool | Purpose |
| --- | --- |
| get_capital_status | Published coverage, lifecycle, same historical home leaders |
| get_capital_opportunities | Paginated research paths, including emerging and one-bar instruments |
| get_capital_symbol_research | Exact symbol/ISIN public research |
| get_capital_return_statistics | Exported 1/5/20 observed-bar returns and three-month positive-day fraction |
| get_capital_monthly_probability | Unknown calibrated forecast; shared time-block evidence |
| get_capital_risk | Historical drawdown and unknown prospective risk |
| get_capital_entry_exit | Stored liquidity and unknown executable entry/exit |
| get_capital_market_regime | Unknown official regime and observed research paths |
| get_capital_validation | Resolved/unresolved cross-sectional counts and limitations |
| get_capital_portfolio_protection | Existing authorized cached holdings matched to public research, no refresh |
| get_capital_replacement | Descriptive comparison of two exact symbols, no replacement approval |

The sole market source is /var/lib/portfolio-capital-public/latest.json, the existing root-owned allowlisted publication. The module checks file type, ownership, permissions, size, identity and freshness and rejects stale/unavailable data. It grants no permissions to private engine/portfolio paths. The cached portfolio call is the same account access already exposed through get_portfolio. No order, market refresh, authentication action, or database write is added.

This is the first MCP evidence layer, **not** a complete implementation of the future prediction or advanced risk model. Detailed per-symbol historical distributions, future VaR/ES, live progress, independent holdout, fees and executable quotes are not in the existing sanitized summary; the tools report unknown/not exported. Historical sort is not a buy rank. All tools remain NO_TRADE / RESEARCH_ONLY.

## Existing host installation

Use a clean checkout pinned to a tested commit, as root in interactive SSH. Run:

```bash
clear
bash production-src/portfolio-capital/mcp/install-existing.sh
```

The installer verifies the existing 31-tool inventory, reads the current public summary, prints exact file changes and requires YES before restarting the MCP service. Backups and tool inventories are kept under /var/backups/portfolio-capital-mcp/upgrade-XXXXXX (root-only). If it refuses an unexpected service layout or failed preflight, inspect the output instead of bypassing safety checks. CLI discovery success does not imply the external ChatGPT connector has refreshed its tool schema.

Example after verified local installation:

```bash
portfolio call get_capital_status
portfolio call get_capital_opportunities --args '{"path":"EMERGING_RESEARCH","identity":"PRIMARY_EQUITY_CANDIDATE","limit":10}'
portfolio call get_capital_monthly_probability --args '{"symbol":"غانیزان","horizon":22}'
```
