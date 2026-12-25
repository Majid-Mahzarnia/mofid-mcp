CREATE INDEX idx_account_orders_date
ON account_orders(order_date);

CREATE INDEX idx_account_orders_status
ON account_orders(status);

CREATE INDEX idx_account_transactions_date
ON account_transactions(transaction_date);

CREATE INDEX idx_candle_time
ON daily_candles(candle_time);

CREATE INDEX idx_global_candidate_score
ON global_ranking_candidates(
    horizon,
    score DESC,
    generated_epoch
);

CREATE INDEX idx_incremental_run
ON incremental_events(run_id, dataset, action);

CREATE INDEX idx_money_flow_history
ON money_flow_observations(
    isin,
    trade_date,
    observed_at
);

CREATE INDEX idx_nav_isin
ON fund_nav(isin, snapshot_time);

CREATE INDEX idx_nav_observed_at
ON fund_nav_observations(observed_at);

CREATE INDEX idx_opportunity_score
ON opportunity_history(horizon, score DESC);

CREATE INDEX idx_snapshot_time
ON market_snapshots(snapshot_time);

CREATE INDEX idx_trade_levels_history
ON trade_level_history(isin, horizon, observed_at);

CREATE INDEX idx_universe_group
ON market_universe(market_unit, analysis_status);

CREATE TABLE account_export_windows (
    dataset TEXT NOT NULL,
    source_file TEXT NOT NULL,
    requested_start TEXT NOT NULL,
    requested_end TEXT NOT NULL,
    export_epoch REAL NOT NULL,
    mode TEXT NOT NULL,
    processed INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (dataset, source_file)
);

CREATE TABLE account_imports (
    dataset TEXT NOT NULL,
    source_file TEXT NOT NULL,
    file_hash TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    source_records INTEGER NOT NULL,
    inserted_records INTEGER NOT NULL,
    updated_records INTEGER NOT NULL,
    PRIMARY KEY(dataset, source_file, file_hash)
);

CREATE TABLE account_opening_balances (
    balance_key TEXT PRIMARY KEY,
    balance_date TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    source_file TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE TABLE account_order_versions (
    version_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    source_file TEXT NOT NULL,
    UNIQUE(order_id, payload_hash)
);

CREATE TABLE account_orders (
    order_id TEXT PRIMARY KEY,
    order_date TEXT NOT NULL,
    symbol TEXT,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    source_file TEXT NOT NULL
);

CREATE TABLE account_reconciliation (
    dataset TEXT PRIMARY KEY,
    last_success_epoch REAL NOT NULL,
    last_success_at TEXT NOT NULL,
    source_file TEXT NOT NULL,
    source_records INTEGER NOT NULL,
    local_records INTEGER NOT NULL,
    review_status TEXT NOT NULL
);

CREATE TABLE account_reconciliation_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset TEXT NOT NULL,
    source_file TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    source_records INTEGER NOT NULL,
    local_records INTEGER NOT NULL,
    status TEXT NOT NULL,
    UNIQUE(dataset, source_file)
);

CREATE TABLE account_sync_state (
    dataset TEXT PRIMARY KEY,
    last_record_date TEXT,
    last_import_at TEXT NOT NULL,
    source_file TEXT NOT NULL,
    records INTEGER NOT NULL
);

CREATE TABLE account_transactions (
    transaction_key TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    occurrence INTEGER NOT NULL,
    transaction_date TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    source_file TEXT NOT NULL
);

