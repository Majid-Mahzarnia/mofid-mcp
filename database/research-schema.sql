CREATE INDEX idx_research_status
        ON historical_analysis(status, standard_available);

CREATE INDEX idx_research_symbol
        ON historical_analysis(symbol);

CREATE TABLE historical_analysis (
            isin TEXT PRIMARY KEY,
            symbol TEXT,
            asset_group TEXT,
            standard_available INTEGER NOT NULL,
            status TEXT NOT NULL,
            candle_count INTEGER NOT NULL,
            last_candle_date TEXT,
            fingerprint TEXT,
            calculated_at TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );

CREATE TABLE research_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );