# ATLAS Control Center

[فارسی](README.fa.md) · [Product](../docs/atlas/PRODUCT.en.md) · [Install](../docs/atlas/INSTALL.en.md) · [Operations](../docs/atlas/OPERATIONS.en.md) · [Technical reference](../docs/atlas/REFERENCE.en.md)

Control Center 3.0.0-rc.1 integrates the existing core with a bilingual interactive market and operations UI. Use the [verified release](https://github.com/Majid-Mahzarnia/mofid-mcp/releases/tag/v3.0.0-rc.1) for fresh installation or supported upgrades.

[![Actual ATLAS demo dashboard](../docs/screenshots/overview-en.png)](../docs/screenshots/README.md)

The image uses synthetic data. Eight actual Chromium captures passed in [GitHub Actions](https://github.com/Majid-Mahzarnia/mofid-mcp/actions/runs/48597619717).

## Source and deployment

The self-contained one-click-install.sh contains server.py, broker.py, bridge.py, admin.py, index.html, style.css, app.js and test.py. Extract these files in an isolated environment:

```bash
bash one-click-install.sh --extract "$PWD/atlas-source"
bash one-click-install.sh --self-test
```

The extraction directory must not already exist. Python cryptography is required for the synthetic self-test; Node.js is used for JavaScript syntax verification if available. See the installation guide for packages and acceptance. Use the release installer, not direct extraction, to deploy on a host.

Actual Agent upgrade and browser demo rendering passed. Clean-host end-to-end installation, production mobile QA, real new provider authentication and external tunnel registration remain unverified. No automatic orders, unrestricted shell console, arbitrary SQL or independent broker account per UI user is provided.

The old Auth Web is retained only for migration rollback. Do not execute the migration rollback command as a generic UI upgrade undo. See the operations guide.
