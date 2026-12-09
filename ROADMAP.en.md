# Roadmap

[فارسی](ROADMAP.md)

- Alpha: cached Mofid reports, history collection, refresh queue/status, audit logging, experimental standalone market scanning.
- Next: reproducible installation, integration tests, robust schema validation, historical backtesting, improved monitoring.
- Future: AI-assisted asset management, candidate discovery, risk controls, order preview and explicitly authorized order execution. Trading is not implemented in the current MCP server.

## Production priorities (open)

- P0: Auth synchronization, scanner recovery and Auth Web stability; verify session expiry, resume and error diagnostics.
- P1: Integrate V7, separate historical analysis from trading eligibility, and validate MCP coverage instrumentation.
- P2: Validate backtesting, risk models and clean-host deployment with independent tests and CI.
