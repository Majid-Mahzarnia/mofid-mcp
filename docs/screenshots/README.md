# ATLAS screenshot gallery

[فارسی](README.fa.md) · [Product guide](../atlas/PRODUCT.en.md) · [Repository](../../README.en.md)

All eight PNGs are actual Chromium captures of the released ATLAS application (v3.0.0-rc.1) using an isolated, synthetic dataset and mocked integration status. The capture harness adds the visible DEMO watermark. They are not captures of a real brokerage account, real market observations or production infrastructure. The simulated ranking is only for interface demonstration, not the result of the production ranking filter. Screenshots freeze a moment in the interface; activity indicators animate when running in the application.

## Dashboard — dark theme, English

![ATLAS English overview](overview-en.png)

## Dashboard — Persian / RTL

![ATLAS Persian overview](overview-fa.png)

## Symbol research and interactive candles

![ATLAS symbol chart](symbol-en.png)

## Portfolio allocation and holdings

![ATLAS demo portfolio](portfolio-en.png)

## Infrastructure and service control

![ATLAS infrastructure](infrastructure-en.png)

## Live scanner and coverage

![ATLAS scanner](scanner-en.png)

## Light theme

![ATLAS light theme](overview-light-en.png)

## Sign-in

![ATLAS sign-in](login.png)

## Reproduce the screenshots

[GitHub Actions capture run](https://github.com/Majid-Mahzarnia/mofid-mcp/actions/runs/48597619717) passed and committed the eight images to main (commit 57ad8bd). The source is extracted from the checksum-verified installer. [capture_demo.py](capture_demo.py) creates an isolated local test database, launches the real UI, navigates with Playwright, and captures PNGs. The [workflow](../../.github/workflows/atlas-doc-screenshots.yml) documents the dependencies and invocation. Do not substitute production database, credentials, profile or live account endpoints into this harness. This desktop demo browser test is not a full mobile test or a clean-host deployment test.
