CREATE TABLE IF NOT EXISTS app_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS channels (
    jid TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    last_server_id INTEGER NOT NULL DEFAULT 0,
    last_fetched_at INTEGER,
    last_error TEXT,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS posts (
    hash TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    first_seen_at INTEGER NOT NULL,
    reviewed_at INTEGER
);

CREATE TABLE IF NOT EXISTS post_channels (
    post_hash TEXT NOT NULL REFERENCES posts(hash) ON DELETE CASCADE,
    channel_jid TEXT NOT NULL REFERENCES channels(jid) ON DELETE CASCADE,
    server_id INTEGER NOT NULL,
    first_seen_at INTEGER NOT NULL,
    PRIMARY KEY (post_hash, channel_jid)
);

CREATE TABLE IF NOT EXISTS classifications (
    post_hash TEXT PRIMARY KEY REFERENCES posts(hash) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN ('pending', 'matched', 'rejected', 'failed')),
    reason TEXT,
    mode TEXT CHECK (mode IN ('keywords', 'ai')),
    model TEXT,
    filter_version INTEGER,
    error TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    classified_at INTEGER
);

CREATE TABLE IF NOT EXISTS fetch_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at INTEGER NOT NULL,
    finished_at INTEGER,
    status TEXT NOT NULL CHECK (status IN ('running', 'ok', 'error')),
    channels_total INTEGER NOT NULL DEFAULT 0,
    channels_ok INTEGER NOT NULL DEFAULT 0,
    channels_failed INTEGER NOT NULL DEFAULT 0,
    new_posts INTEGER NOT NULL DEFAULT 0,
    error TEXT
);

CREATE TABLE IF NOT EXISTS classify_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at INTEGER NOT NULL,
    finished_at INTEGER,
    status TEXT NOT NULL CHECK (status IN ('running', 'ok', 'error')),
    total INTEGER NOT NULL DEFAULT 0,
    matched INTEGER NOT NULL DEFAULT 0,
    rejected INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    error TEXT
);

CREATE INDEX IF NOT EXISTS idx_classifications_status
    ON classifications(status);
CREATE INDEX IF NOT EXISTS idx_posts_reviewed_at
    ON posts(reviewed_at);
CREATE INDEX IF NOT EXISTS idx_posts_first_seen_at
    ON posts(first_seen_at DESC);
CREATE INDEX IF NOT EXISTS idx_post_channels_channel
    ON post_channels(channel_jid);
CREATE INDEX IF NOT EXISTS idx_fetch_runs_started
    ON fetch_runs(started_at DESC);
CREATE INDEX IF NOT EXISTS idx_classify_runs_started
    ON classify_runs(started_at DESC);
