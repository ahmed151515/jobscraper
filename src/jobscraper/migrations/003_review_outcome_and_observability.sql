-- Migration 003: review outcomes and backend observability (v2 -> v3)

ALTER TABLE posts ADD COLUMN review_outcome TEXT CHECK (review_outcome IN ('applied', 'dismissed'));
UPDATE posts SET review_outcome = 'applied' WHERE reviewed_at IS NOT NULL AND review_outcome IS NULL;

ALTER TABLE classifications ADD COLUMN ai_backend TEXT;
ALTER TABLE classify_runs ADD COLUMN backend TEXT;
ALTER TABLE classify_runs ADD COLUMN model TEXT;

CREATE INDEX IF NOT EXISTS idx_posts_review_outcome
    ON posts(review_outcome);
