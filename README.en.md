# Portfolio Monitor ATLAS

> [!WARNING]
> **This project is undergoing a major overhaul.** Its structure, installer and features are under review and may change without backward compatibility. Some parts are incomplete or untested. The `main` branch is not currently recommended for operational use. [Latest sync details](docs/STAGING_SYNC_2026-12-24.md)

**Self-hosted Iranian market research, Mofid portfolio monitoring and operational control.**

[فارسی](README.md) · [Release v3.0.0-rc.1](https://github.com/Majid-Mahzarnia/mofid-mcp/releases/tag/v3.0.0-rc.1) · [Screenshots](docs/screenshots/README.md) · [Documentation](docs/atlas/PRODUCT.en.md)

![Release](https://img.shields.io/badge/ATLAS-v3.0.0--rc.1-6366f1) ![Core](https://img.shields.io/badge/core-v2.0.0--rc.2-64748b) ![Deployment](https://img.shields.io/badge/deployment-Ubuntu%20%2F%20systemd-0f766e) ![Order execution](https://img.shields.io/badge/order%20execution-not%20supported-64748b)

[![ATLAS dashboard, actual demo UI](docs/screenshots/overview-en.png)](docs/screenshots/README.md)

Actual browser capture with synthetic demonstration data, not a real account or market report.

## Product at a glance

ATLAS combines a bilingual web workspace, a local MCP server with 31 registered tools, an independent CLI, scheduled market collection, historical and financial research, exploratory backtests, and a restricted operations center. The UI remains useful if the external MCP tunnel is unavailable. It is an independent project, not an official product of Mofid Securities.

| Area | Features |
| --- | --- |
| Market intelligence | Adjusted daily OHLC/volume, line and candlestick modes, MA20, interactive symbol drill-down, historical heatmap |
| Search | Symbol/ISIN search, Persian/Arabic normalization, result pagination, module search |
| Portfolio | Authorized cached account report, holdings, allocation and summary |
| Research | Historical returns, technical indicators, financial ratios, statistical ranking, coverage, NAV and data quality |
| Model evidence | Backtests, temporal validation and conditional decision support via MCP/CLI |
| Live operations | Actual scanner counters, animated activity, infrastructure topology, service/timer states, RAM/disk/load |
| Access | Four roles, optional MFA, integrated Mofid authentication/OTP, encrypted credentials, audit and request IDs |
| Deployment | One installer for a fresh dedicated Ubuntu host or a supported existing-panel upgrade; HTTPS gateway, backups and acceptance checks |

No automatic order placement. Historical results and cached quotes are not guaranteed live prices or future profit.

## One-click installation

```bash
clear
(
set -Eeuo pipefail
sudo apt-get update
sudo apt-get install -y curl ca-certificates
BASE=https://github.com/Majid-Mahzarnia/mofid-mcp/releases/download/v3.0.0-rc.1
curl -fL --retry 3 "$BASE/one-click-install.sh" -o one-click-install.sh
echo "21222d88c36a51666cc897aa79535991d233bdd2716fa928ab3cbbff1921db92  one-click-install.sh" | sha256sum -c -
bash -n one-click-install.sh
sudo bash one-click-install.sh
)
```

The installer downloads pinned core and UI sources, installs required host packages and Python environments, Chromium/Snap, SQLite schemas, systemd services/timers, Nginx, TLS and the control panel. It prompts for the public origin, administrator and required consents. On an existing complete Control Center it preserves market data, users, TLS and core services and upgrades the UI/broker. Provider login and new authorized external tunnel registration remain interactive. See the [complete installation guide](docs/atlas/INSTALL.en.md).

The release is online-installable, not an offline dependency bundle. A dedicated clean Ubuntu VM end-to-end installation is still unverified. Do not expose local MCP or backend ports publicly.

## Screenshots

| Symbol research | Portfolio |
| --- | --- |
| [![Symbol](docs/screenshots/symbol-en.png)](docs/screenshots/symbol-en.png) | [![Portfolio](docs/screenshots/portfolio-en.png)](docs/screenshots/portfolio-en.png) |
| **Live scanner** | **Infrastructure** |
| [![Scanner](docs/screenshots/scanner-en.png)](docs/screenshots/scanner-en.png) | [![Infrastructure](docs/screenshots/infrastructure-en.png)](docs/screenshots/infrastructure-en.png) |

[All eight captures, including Persian, light theme and sign-in](docs/screenshots/README.md).

## Documentation

| Guide | English | فارسی |
| --- | --- | --- |
| Product catalog and user tutorial | [Read](docs/atlas/PRODUCT.en.md) | [مطالعه](docs/atlas/PRODUCT.fa.md) |
| Installation, prerequisites and first login | [Read](docs/atlas/INSTALL.en.md) | [مطالعه](docs/atlas/INSTALL.fa.md) |
| Operations, troubleshooting, backups and recovery | [Read](docs/atlas/OPERATIONS.en.md) | [مطالعه](docs/atlas/OPERATIONS.fa.md) |
| Architecture, service inventory, 31 MCP tools, API and security | [Read](docs/atlas/REFERENCE.en.md) | [مطالعه](docs/atlas/REFERENCE.fa.md) |
| Screenshot gallery | [View](docs/screenshots/README.md) | [مشاهده](docs/screenshots/README.fa.md) |

[Release notes](docs/RELEASE_3.0.0-rc.1.md) · [Core source](production-src/) · [Database schemas](database/) · [Systemd templates](config/systemd/) · [Core tests](tests/).

## CLI and verification

```bash
portfolio verify
portfolio health
portfolio dashboard --once
portfolio report
portfolio call get_symbol_research --args '{"symbol":"وبملت"}'
portfolio schema get_action_plan
portfolio-control-admin status
```

Local CLI and web access do not require a working external tunnel. A working local MCP endpoint does not itself establish remote connector readiness.

## Tested evidence and limitations

- Actual Agent ATLAS upgrade: PASS (1,612-symbol snapshot, 1,282-symbol return map, 90 stored candles, HTTPS/RBAC, browser/auth IPC).
- [Release workflow](https://github.com/Majid-Mahzarnia/mofid-mcp/actions/runs/48596572754): self-tests, source packaging, SHA256 checks and five uploaded assets passed.
- [Browser capture workflow](https://github.com/Majid-Mahzarnia/mofid-mcp/actions/runs/48597619717): actual Chromium desktop rendering and navigation against isolated synthetic data passed; eight captures committed.
- Full clean-host installation, mobile QA, real new broker login/OTP, external tunnel enrollment and comprehensive security audit remain open. No independently approved trading model is claimed.

Use a strong unique administrator password, independently verify the self-signed TLS fingerprint, restrict network access, and never publish real credentials, API tokens, private keys, account reports or databases. See the security and troubleshooting guides above.

The stable source version of the core remains 2.0.0-rc.2 for compatibility. Older core-only installation documents and the v2 release are legacy references; the v3 release installer is the recommended integrated entry point. Documentation on main includes improvements made after the immutable release tag.

## Contributing and license

[Contribution guide](CONTRIBUTING.md) · [Security policy](SECURITY.en.md) · [MIT license](LICENSE) · [ChatGPT connection guide](docs/CHATGPT.en.md)