CREATE TABLE backtest_v2_runs (
    run_id TEXT PRIMARY KEY,
    generated_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE backtest_v2_trades (
    run_id TEXT NOT NULL,
    isin TEXT NOT NULL,
    horizon TEXT NOT NULL,
    period TEXT NOT NULL,
    entry_time INTEGER NOT NULL,
    exit_time INTEGER NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (
        run_id,
        isin,
        horizon,
        period,
        entry_time
    )
);

CREATE TABLE daily_candles (
    isin TEXT NOT NULL,
    candle_time INTEGER NOT NULL,
    adjusted INTEGER NOT NULL,
    open REAL NOT NULL,
    high REAL NOT NULL,
    low REAL NOT NULL,
    close REAL NOT NULL,
    volume REAL NOT NULL,
    imported_at TEXT NOT NULL,
    source_file TEXT NOT NULL,
    PRIMARY KEY (isin, candle_time, adjusted),
    FOREIGN KEY (isin) REFERENCES instruments(isin)
);

CREATE TABLE extended_asset_history (
    run_id TEXT NOT NULL,
    isin TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (run_id, isin)
);

CREATE TABLE extended_asset_state (
    isin TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    market_unit INTEGER,
    asset_group TEXT NOT NULL,
    last_attempt_epoch REAL NOT NULL,
    last_attempt_at TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE financial_cache (
    isin TEXT PRIMARY KEY,
    fetched_epoch REAL NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE financial_history (
    isin TEXT NOT NULL,
    snapshot_time TEXT NOT NULL,
    eps REAL,
    pe REAL,
    gpe REAL,
    dps REAL,
    average_volume_30 REAL,
    average_volume_90 REAL,
    raw_json TEXT,
    PRIMARY KEY (isin, snapshot_time)
);

CREATE TABLE fund_nav (
    isin TEXT NOT NULL,
    snapshot_time TEXT NOT NULL,
    nav_date TEXT,
    nav_cancel REAL,
    nav_issuance REAL,
    market_price REAL,
    premium_percent REAL,
    PRIMARY KEY (isin, snapshot_time)
);

CREATE TABLE fund_nav_observations (
    run_id TEXT NOT NULL,
    isin TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (run_id, isin)
);

CREATE TABLE global_analysis_imports (
    run_id TEXT PRIMARY KEY,
    generated_at TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    details_count INTEGER NOT NULL,
    rankings_count INTEGER NOT NULL
);

CREATE TABLE global_ranking_candidates (
    isin TEXT NOT NULL,
    horizon TEXT NOT NULL,
    asset_group TEXT NOT NULL,
    run_id TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    generated_epoch REAL NOT NULL,
    score REAL NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (isin, horizon)
);

CREATE TABLE global_symbol_analysis (
    isin TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    asset_group TEXT NOT NULL,
    run_id TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    generated_epoch REAL NOT NULL,
    trade_date TEXT,
    payload_json TEXT NOT NULL
);

CREATE TABLE imported_files (
    file_path TEXT NOT NULL,
    file_hash TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    records INTEGER,
    PRIMARY KEY (file_path, file_hash)
);

CREATE TABLE incremental_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    isin TEXT NOT NULL,
    dataset TEXT NOT NULL,
    action TEXT NOT NULL,
    records INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE instruments (
    isin TEXT PRIMARY KEY,
    symbol TEXT,
    company TEXT,
    asset_group TEXT,
    market_unit INTEGER,
    sector INTEGER,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);

CREATE TABLE market_backtest_runs (
    run_id TEXT NOT NULL,
    horizon TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (run_id, horizon)
);

CREATE TABLE market_backtest_trades (
    run_id TEXT NOT NULL,
    isin TEXT NOT NULL,
    horizon TEXT NOT NULL,
    entry_time INTEGER NOT NULL,
    exit_time INTEGER NOT NULL,
    return_percent REAL NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (
        run_id,
        isin,
        horizon,
        entry_time
    )
);

CREATE TABLE market_batch_history (
    run_id TEXT NOT NULL,
    isin TEXT NOT NULL,
    symbol TEXT NOT NULL,
    market_unit INTEGER NOT NULL,
    priority TEXT NOT NULL,
    selected_at TEXT NOT NULL,
    PRIMARY KEY (run_id, isin)
);

CREATE TABLE market_batch_state (
    isin TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    market_unit INTEGER NOT NULL,
    last_selected_epoch REAL NOT NULL,
    last_selected_at TEXT NOT NULL,
    selection_count INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE market_snapshots (
    isin TEXT NOT NULL,
    snapshot_time TEXT NOT NULL,
    closing_price REAL,
    last_price REAL,
    trade_value REAL,
    last_trade_date TEXT,
    liquidity_percentile REAL,
    PRIMARY KEY (isin, snapshot_time)
);

CREATE TABLE market_universe (
    isin TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    company TEXT,
    market_unit INTEGER,
    asset_group TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    last_seen_run TEXT NOT NULL,
    price_irr REAL,
    trade_value_irr REAL,
    analysis_status TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE market_universe_runs (
    run_id TEXT PRIMARY KEY,
    observed_at TEXT NOT NULL,
    total_symbols INTEGER NOT NULL,
    total_groups INTEGER NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE money_flow_discovery_samples (
    run_id TEXT PRIMARY KEY,
    observed_at TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE money_flow_observations (
    id INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL,
    isin TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    retail_buy_per_capita_irr INTEGER,
    retail_sell_per_capita_irr INTEGER,
    buyer_power REAL,
    net_retail_money_irr INTEGER,
    payload_json TEXT NOT NULL,
    UNIQUE(run_id, isin)
);

CREATE TABLE money_flow_symbol_samples (
                    run_id TEXT NOT NULL,
                    isin TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    trade_date TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (run_id, isin)
                );

CREATE TABLE opportunity_history (
    run_id TEXT NOT NULL,
    horizon TEXT NOT NULL,
    asset_group TEXT NOT NULL,
    isin TEXT NOT NULL,
    score REAL,
    rank INTEGER,
    raw_json TEXT NOT NULL,
    PRIMARY KEY (run_id, horizon, isin)
);

CREATE TABLE portfolio_snapshots (
    snapshot_time TEXT NOT NULL,
    symbol TEXT NOT NULL,
    quantity REAL,
    market_value REAL,
    total_profit REAL,
    raw_json TEXT NOT NULL,
    PRIMARY KEY (snapshot_time, symbol)
);

CREATE TABLE scan_runs (
    run_id TEXT PRIMARY KEY,
    generated_at TEXT NOT NULL,
    market_rows INTEGER,
    deep_candidates INTEGER,
    analyzed INTEGER,
    skipped INTEGER,
    raw_json TEXT
);

CREATE TABLE sync_state (
    isin TEXT NOT NULL,
    dataset TEXT NOT NULL,
    last_record_time INTEGER,
    last_success_at TEXT,
    status TEXT NOT NULL,
    PRIMARY KEY (isin, dataset)
);

CREATE TABLE technical_indicators (
    isin TEXT NOT NULL,
    snapshot_time TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    PRIMARY KEY (isin, snapshot_time)
);

CREATE TABLE trade_level_history (
    run_id TEXT NOT NULL,
    isin TEXT NOT NULL,
    horizon TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (run_id, isin, horizon)
);

CREATE TABLE history_retry_state (
                isin TEXT PRIMARY KEY,
                trade_date TEXT NOT NULL,
                reason TEXT NOT NULL,
                attempted_epoch REAL NOT NULL,
                retry_after_epoch REAL NOT NULL
            );
