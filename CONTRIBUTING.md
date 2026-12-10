# Contributing to ATLAS

[فارسی](CONTRIBUTING.fa.md)

The project is MIT-licensed. Contributions should preserve the boundary between read-only financial research and authorized administrative operations.

1. Reproduce the problem with isolated synthetic data, not a production brokerage profile.
2. Review [technical reference](docs/atlas/REFERENCE.en.md) and [security](SECURITY.en.md). Keep changes small, document schemas, permissions and failure modes.
3. Run core tests under tests/ and ATLAS isolated self-tests. For UI changes run the browser capture harness on loopback. A passing fixture is not a real-provider acceptance test.
4. For service/configuration changes, document backup, rollback and health checks. Never weaken provider rate limits or authentication checks to make a test pass.
5. Update the Persian and English documentation together, and distinguish implemented features, tested behavior and limitations.
6. Submit changes through the normal GitHub review workflow. Do not rewrite an existing release tag.

Never commit private database content, cookies, OTP, passwords, account screenshots, keys or tokens. Public issue reports must use redacted diagnostics and request IDs. See [operations](docs/atlas/OPERATIONS.en.md).
