# Security and vulnerability reporting

[فارسی](SECURITY.md) · [ATLAS security reference](docs/atlas/REFERENCE.en.md) · [Troubleshooting](docs/atlas/OPERATIONS.en.md)

This project handles sensitive financial information. ATLAS 3.0.0-rc.1 is a pre-release and has not undergone a comprehensive independent security audit.

## Secure deployment
- Use a dedicated host, a strong unique password and optional MFA where appropriate. Four-character minimum support is not a security recommendation.
- Expose only required HTTPS access to authorized users; never publicly expose MCP, the loopback backend or tunnel health.
- Trust the self-signed certificate only after independently verifying its fingerprint. Do not distribute the private key.
- Preserve role checks, session protections and the restricted broker. Only authorized administrators can access the shared private brokerage report.
- Never commit credentials, OTPs, cookies, MFA seeds, browser profiles, tokens, private keys, live databases, reports or backups.
- Patch dependencies, keep encrypted backups and test recovery. Do not bypass provider authentication or rate safeguards.
- If a secret is exposed, revoke/rotate it with the provider and review sessions and access. Removing it in a later commit is not equivalent to removing it from Git history.

## Reporting vulnerabilities
Use a private authorized maintainer channel, such as GitHub Private Vulnerability Reporting if enabled under Security. Do not post exploit details or account data in a public issue. Provide the affected version, UTC timestamp, impact, a minimal reproduction using synthetic fixtures, and a redacted request ID. Coordinate disclosure responsibly.

No real order submission or automated trading is implemented. No security or profitability guarantee is made.
