CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);

CREATE TABLE queue(isin TEXT PRIMARY KEY,symbol TEXT NOT NULL,catalog_id TEXT NOT NULL,issuer TEXT NOT NULL,priority INTEGER NOT NULL,status TEXT NOT NULL,attempts INTEGER NOT NULL DEFAULT 0,last_error TEXT);

CREATE TABLE requests(run_id INTEGER REFERENCES runs(id),seq INTEGER,requested_page INTEGER NOT NULL,purpose TEXT NOT NULL,status TEXT NOT NULL,evidence_json TEXT,PRIMARY KEY(run_id,seq));

CREATE TABLE runs(id INTEGER PRIMARY KEY,isin TEXT REFERENCES queue(isin),started_at TEXT NOT NULL,ended_at TEXT,status TEXT NOT NULL,request_budget INTEGER NOT NULL,reason TEXT);

CREATE TABLE sightings(run_id INTEGER,seq INTEGER,isin TEXT,trace TEXT,source_sha256 TEXT,PRIMARY KEY(run_id,seq,isin,trace,source_sha256),FOREIGN KEY(run_id,seq) REFERENCES requests(run_id,seq),FOREIGN KEY(isin,trace,source_sha256) REFERENCES versions(isin,trace,source_sha256));

CREATE TABLE versions(isin TEXT REFERENCES queue(isin),trace TEXT,source_sha256 TEXT,publication_at TEXT NOT NULL,status TEXT NOT NULL,record_json TEXT NOT NULL,PRIMARY KEY(isin,trace,source_sha256));
