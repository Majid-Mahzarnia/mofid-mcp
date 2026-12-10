# ATLAS Capital Protection & Monthly Profit Engine

[فارسی](README.fa.md)

**Version 0.1.0-research / schema capital.1.** Independent research addition on main. The existing ATLAS v3.0.0-rc.1 release, installer, MCP tools, dashboard, ranking, services and databases are unchanged. This is not a live trading model, calibrated forecast, or release approval.



## Current research build: 0.3.0 — Opportunity Intelligence and dashboard

The six-month scope and independent three-month 55% filter remain in force. Every universe member, including instruments with only one completed bar, is screened. Opportunity paths are ESTABLISHED_RESEARCH, EMERGING_RESEARCH, CURRENT_HISTORY_REVIEW and DATA_REVIEW. Primary equity identity is inferred, not official; funds, secondary equity identity and other assets are separated in summaries. Observed momentum, prior price ranges, volume and timestamp-checked stored trade value are descriptive evidence only. No raw execution price, calibrated probability or verified market regime is implied.

An independent dashboard overlay is built from the SHA256-pinned ATLAS v3.0.0-rc.1 installer, which is not overwritten. New views: capital protection (including historical return/drawdown scatter), established/emerging research, liquidity and entry, and monthly validation. The overview's first section presents up to five positive five-observation historical returns per path and primary-equity/fund group with current bars and no observed date gaps. This is a descriptive sorting choice, not a buy or capital-safety ranking. All other instruments remain accessible through research data and the existing search. The existing Statistical Ranking formula, chart selection and display are unchanged.

The authenticated read-only API uses a bounded root-owned sanitized public-market summary; it does not read or publish the private portfolio report. Unavailable or stale reports suppress the top lists. The overlay's existing-host upgrade acceptance includes the new HTTPS endpoint and RBAC, and the original installer rollback is retained. The candidate scheduler uses independent systemd services, one CPU, memory caps, read-only market access, atomic publication and failure invalidation. It runs five minutes after the preceding cycle completes. The lifecycle records observed path changes, not actual listing or trade events.

On an existing Agent, first run audit-live.sh on a pinned clean checkout. Only after successful live audit and CI, run scheduler/install-existing.sh with the exact new audit capital-latest.json path. The installer refuses pre-existing independent directories or modified original UI sources, verifies the audit model fingerprint, prepares the new services, obtains consent, verifies publication, then runs the existing backed-up overlay upgrade and enables the timer. Existing core/MCP/tunnel/database files are unchanged. New files are retained for diagnosis if installation fails; do not retry blindly. No fresh-host deployment, live scheduler acceptance, MCP capital tool integration, or validated strategy approval is claimed until tested. No automatic order submission.


## Current research build: 0.2.0

The user's revised scope limits the new engine to **at most six Gregorian calendar months** through the latest valid completed stored date. The legacy ATLAS engine and its full history are unchanged. In the new report, the "all" window means all available observations within this cap; longer session windows may be insufficient. Older observations are read only for inventory/fingerprint and coverage provenance, not used as model price features or outcomes.

Every current universe member is screened. One or several valid recent bars can produce a NEW_OPPORTUNITY_WATCHLIST item with available 1/3/5-return statistics and missing-data flags. Short observed history does not prove a new listing. No 55% three-month pass is inferred from one week; the watchlist is not a buy ranking.

Cross-sectional research now uses a shared observed date calendar and common disjoint outcome blocks across current comparable asset/sector cohorts. Only primary equity candidates with known sector are pooled; all universe members remain individually screened. Missing paths are unresolved, and counts of distinct time blocks are separate from counts of securities. Cohort event bounds are descriptive, not fitted forecasts. No independent holdout, execution validation, or calibrated forecast is claimed. Six months can be insufficient even for a large cross-section.

The audit writes capital-progress.json beside the independent result, and logs measured symbol-screening progress every 50 symbols (also first/last). Completion is recorded only after the report is published. A stale RUNNING progress record may remain after forced termination; consult systemd. The previous report remains a separate historical run. Existing MCP/dashboard/installer integration is not modified.

The following sections describe the original research design; this scope restriction supersedes any broader new-engine historical window.


## Objective and hard veto

Preserve capital before pursuing net monthly return above 10%. No opportunity is forced. The current build returns NO_TRADE and publishes no actionable ranking; all future probabilities are UNKNOWN (JSON null). No order endpoint or execution code exists. Setting risk thresholds cannot promote this research model to an approved strategy.

## What was implemented

