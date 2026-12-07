# Example prompts and responses

[فارسی](EXAMPLES.md)

All examples below are illustrative, not actual MCP transcripts. No real account data, prices, balances, quantities, returns, symbols or identifiers are shown. Placeholders are not measurements.

## 1. Portfolio overview
**Prompt:** Read my latest valid Mofid portfolio report. Summarize its date, holdings value, profit/loss and data limitations.

**Illustrative response:**
| Field| Example|
|---|---|
| Report timestamp| [REPORT_TIMESTAMP] |
| Portfolio value| [MASKED] |
| Profit/loss| [MASKED] |
| Data source| Cached Mofid report|
| Freshness| [VERIFY_TIMESTAMP] |

Use `get_mofid_report`; do not use the demo `get_portfolio` as real account data.

## 2. Holdings analysis
**Prompt:** Analyze allocation and concentration using the latest report. State missing information explicitly and do not place orders.

**Illustrative response:**
| Asset| Allocation| Observation|
|---|---|---|
| [ASSET_A] | [MASKED] | [ASSESSMENT_PENDING] |
| [ASSET_B] | [MASKED] | [ASSESSMENT_PENDING] |

Concentration cannot be assessed until verified holdings and valuations are available.

## 3. Refresh
**Prompt:** Request a portfolio refresh and check its status. Do not present an older report as live data.

**Illustrative response:** Refresh requested; last valid report

Tools: `refresh_mofid_report`, `get_mofid_refresh_status`.

## 4. Transaction history
**Prompt:** If transaction history is available in the report, separate buys and sells and flag incomplete records.

**Illustrative response:**
| Asset| Side| Quantity| Amount|
|---|---|---|---|
| [ASSET_A] | BUY | [MASKED] | [MASKED] |
| [ASSET_B] | SELL | [MASKED] | [MASKED] |

If history is unavailable, state that rather than inventing transactions.

## 5. Market research
**Prompt:** If a standalone market scan result is available, compare short-term candidates using available indicators and explain limitations.

**Illustrative response:**
| Candidate| RSI | EMA | ATR | Momentum |
|---|---|---|---|---|
| [CANDIDATE_A] | [MASKED] | [MASKED] | [MASKED] | [MASKED] |

The scanner is standalone and experimental, not a confirmed MCP tool. No historical backtest or buy/sell recommendation is implied.

## 6. Order placement
**Prompt:** Can you place an order for me?

**Illustrative response:** Order execution is not implemented in this alpha. No order has been submitted.
