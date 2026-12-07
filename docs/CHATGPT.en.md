# Connect to ChatGPT

[فارسی](CHATGPT.md)

![Illustrated connection walkthrough](images/chatgpt-setup.svg)

This is a schematic guide, not an actual account screenshot. Labels and availability depend on workspace permissions.

## Steps

1. Confirm the MCP service works on loopback, normally at `/mcp`.
2. Register and configure a private Secure MCP Tunnel using official OpenAI instructions. Restrict its destination to the MCP service. The exported `deployment/systemd/portfolio-tunnel.service.txt` is host-specific; private registration credentials are excluded. Review its root privileges and paths before use.
3. In ChatGPT on the web, open Plugins, select +, and choose Add custom MCP server.
4. Name the connection Mofid MCP. Under Connection select Tunnel and choose your private tunnel.
5. Configure authentication and access according to workspace policy. Review the warning and choose Create as a plugin only if you accept it.
6. Review discovered tools, install the plugin and select it using @ in a new conversation.
7. Test connectivity first, then cached report retrieval. Never commit passwords, tunnel identifiers or financial data.

## Example test

- Prompt: Check the MCP connection.
- Expected tool: `test_connection`
- Synthetic response: Connection status OK; financial report retrieval has not yet been verified.

[More example prompts](EXAMPLES.en.md)

## Official references

- [Connect a custom MCP server](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)
- [Connect and test a plugin](https://developers.openai.com/plugins/deploy/connect-chatgpt)

This private connection is not a public OpenAI plugin listing.
