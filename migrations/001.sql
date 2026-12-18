CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT, vendor TEXT, started TEXT, finished TEXT, status TEXT,
    models INTEGER DEFAULT 0, warnings INTEGER DEFAULT 0, errors INTEGER DEFAULT 0,
    trigger TEXT, PRIMARY KEY (run_id, vendor)
);
CREATE TABLE IF NOT EXISTS source_fetches (
    run_id TEXT, vendor TEXT, sha TEXT, fetched_at TEXT, info TEXT
);
CREATE INDEX IF NOT EXISTS source_hash ON source_fetches(sha);
CREATE TABLE IF NOT EXISTS snapshots (
    run_id TEXT, vendor TEXT, model_id TEXT, model TEXT, PRIMARY KEY (run_id, vendor, model_id)
);
CREATE TABLE IF NOT EXISTS model_changes (
    run_id TEXT, vendor TEXT, model_id TEXT, info TEXT
);
CREATE TABLE IF NOT EXISTS price_observations (
    vendor TEXT, model_id TEXT, price_key TEXT, last_seen TEXT, price TEXT, removed INTEGER,
    PRIMARY KEY (vendor, model_id, price_key)
);
CREATE TABLE IF NOT EXISTS price_events (
    event_id TEXT PRIMARY KEY, run_id TEXT, vendor TEXT, model_id TEXT, price_key TEXT,
    event TEXT, detected_at TEXT, info TEXT
);
CREATE INDEX IF NOT EXISTS timeline ON price_events(vendor,model_id,detected_at);
CREATE TABLE IF NOT EXISTS auto_runs (local_day TEXT PRIMARY KEY, run_id TEXT);
