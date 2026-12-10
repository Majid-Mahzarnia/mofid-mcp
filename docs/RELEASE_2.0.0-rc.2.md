# Portfolio Monitor 2.0.0-rc.2

Release candidate dated 2026-12-10.

## Improvements

- Continuous technical and fundamental research.
- Historical research engine 9.1.0.
- Adjusted close-to-close return statistics.
- Historical windows: all, 1, 3, 5, 10, 30, 90 and 240 sessions.
- Statistical ranking 1.1.0.
- Inferred primary and secondary equity classification.
- Primary-equity history recovery priority.
- Preservation of limited historical datasets.
- Protection against incomplete historical replacement.
- Historical request cooldown and diagnostic logging.
- Full-market Backtest V1 and V2.
- Continuous Backtest wrapper 1.2.0.
- Shared read-only candle snapshot for both backtest models.
- Fingerprint-based recalculation.
- Independent temporal validation 1.1.0.
- NAV Research V2 with historically valid observations.
- Updated systemd timers and Ubuntu installer integration.

## Compatibility

- Release API: 2.0.0-rc.2.
- Snapshot schema: 1.31.0.
- Validation report versions: 1.0.0 and 1.1.0.
- Existing MCP tool interfaces retained.

## Verification

- Production database integrity check passed.
- Python syntax checks passed.
- Direct MCP connectivity verified.
- Historical NAV research tested against the production database.
- Validation fingerprint generation verified.
- Immutable backtest snapshot installed; runtime verification pending.
- Unchanged-input fingerprint skipping requires further verification.
- Fresh-host installation has not yet been end-to-end tested.

## Limitations

- Research and backtest results remain exploratory.
- Historical returns do not establish future profit probability.
- Primary equity classification is inferred, not exchange-certified.
- Current NAV must pass identity and freshness checks.
- Historical NAV is not included in trading scores.
- Money flow remains unverified and excluded from scoring.
- No production trading strategy approval.
- No automatic order placement.
- No guaranteed investment returns.

See RELEASE_2.0.0-rc.1.md for earlier architecture and deployment notes.
