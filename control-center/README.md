# Portfolio Monitor Control Center 3.0 RC1

This is an independently installable **release candidate**, not a fully audited production release. The v2.0.0-rc.2 tag and release are unchanged. The installer retains existing core data and supports a dedicated Ubuntu/systemd host with the current Portfolio Monitor core. A fresh-host core installation is supported as a path but has not been end-to-end tested.

## Install on the existing Agent

Run in an interactive root terminal. Review the installer before execution.

```bash
clear
(
set -Eeuo pipefail
cd /root
curl -fL --retry 3 "https://raw.githubusercontent.com/Majid-Mahzarnia/mofid-mcp/864ac7cdd014a3c79c03b65b18c8901a1b611a5b/control-center/one-click-install.sh" -o portfolio-control-center-install.sh
echo "db2b8f2cf5bdd6f93705364e74aeba4034dbedba33d0580b9e7c126e74dfc644  portfolio-control-center-install.sh" | sha256sum -c -
chmod 700 portfolio-control-center-install.sh
bash -n portfolio-control-center-install.sh
bash portfolio-control-center-install.sh
)
```

The installer creates a separate app, database, restricted privileged broker, private OTP bridge and Nginx HTTPS gateway. The existing Auth Web is stopped only after private acceptance. The old Auth Web unit and its configuration are retained for rollback. The original MCP auth origin is preserved when valid. An unexpected 443 listener causes an abort. The gateway listens on all IPv4 interfaces; firewall rules and external NAT are not changed. The certificate is self-signed: verify its fingerprint over a trusted channel and establish certificate trust before entering credentials. Panel MFA is optional. The minimum panel password length is four characters by request; this is insecure for publicly reachable administrator accounts, so choose a longer unique password in practice. Rate limiting, RBAC, secure cookies and CSRF remain enabled. The self-signed certificate expires near the end of calendar year 9999; OpenSSL and a local HTTPS integration test accept it, but browser compatibility is not guaranteed. Never send passwords or authenticator seeds in chat.

## Operations

```bash
portfolio-control-admin status
portfolio-control-admin inventory
portfolio-control-admin rotate-tls
portfolio-control-admin change-origin
portfolio-control-admin rollback
```

The inventory prints supported configuration names, not values. Supported existing tunnel secret variables can be replaced via the UI with health checking and rollback. This does not enroll or authorize a new provider tunnel. Mofid credentials are stored through systemd encrypted credentials. The app uses the existing broker account; it does not provision independent Mofid accounts for multiple users. Private broker account data is admin-only. Admin and operator logins use password authentication; TOTP remains optional for newly created users. Public market data is available to other authorized roles.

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

## Recover an interrupted initial administrator enrollment

Only if the old Auth Web is still active, no new Control Center units exist, the core auth origin is unchanged, and the UI has no users, rerun the updated installer as `CC_RECOVER_PRE_ENROLL=1 bash portfolio-control-center-install.sh`. The installer checks these conditions and moves the partial UI files, configuration, state, logs and backups to a new root-only recovery directory. Do not use this mode to upgrade a working Control Center. This recovery path must be verified on the real host.

## Agent deployment acceptance — 2026-12-10

The Nginx gateway required explicit FastCGI, uWSGI and SCGI temporary paths inside its writable runtime directory under `ProtectSystem=strict`. The fix passed the real systemd sandbox test, local HTTPS certificate verification, login/RBAC and IPC acceptance on Agent. All four Control Center units were enabled and active, and the original Auth Web was disabled after migration. The same fix is incorporated in the installer linked above. This does not establish external reachability or real Mofid login/OTP acceptance. A clean-host full installation of this corrected installer remains unverified.
