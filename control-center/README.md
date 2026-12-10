# Portfolio Monitor Control Center — Atlas (3.0 RC)

Atlas is a visual and operational redesign of Control Center on `main`. The core v2.0.0-rc.2 release and its tag remain unchanged. The public installer automatically selects fresh installation or an upgrade of a complete existing Control Center. This is a release candidate, not an independently audited financial platform.

## One-click installation / upgrade

Run in an interactive terminal on a dedicated Ubuntu systemd host. Review the downloaded script before execution.

```bash
sudo apt-get update && sudo apt-get install -y curl ca-certificates
curl -fL --retry 3 https://raw.githubusercontent.com/Majid-Mahzarnia/mofid-mcp/384b12d2e160d27d13bae83f22a5ca0df8d55d79/control-center/one-click-install.sh -o portfolio-atlas.sh
echo "501e70f1a7a33bd7187b2049369345bc91d7bdbad705609e221287296ac2b667  portfolio-atlas.sh" | sha256sum -c - && sudo bash portfolio-atlas.sh
```

On an installed Agent, the installer backs up the app and UI user database, replaces the UI and restricted broker code, restarts only these two services, validates actual HTTPS, login/RBAC, snapshots, heatmap and candle data, and rolls back UI files if acceptance fails. It preserves the gateway, existing TLS, origin, users, settings, market database, MCP and tunnel services. Use `--upgrade` to explicitly request upgrade. Do not run this as a recovery tool for a partially installed gateway.

On a dedicated fresh host, the installer installs prerequisite packages, clones the pinned v2.0.0-rc.2 core, calls its installer (Python environments, Chromium, schemas, identities, systemd services, scheduled jobs and tests), waits for a real first status snapshot, installs the Atlas UI and gateway, generates self-signed TLS and creates a panel administrator. A new host starts with empty market and account databases; no historical data is invented. Credentials, consent, public origin and broker authentication are interactive. In Atlas, configure broker credentials under Settings, start authentication under Mofid login, complete any real OTP, then select Enable automatic data collection. The two collection timers are not silently enabled before broker authentication.

OpenAI tunnel provisioning is separate: obtain an authorized tunnel ID and runtime key and install/configure the official tunnel-client using [the OpenAI guide](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels). The panel works without this external connection. Do not start two runtimes with the same tunnel ID. This installer does not copy an old host's secrets or enroll an external workspace.

## Visual features

- Responsive bilingual RTL/LTR shell, dark/light themes, grouped navigation, command search and a redesigned sign-in page.
- Actual adjusted daily OHLC/volume chart, line mode, MA20, range selection (30–500 stored observations), pointer and keyboard inspection. Read-only bounded SQL in the fixed-action broker, never arbitrary SQL.
- Historical adjusted return heatmap with interval and asset type filters, pagination, click-through and freshness labels. Equal-size tiles are not market capitalization. Returns are historical, not live quotes.
- Real portfolio allocation and holdings table, statistical ranking, coverage bars, and per-symbol return statistics.
- Live scanner and actual Systemd job states. Running jobs without a measured completion percentage use indeterminate animations. Local service topology and sampled load-average chart (browser-session samples only). No invented progress or prices.
- Existing login, OTP bridge, user roles, optional MFA, encrypted broker credentials, supported tunnel secret rotation, audit, diagnostic summaries and service controls retained.

## Operations

```bash
portfolio-control-admin status
portfolio-control-admin inventory
portfolio-control-admin rotate-tls
portfolio-control-admin change-origin
portfolio-control-admin rollback
```

Application: /opt/portfolio-control-center/
Configuration: /etc/portfolio-control-center/
State: /var/lib/portfolio-control-center/
Logs: /var/log/portfolio-control-center/
Backups: /var/backups/portfolio-control-center/

Only authorized admins see the shared broker account. The application does not create separate Mofid accounts for every panel user. Minimum panel password length is four characters by request; use a strong unique password for an internet-facing administrator. TLS is self-signed (near year 9999 expiry); verify the certificate fingerprint and trust it securely before sending credentials. External firewall/NAT is not changed. Broker authentication and tunnel enrollment still require provider authorization. No automatic order submission.

## Acceptance and remaining limits

Bash/Python/JavaScript syntax, synthetic HTTP/RBAC/CSRF, password rotation, optional MFA, OTP, real SQLite fixture queries, malformed candle rejection, heatmap, local Nginx HTTPS and secure cookies passed in the test environment. Node logic tests passed for candle/line drawing, tooltip interaction, running scanner, active jobs and allocation donut. Chromium navigation was explicitly blocked by the test environment, so visual browser and mobile QA are not claimed. A full install on a dedicated fresh Ubuntu VM, real provider login and OTP, live database permission checks, upgrade rollback and external tunnel registration still require host acceptance. The installer performs host-side checks and prints the stage and diagnostic log on failure. A successful synthetic test does not establish trading strategy profitability or production security approval.

Existing v3 RC1 deployment on Agent passed the previous real HTTPS/RBAC, 1612-symbol snapshot, IPC and systemd gateway checks. Atlas requires its own live acceptance.

## Source and test options

```bash
bash portfolio-atlas.sh --self-test
bash portfolio-atlas.sh --extract /root/atlas-source
```
For an interrupted initial administrator enrollment (not a working deployment), use `CC_RECOVER_PRE_ENROLL=1` only if the previous Auth Web is active, no new units exist, the core origin is unchanged and the user DB is empty. The installer checks those conditions before preserving partial files in a root-only recovery directory.
