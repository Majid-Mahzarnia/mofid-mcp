# Portfolio Monitor Control Center 3.0 RC1

This is an independently installable **release candidate**, not a fully audited production release. The v2.0.0-rc.2 tag and release are unchanged. The installer retains existing core data and supports a dedicated Ubuntu/systemd host with the current Portfolio Monitor core. A fresh-host core installation is supported as a path but has not been end-to-end tested.

## Install on the existing Agent

Run in an interactive root terminal. Review the installer before execution.

```bash
clear
(
set -Eeuo pipefail
cd /root
curl -fL --retry 3 "https://raw.githubusercontent.com/Majid-Mahzarnia/mofid-mcp/c1bb5e0515c14536b8119902696d30ed6e7f9ef5/control-center/one-click-install.sh" -o portfolio-control-center-install.sh
echo "fb2e71f4bb2b9709392c030c1edc88ddb8fb7bf48d92f61b92e4968cdf1d5a3f  portfolio-control-center-install.sh" | sha256sum -c -
chmod 700 portfolio-control-center-install.sh
bash -n portfolio-control-center-install.sh
bash portfolio-control-center-install.sh
)
```

The installer creates a separate app, database, restricted privileged broker, private OTP bridge and Nginx HTTPS gateway. The existing Auth Web is stopped only after private acceptance. The old Auth Web unit and its configuration are retained for rollback. The original MCP auth origin is preserved when valid. An unexpected 443 listener causes an abort. The gateway listens on all IPv4 interfaces; firewall rules and external NAT are not changed. The certificate is self-signed: verify its fingerprint over a trusted channel and establish certificate trust before entering credentials. An authenticator app is required for the initial administrator; never send passwords or authenticator seeds in chat.

## Operations

```bash
portfolio-control-admin status
portfolio-control-admin inventory
portfolio-control-admin rotate-tls
portfolio-control-admin change-origin
portfolio-control-admin rollback
```

The inventory prints supported configuration names, not values. Supported existing tunnel secret variables can be replaced via the UI with health checking and rollback. This does not enroll or authorize a new provider tunnel. Mofid credentials are stored through systemd encrypted credentials. The app uses the existing broker account; it does not provision independent Mofid accounts for multiple users. Private broker account data is admin-only. Admin and operator logins require TOTP. Public market data is available to other authorized roles.

Installation logs: /var/log/portfolio-control-center/
Backup directory: /var/backups/portfolio-control-center/
Application: /opt/portfolio-control-center/
Configuration: /etc/portfolio-control-center/
State: /var/lib/portfolio-control-center/

## Testing

The exact installer passed Bash syntax, Python compilation, JavaScript syntax, synthetic HTTP integration, MFA encryption/replay, RBAC, CSRF, symbol search, settings, mock OTP, fault reporting, broker allowlist, origin validation and a local Nginx self-signed TLS test. Chromium navigation was blocked by the test environment. The installer performs additional read-only real-host checks and HTTPS login/RBAC acceptance. Actual Mofid login, actual credential/token rotation, external reachability, full systemd deployment and rollback on a real host, advanced charting, complete parity with all MCP calls, and a comprehensive security review remain to be verified. No automatic order submission is provided.

To extract the readable component sources without installing:

```bash
bash portfolio-control-center-install.sh --extract /root/control-center-source
```
