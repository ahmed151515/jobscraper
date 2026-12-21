# 01: End-to-end Wuzzuf fetch tracer bullet

**What to build:** Upgrade an existing v1 database cleanly in place to schema v2 (preserving all WhatsApp Channels, Posts, Classifications, Reviews, Fetch runs, and Classify runs), accept an optional Wuzzuf Source section in `config.json` (disabled by default for backwards compatibility), fetch active newest-first listings from Wuzzuf's live JSON:API listing endpoint with accurate `Africa/Cairo` timestamps, resolve company names cleanly without timeouts or hidden-company leaks, preserve each listing's Wuzzuf job URL so the user can open and apply on Wuzzuf, clean HTML into readable structured `content`, enforce strict per-Source deduplication so Wuzzuf never repeats its own jobs, and support `js fetch --source wuzzuf` without loading the WhatsApp client or taking the WhatsApp lock.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

## Acceptance criteria

- [ ] Upgrading a schema-v1 SQLite database to schema-v2 runs atomically in a transaction, is idempotent on repeat startup, passes integrity and foreign-key checks, and preserves every existing WhatsApp Channel, Post, `post_channels` row, Classification, Review mark, Fetch run, and Classify run (with all new Post metadata columns `NULL` on existing WhatsApp Posts).
- [ ] New nullable columns on `posts` store `title`, `company`, `url`, `location`, `work_mode`, `career_level`, `work_type`, `categories`, `published_at`, `expires_at`, and `salary`.
- [ ] New `sources` table tracks non-Channel Source operational state (`source_key`, `name`, `kind`, `enabled`, `last_fetched_at`, `last_error`, `cursor`, `updated_at`), and new `post_sources` table enforces uniqueness on `(source_key, external_id)` with an index on `post_hash`.
- [ ] `fetch_runs` keeps all existing columns intact and adds nullable/defaulted per-Source summary columns (`sources_total`, `sources_ok`, `sources_failed`, `sources_json`).
- [ ] Legacy `config.json` without a `sources` section loads cleanly with `sources.wuzzuf.enabled = false`, `max_new_per_run = 200` (`1..1000`), `page_size = 25` (`10..50`), and `request_delay_seconds = 1.0`. Invalid `sources` values raise a configuration error without overwriting the last valid config.
- [ ] Wuzzuf fetching uses `GET https://wuzzuf.net/api/job?page[limit]=N&page[offset]=M&sort=-postedAt` with descriptive headers, gzip support, and an explicit HTTP timeout (never uses stale `/feeds/all-jobs.xml`, never uses `include=company`, and never scrapes Emotion CSS HTML).
- [ ] Non-active listings (`status != "active"`) are skipped, `postedAt` is parsed in `Africa/Cairo` local time, `hideCompany = true` keeps `company` as `None`, `hideSalary = true` keeps `salary` as `None`, and company names are resolved via `GET https://wuzzuf.net/api/company/{id}` with an in-memory per-run cache (falling back to `company = None` if a single company lookup fails).
- [ ] Each stored Wuzzuf Post preserves its canonical `https://wuzzuf.net/jobs/p/{slug}` URL in `url`, strips HTML tags/entities cleanly, and prepends a concise structured metadata header (`Title`, `Company`, `Location`, `Work mode`, `Career level`, `Experience`, `Work type`, `Categories`, `Salary` when visible) above description and requirements in `content`.
- [ ] Re-fetching skips every External ID already stored in `post_sources` before calling company lookup or inserting/classifying, never creates duplicates or resets Classification even if listing text shifts, and never adds fuzzy/URL deduplication between Wuzzuf and WhatsApp (exact `post_hash` PK safety still attaches a `post_sources` link cleanly instead of crashing).
- [ ] Pagination stops early on an already-seen page or before the watermark (with a 5-minute overlap), obeys `MAX_PAGES` and `max_new_per_run` on first run (never crawling the full archive), and advances `sources.cursor` only when a sweep finishes cleanly (not when errored or truncated).
- [ ] HTTP `403`, `429`, challenge HTML, timeout, or malformed JSON raises a clean Source error without bypass retries, stealth headers, proxies, or browsers; pure stdlib HTTP is used so windowless `jsw.exe` never flashes a console.
- [ ] `js fetch --source wuzzuf` validates Source names, skips importing/initializing `neonize`, skips acquiring `whatsapp.lock`, and records the Fetch run cleanly.
- [ ] All tests pass offline using fixture payloads and injectable HTTP/session seams (covering DB migration, config backwards compatibility, Wuzzuf adapter parsing/edge cases, and `run_fetch` `--source wuzzuf` isolation).
