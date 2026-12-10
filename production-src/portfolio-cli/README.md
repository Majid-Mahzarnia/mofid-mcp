# Portfolio standalone CLI

Current CLI release: `2.0.0-rc.1`. Run on a configured Portfolio Monitor host.

The command wrapper dispatches research commands to the independent research CLI.
The other commands use the local MCP endpoint at `127.0.0.1:8000/mcp`.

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

`portfolio dashboard` is an interactive refreshing display; press Ctrl+C to exit.
Prices are in IRR; supplied cash must be in IRR. No orders are submitted.
See the repository release notes for evidence limits and setup requirements.
