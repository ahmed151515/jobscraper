# 02: Schema v3 (`Applied` / `Dismissed`), search/filters, and backend observability

**What to build:** Upgrade the SQLite schema safely from v2 to v3 (with a rolling backup taken first) to separate human Review outcomes (`Applied`, `Dismissed`, `Unreviewed` + Undo) from AI `Classification`, record `AI backend` and `Model` on classifications and Classify runs, add parameterized search/source/work-mode/sort/pagination queries, expose run-history queries and Wuzzuf cursor reset, and align the domain glossary.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Migration `003` upgrades schema v2 → v3 idempotently inside a transaction, taking a rolling backup first on existing v2 databases, adding:
  - `posts.review_outcome TEXT CHECK (review_outcome IN ('applied', 'dismissed'))` (migrating existing `reviewed_at IS NOT NULL` rows to `'applied'`).
  - Nullable `classifications.ai_backend TEXT`.
  - Nullable `classify_runs.backend TEXT` and `classify_runs.model TEXT`.
- [ ] Human review update API accepts `'applied'`, `'dismissed'`, or `None` (Undo, clearing both `reviewed_at` and `review_outcome`), refuses non-`Matched` Posts, and keeps legacy boolean semantics compatible for the existing read-only browser UI (`True` → `'applied'`, `False` → `None`).
- [ ] Counts expose `unreviewed`, `applied`, `dismissed`, `rejected`, `failed`, and `pending` accurately without breaking existing callers expecting combined reviewed counts where relevant.
- [ ] `Classification` writes record `ai_backend` alongside `model`; `Classify run` writes record `backend` and `model`.
- [ ] Post listing supports parameterized `search` (Arabic + English across `title`, `company`, `location`, `content`), `source` (`"wuzzuf"`, `"whatsapp"`, or a specific Channel JID), `work_mode`, `sort` (`"first_seen"` default or `"published"`), and pagination.
- [ ] History queries return recent `Fetch runs` (including per-Source JSON summary) and `Classify runs` (including `backend` and `model`), and a cursor-reset helper clears `sources.cursor` for a given external Source key (for Wuzzuf **Re-scan Recent Jobs**).
- [ ] `GLOSSARY.md` defines `Unreviewed`, `Applied`, and `Dismissed` cleanly under `Review`, preserving strict separation from `Classification` (`Pending`, `Matched`, `Rejected`, `Failed`).
- [ ] Automated tests cover v2 → v3 migration (including legacy `reviewed_at` backfill), `applied`/`dismissed`/`None` transitions and conflict handling, Arabic+English search/filter/sort/pagination, observability columns, run-history queries, and cursor reset against real temp SQLite databases.
