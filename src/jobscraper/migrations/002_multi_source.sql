-- Migration 002: multi-source schema extensions (v1 -> v2)

ALTER TABLE posts ADD COLUMN title TEXT;
ALTER TABLE posts ADD COLUMN company TEXT;
ALTER TABLE posts ADD COLUMN url TEXT;
ALTER TABLE posts ADD COLUMN location TEXT;
ALTER TABLE posts ADD COLUMN work_mode TEXT;
ALTER TABLE posts ADD COLUMN career_level TEXT;
ALTER TABLE posts ADD COLUMN work_type TEXT;
ALTER TABLE posts ADD COLUMN categories TEXT;
ALTER TABLE posts ADD COLUMN published_at INTEGER;
ALTER TABLE posts ADD COLUMN expires_at INTEGER;
ALTER TABLE posts ADD COLUMN salary TEXT;

CREATE TABLE IF NOT EXISTS sources (
    source_key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    last_fetched_at INTEGER,
    last_error TEXT,
    cursor TEXT,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS post_sources (
    post_hash TEXT NOT NULL REFERENCES posts(hash) ON DELETE CASCADE,
    source_key TEXT NOT NULL REFERENCES sources(source_key) ON DELETE CASCADE,
    external_id TEXT NOT NULL,
    first_seen_at INTEGER NOT NULL,
    PRIMARY KEY (source_key, external_id)
);

CREATE INDEX IF NOT EXISTS idx_post_sources_post_hash
    ON post_sources(post_hash);

ALTER TABLE fetch_runs ADD COLUMN sources_total INTEGER NOT NULL DEFAULT 0;
ALTER TABLE fetch_runs ADD COLUMN sources_ok INTEGER NOT NULL DEFAULT 0;
ALTER TABLE fetch_runs ADD COLUMN sources_failed INTEGER NOT NULL DEFAULT 0;
ALTER TABLE fetch_runs ADD COLUMN sources_json TEXT;