- A read-only SQL inventory of the current market universe and adjusted daily OHLCV, plus counts of public-market source tables. Account tables are not queried.
- Existing historical research indicator/date conventions are reused without modifying the original module. All valid universe instruments are analyzed, not only the old Top 10. The research output is separate from the existing snapshot.
- Positive, negative and flat observed sessions, cumulative returns, positive/negative means, median, daily profit factor, volatility, downside deviation, drawdown and recovery/streaks. Windows: all, 240, 90, 60, 30, 20, 10, 5.
- An independent 55% positive-session filter over three Gregorian calendar months in Tehran, anchored at the latest valid stored completed date. This is distinct from 90 observed sessions and is not a probability of profitable trades. A 40-return reporting floor is exploratory, not a validated risk threshold.
- Historical next-observed-open to terminal-observed-close proxies for 5/10/15/20/22 bars. BASE_COST and HIGH_COST are the conservative cost scenarios already used by market_backtest_v2.py: respectively (0.5%, 1.0%, 0.2%) and (0.8%, 1.5%, 0.5%) buy cost, sell cost and slippage per side. These are assumptions, not verified current fee schedules or asset-specific execution costs.
- Disjoint outcome windows with one unused observed bar, unresolved zero-volume paths retained, target-touch versus terminal-exit distinction, MAE/MFE, mean/median/worst proxy return, event counts, missing-outcome bounds and empirical tail risk. Nominal Wilson intervals are labeled iid-only and not corrected for dependence or selection. At least 30 complete samples are required to display an empirical frequency; this floor is not sufficient proof of reliability.
- Technical nearest-neighbor research with past-only RSI/MACD/ATR/MA/momentum/volume and recent range distances. No point-in-time financial or flow features are invented. The similarity rule is not calibrated.
- Fixed chronological 60/20/20 proxy evaluation, expanding development evaluation and frozen final segment; no holdout-driven threshold changes. Training outcomes must finish before the tested signal. Brier and reliability bins are unavailable if evidence is inadequate. The final segment is retrospective, not a verified independent holdout.
- Configurable capital loss magnitude and explicit nullable probability/ES thresholds. See policy.example.json. The 1% default expresses the user's preference, not a guaranteed stop-loss. No approval key is accepted.
- Private cached account review uses the existing operational.analyze_portfolio and existing normalized symbol semantics. Stale and ambiguous records are not treated as verified. Exit and replacement decisions remain WAIT_FOR_CONFIRMATION / INSUFFICIENT_EVIDENCE. Private reports are not included in public market output.
- Separate atomic JSON report, source/configuration/code fingerprints, bounded rows and output size, fixed-action audit runner with systemd resource and filesystem constraints.

## What is not yet validated or implemented

The available adjusted history cannot establish executable fills, corporate-action handling of raw execution prices, queues, price limits, halts, delisted securities, historical universe membership, official benchmark and breadth, point-in-time advanced fundamentals, verified money flow, actual fees, market-regime calibration or independent prospective holdout. A 22-observed-bar outcome is not guaranteed to equal one calendar month. Missing source bars and survivorship can bias the historical samples; zero-volume paths remain unresolved rather than assumed executed. No automatic stop, portfolio correlation model, validated entry/exit, profit-protection optimization, replacement ranking, approved model probability, or paper trading strategy has been completed.

The eight requested new ranking namespaces exist as empty, unavailable outputs. New MCP/CLI/dashboard integration and permanent services/timers are not activated in this build. Existing interfaces and installer are unchanged. Do not treat successful synthetic tests as a positive strategy result.

## Source and execution

Files: production-src/portfolio-capital/{engine.py,policy.py,validation.py,baseline.py,portfolio_review.py,audit-live.sh}. The runner requires the existing operational Ubuntu Agent, existing service identities, a compatible installed legacy ranking blob, Python 3 and systemd. It creates a new run directory under /var/lib/portfolio-capital-audit. The database is opened read-only, with query_only enabled. The transient jobs run as mofid-agent, with no network, resource caps and read-only system/home. The only network request is the existing local read-only cached MCP report call; no refresh or broker login is initiated. Private input is removed after review. Reports stay local.

Review and run from a pinned, clean source checkout as root:

```bash
bash production-src/portfolio-capital/audit-live.sh
```

This checks installed ranking source, compares its full output with the unchanged repository version using a fixed clock and identical captured public-market inputs, runs independent research, optionally reviews the private cached portfolio, and prints aggregate diagnostics and a Ghanizan research-only summary. No existing unit is restarted or installed. A live audit PASS is not a model approval.

## Test evidence

CI runs legacy operational tests, old ranking and indicator self-tests, byte-for-byte legacy source checks, full-output regression on identical fixtures, new research tests, and existing ATLAS isolated self-test. A fixture result is not live same-input acceptance. The actual host audit and live-data capacity are pending until the runner is executed on Agent.

## Next acceptance gates (not completed)

1. Run the host audit, verify actual legacy comparison, schema inventory, resource use and research outputs.
2. Establish point-in-time data contracts for raw prices, limits/halts, liquidity and fees, benchmark, official filings and verified flow, and history of universe membership. No arbitrary fallback values.
3. Build executable-label validation with pre-registered risk thresholds, purging/embargo, market-regime groups, independent holdout, multiple-testing safeguards, realistic cost/slippage and portfolio drawdown including all unresolved outcomes. If the goal is not supported, retain NO_TRADE.
4. Only then add and test read-only MCP/CLI/dashboard integration, independent reporting service and timers with explicit rollback.
5. Prospective paper evaluation must precede any operational approval. No order placement is in scope.
