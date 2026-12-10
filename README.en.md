# Mofid MCP — Portfolio Monitor

## Automated installation

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/Majid-Mahzarnia/mofid-mcp.git
cd mofid-mcp
sudo bash install.sh
```

[Fresh-host installer guide](docs/AUTO_INSTALL.md). Dedicated fresh Ubuntu only; end-to-end installation has not yet been verified.

[فارسی](README.md) | [Release notes and deployment limits](docs/RELEASE_2.0.0-rc.2.md)

**Release:** `2.0.0-rc.2`, operational decision support release candidate. No order placement.

Independent Mofid brokerage portfolio monitoring and Iranian market analytics. The deployed release has 31 MCP tools, a standalone local CLI, cached real portfolio reporting, market history and ranking, an exploratory strategy gate, conditional action plans, position sizing, risk concentration checks, a SQLite WAL keeper and scheduled backup support.

```sh
portfolio verify
portfolio report
portfolio analysis
portfolio risk
portfolio operational
portfolio strategies
portfolio plan
portfolio call get_release_status
```

`portfolio dashboard` refreshes continuously; use Ctrl+C to exit. Amounts are IRR. Cash is user supplied unless independently verified; no orders are submitted.

Canonical code is in `production-src/`. Legacy `src/` mirrors and older installation documentation remain for compatibility/reference; a fresh installation is not verified. Review the systemd examples and restore private deployment configuration separately. Do not commit credentials, account reports, databases, browser profiles, keys or host-specific settings.

Historical validation is exploratory; profitability, executable prices, stop execution and independent strategy validation are not established. The observed real-market action-plan acceptance returned zero eligible candidates out of ten. Full security audit and clean-install acceptance remain open. See the release notes before use. This is not an official Mofid product.


## One-Click Installation

```bash
curl -fsSLo one-click-install.sh https://github.com/Majid-Mahzarnia/mofid-mcp/releases/download/v2.0.0-rc.2/one-click-install.sh && sudo bash one-click-install.sh
```

Dedicated fresh Ubuntu host only. Interactive authentication is required. No automatic trading or public MCP exposure.
