# Install and deploy ATLAS

[فارسی](INSTALL.fa.md) · [Product](PRODUCT.en.md) · [Operations](OPERATIONS.en.md)

## 1. Prepare a dedicated server

Use a dedicated Ubuntu host with systemd as PID 1, an interactive terminal and sudo/root privileges. Ubuntu 26.04 was the operational upgrade host; a complete clean-VM installation has not yet been accepted. An existing complete Control Center can be upgraded. A partial installation or unrelated service on 443 must be investigated, not overwritten.

A suggested starting VM (planning guidance, not a measured minimum) is 4–8 vCPU, 8–16 GiB RAM and 50+ GiB SSD. Increase CPU, memory and storage for larger historical datasets and concurrent research. Check available disk, system time, DNS and outbound HTTPS. Ubuntu APT, Snap, PyPI and GitHub endpoints must be accessible. Keep SSH available for recovery.

## 2. Install from the verified release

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

The wrapper validates the pinned ATLAS installer. For source review, download the source archive and SHA256SUMS from the [release](https://github.com/Majid-Mahzarnia/mofid-mcp/releases/tag/v3.0.0-rc.1). Check hashes before running code. The release is online-installable, not an offline dependency bundle.

## 3. What the installer does

| Stage | Fresh host |
| --- | --- |
| Host checks | Ubuntu, systemd, root, terminal, existing paths/ports |
| Packages | Python, venv, pip, cryptography, Git, curl, CA roots, OpenSSL, SQLite, iproute2, Snapd, dbus-user-session, logrotate, Nginx |
| Browser | Chromium via Snap, dedicated browser identity/profile |
| Core | Pins the 2.0.0-rc.2 source, installs environments, database schemas and systemd services |
| Data | Creates empty local databases; runs first snapshot publisher; does not fabricate history |
| Control Center | Installs API, UI, restricted broker, OTP bridge and HTTPS gateway |
| TLS | Self-signed certificate with IP/DNS SAN and expiration near year 9999 |
| Users | Prompts for admin username and password (minimum 4; choose a strong unique password) |
| Acceptance | Isolated self-tests, actual IPC, snapshot, HTTPS login and role checks |

Prompts: confirm dedicated host, optionally run initial core broker login (can defer), choose the intended public HTTPS origin when requested, confirm migration and create admin. Enter credentials only in the trusted terminal or panel, never in chat or source code. No unattended provider login or external workspace enrollment is promised.

## 4. Network and TLS

| Endpoint | Binding / purpose |
| --- | --- |
| TCP 443 | Nginx gateway on all IPv4 interfaces; panel HTTPS |
| TCP 8765 | Loopback only; backend |
| TCP 8000 | Loopback only; MCP /mcp |
| TCP 8080 | Expected local tunnel-health endpoint when configured; not a public service |
| Unix sockets | Private browser, OTP and control-broker IPC |

The installer does not configure the upstream firewall, cloud security group, NAT or DNS. Allow TCP 443 only to the desired clients; do not expose 8765/8000/8080. Keep SSH restricted to authorized admins. Configure DNS if using a hostname and open exactly the configured origin; arbitrary alternate Host headers are rejected.

Self-signed TLS is encrypted but not publicly trusted by default. From a trusted SSH session obtain the fingerprint:

```bash
sudo openssl x509 -in /etc/portfolio-control-center/tls/server.crt -noout -subject -issuer -dates -fingerprint -sha256
```

Verify it independently before trusting the public certificate on a client. Never distribute server.key. Extreme certificate lifetime can be rejected by some browsers; replace with a suitable trusted certificate where required. Restrict exposure rather than relying on a weak password.

## 5. First sign-in and Mofid

1. Open the configured HTTPS origin and sign in as the created admin.
2. Under Settings, enter authorized Mofid credentials using the credential rotation form. Existing credentials remain encrypted through systemd. The broker performs supported checks and restarts the required browser service when changing credentials.
3. Open Mofid login, request authentication and check status. If OTP_REQUIRED appears, enter the actual provider code only into the protected UI.
4. When AUTHENTICATED is reached, enable automatic data collection using the provided control. Market and refresh timers are not silently enabled before account authentication.
5. Request a portfolio report refresh and verify status. A clean host may take many collection cycles to accumulate historical coverage. Do not equate empty data with a broken install.

Provider CAPTCHA, authentication changes or rate limits can require manual intervention; do not bypass provider safeguards.

## 6. Optional external MCP tunnel

The UI works without ChatGPT connectivity. Follow [OpenAI's official secure tunnel guide](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) and [repository connection guide](../CHATGPT.en.md). Use a separately authorized tunnel and target the local MCP endpoint. Install the official tunnel runtime according to its provider documentation. Do not copy secrets or reuse an active tunnel identity on two hosts. A configured runtime may be monitored by ATLAS; supported existing secret values can be rotated but new registration is external. Verify local and external MCP separately.

## 7. Upgrade and acceptance

Run the same release installer on a complete working Control Center. It detects the installation and requests consent. It backs up UI code and the user DB, replaces the UI and restricted broker code, restarts those two services and checks the actual HTTPS path, real snapshot, IPC, heatmap and candle query where data exists. The core, market history, TLS, users and tunnel are preserved. Supported failure paths restore previous UI files. Do not run automatic upgrade on a failed or partial deployment.

Expected upgrade marker: CONTROL_CENTER_ATLAS_UPGRADE: PASS. A fresh install has its own CONTROL_CENTER_INSTALL: PASS marker. Then reload the browser and verify actual sign-in, charts, language, mobile layout and authentication. Use [Operations](OPERATIONS.en.md) for errors. Check external reachability from the intended client network; a local HTTPS test alone does not establish this.

## 8. Test or inspect without deployment

Download portfolio-atlas.sh from the release. On a suitable test host with Python cryptography and optionally Node.js:

```bash
bash portfolio-atlas.sh --self-test
bash portfolio-atlas.sh --extract "$PWD/atlas-source"
```

The extraction directory must be a new absolute path. The default tests are isolated; they do not prove a full clean-host install. Actual broker login and new tunnel enrollment require authorized real account interaction.
