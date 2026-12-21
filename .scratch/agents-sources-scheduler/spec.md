# Multi-Source Job Collection (Egypt-First v1: WhatsApp Channels + Wuzzuf)

Status: ready-for-agent

> **Context note:** The other two efforts on the [Wayfinder map](map.md) — silent Windows scheduling via `jsw.exe` (commit `bcf17f9`) and local agent AI backends + OS `keyring` `Secrets` + `js mcp` (commits `6733169`, `a21cf15`) — are already implemented. This spec covers the remaining unbuilt effort from [Select v1 job sources and risk boundaries](issues/08-grill-job-source-selection-and-risk.md) and [Generalize domain model and glossary for multi-source jobs](issues/09-grill-unified-source-domain-model.md).

## Problem Statement

Today, Job Scraper only collects Posts from followed WhatsApp Channels. Analysis of a real Job Scraper database (`2,850` Posts across `13` WhatsApp Channels) showed that only `14` Posts (`0.5%`) reference Wuzzuf — meaning users focused on the Egyptian job market are missing roughly `99.5%` of Wuzzuf listings. Adding external sources must not duplicate already-seen jobs on every Fetch, must not force users into risky scraping (LinkedIn cookies, browser automation, or anti-bot bypasses), must not break existing WhatsApp data or workflows, and must keep fetching and Classification cleanly separated under one `js fetch`, one OS Schedule, and one Review UI.

## Solution

Generalize the existing single-pipeline domain model so `js fetch` collects from both WhatsApp Channels and enabled external job Sources — starting with **Wuzzuf** (`wuzzuf.net`) as the single new Egypt-first v1 Source. Wuzzuf is fetched over plain HTTP with no credentials, no browser, and no anti-bot bypass, respecting its `robots.txt` and personal/non-commercial `user_agreement`. Repeat fetches skip already-seen External IDs in memory before fetching details or running Classification, so no job is re-downloaded or re-classified unnecessarily. All Sources share one unified `Post` model, one `Filter`, one `Classify` phase, and one local Review UI, with isolated per-Source error handling and optional `--source` filtering.

## User Stories

1. As an Egypt-based job seeker, I want Job Scraper to fetch job listings from Wuzzuf alongside my WhatsApp Channels, so that I stop missing the ~99.5% of Wuzzuf jobs that never appear in WhatsApp.
2. As a job seeker in a non-tech field (e.g., accounting, HR, sales, marketing, operations), I want the Wuzzuf Source to collect all job categories without hardcoded programming-only filters, so that my own Filter decides which Posts are Matched.
3. As a user with an existing WhatsApp-only database, I want upgrading to preserve all my existing Channels, Posts, Classifications, Reviews, and Fetch runs unchanged, so that I lose no history.
4. As a user with an existing `config.json` that has no `sources` section, I want Job Scraper to load it cleanly with Wuzzuf disabled by default, so that upgrading never silently starts polling an external website without my opt-in.
5. As a user, I want to enable or disable Wuzzuf in `config.json` (and via a simple CLI command), so that I control which Sources run during scheduled fetches.
6. As a user, I want one `js fetch` command and one native OS Schedule to cover all enabled Sources, so that I do not have to manage separate cron jobs or Task Scheduler tasks per platform.
7. As a user, I want to run `js fetch --source wuzzuf` or `js fetch --source whatsapp`, so that I can test or refresh one Source on demand without waiting on the other.
8. As a user running `js fetch --source wuzzuf` (or with WhatsApp disabled), I want Job Scraper to skip initializing or importing the WhatsApp client (`neonize`) and skip taking the WhatsApp session lock, so that Wuzzuf fetches work even without a WhatsApp session.
9. As a user running a combined `js fetch` where Wuzzuf is temporarily unreachable or returns HTTP `403`, I want WhatsApp Channels to still fetch normally (and vice versa), with the failure recorded cleanly on that Source and Fetch run.
10. As a security- and compliance-minded user, I want Wuzzuf fetching to use plain HTTP only, obey `robots.txt` rules, never scrape Emotion CSS classes, never bypass Cloudflare/CAPTCHA challenges, and never require credentials or API keys.
11. As a user, I want repeated scheduled fetches of Wuzzuf to skip every job whose External ID is already stored before fetching job details or invoking Classification, so that bandwidth and AI quota are spent only on brand-new listings.
12. As a user, I want Wuzzuf Posts that are re-seen with minor text or formatting edits to never create duplicate rows or trigger re-classification, because their `(source_key, external_id)` already exists.
13. As a user, I want WhatsApp Posts to keep using normalized `Post hash` deduplication across WhatsApp Channels exactly as before, so that cross-posted WhatsApp messages still merge and list every Source Channel.
14. As a user, I want no extra fuzzy or canonical-URL deduplication logic between Wuzzuf and WhatsApp Posts, so that the codebase stays simple and avoids fragile heuristics for a `0.5%` overlap.
15. As a user running `js fetch` with `classify.when = on_fetch`, I want newly fetched Wuzzuf Posts to be classified right after fetching (once per-Source locks are released), using the exact same Filter and AI backend as WhatsApp Posts.
16. As a user running `js fetch` with `classify.when = manual`, I want newly fetched Wuzzuf Posts to remain Pending and show up in the Pending warning until I run `js classify`.
17. As a user running `js classify` or `js mcp`, I want Classification to remain completely source-agnostic and never import `neonize` or contact Wuzzuf.
18. As a user reviewing Matched Posts in the local web UI, I want Wuzzuf Posts to display their structured fields when available — title, company, clickable job link, location, work mode (`on_site`/`hybrid`/`remote`), career level, work type, job categories, Published at date, and salary — while WhatsApp Posts continue rendering cleanly with just text, Source Channel names, and First seen.
19. As a user reviewing Posts, I want untrusted external links from job listings to allow only safe `http`/`https` schemes and render all external text safely (no raw HTML injection), so that a malicious listing cannot execute scripts in my browser.
20. As a user running `js status`, I want to see per-Source status (enabled/disabled, last fetch time, last error, and item counts) for both WhatsApp Channels and Wuzzuf in one view.
21. As a user running `js config show`, I want to see the non-secret `sources` settings alongside existing runtime settings.
22. As a user building or scheduling on Windows, I want windowless `jsw.exe` / `pythonw.exe` scheduled fetches to remain completely console-free when fetching Wuzzuf as well as WhatsApp.
23. As a developer planning future post-v1 Sources (such as curated Telegram public channels or Workable ATS watchlists), I want a clean Source adapter boundary so new Sources plug into `js fetch` without reshaping the database or classifier again.
24. As a user whose future post-v1 Source might require an API key, I want the design to reuse the existing OS `keyring` `Secrets` model rather than introducing plain-text `secrets.json`.

## Implementation Decisions

- **Vocabulary & ADR alignment:** Follow the updated `GLOSSARY.md` (`Post`, `Channel`, `Source`, `First seen`, `Published at`, `External ID`, `Post hash`, `Fetch`, `Fetch run`, `Classify`) and updated ADRs (`0001`, `0005`, `0008`). Do not rename `Post` to `Job` and do not introduce `secrets.json`.
- **Config schema (`config.json`, `schema_version` remains `1` for backwards compatibility):**
  - Add an optional `sources` object with a `wuzzuf` section:
    - `enabled` (boolean, default `false` so existing installs stay opt-in)
    - `max_new_per_run` (positive integer safety cap on newly stored jobs per run, default `200`, bounds `1..1000`)
    - `page_size` (integer, default `25`, bounds `10..50`)
    - `request_delay_seconds` (number, default `1.0`, polite delay between HTTP requests)
    - **Optional deterministic pre-filters** (evaluated **before** company lookup, DB insertion, and Classification so filtered-out jobs burn **zero AI tokens** and never clutter `posts`; empty list / `null` means allow all, keeping the adapter domain-agnostic):
      - `countries` (list of ISO country codes, e.g. `["EG"]`; empty = all countries)
      - `cities` (list of city names, case-insensitive, e.g. `["Cairo", "Giza"]`; empty = all cities)
      - `work_modes` (list of normalized modes: `on_site`, `hybrid`, `remote`; empty = all)
      - `career_levels` (list of Wuzzuf career level names, e.g. `Entry Level`, `Experienced`, `Manager`; empty = all)
      - `work_types` (list of Wuzzuf work type keys, e.g. `full_time`, `part_time`, `internship`, `freelance`; empty = all)
      - `work_roles` (list of Wuzzuf fixed job category names from `workRoles[].name`, e.g. `IT/Software Development`, `Customer Service/Support`, `Sales/Retail`; empty = all)
      - `max_experience_years` (optional non-negative integer; skip jobs whose `workExperienceYears.min` exceeds this value)
    - **Future GUI friendliness:** Expose these filter dimensions and known/observed allowed choices as structured option metadata (rather than opaque free-text conventions), so a future configuration GUI can render dropdowns/multi-selects directly on top of `config.json`. (Because Wuzzuf exposes `/api/country` live while taxonomy endpoints like `/api/work-roles` return `404`, combine canonical known values for `work_modes`/`work_types`/`career_levels` with distinct observed `work_roles`/`cities` values collected during fetches.)
  - Missing `sources` or missing any key under `sources.wuzzuf` defaults cleanly on load. Validation rejects non-object `sources`, non-boolean `enabled`, non-list filters, or out-of-range numeric settings without overwriting the previous valid config file.
  - Because Wuzzuf is keyless, no `Secrets` entry is added for v1.
- **SQLite schema migration (schema version `1` → `2`):**
  - Use a proper versioned migration path inside `Database.initialize()` that detects `PRAGMA user_version = 1` and applies migration `002` inside a transaction without dropping or altering existing WhatsApp data (existing `channels`, `posts`, `post_channels`, `classifications`, `fetch_runs`, `classify_runs` rows stay intact).
  - Add nullable structured columns on `posts`:
    - `title TEXT`
    - `company TEXT`
    - `url TEXT`
    - `location TEXT`
    - `work_mode TEXT` (e.g., `remote`, `hybrid`, `on_site`, or `NULL`)
    - `career_level TEXT` (optional Wuzzuf career level label)
    - `work_type TEXT` (optional work type label, e.g., `Full Time`)
    - `categories TEXT` (optional comma-joined fixed `workRoles` names)
    - `published_at INTEGER` (optional Unix epoch seconds from Source)
    - `expires_at INTEGER` (optional Unix epoch seconds from Source)
    - `salary TEXT` (optional formatted salary string when non-hidden)
  - Add a generalized `sources` table for non-Channel Source operational state (keeping `channels` untouched for WhatsApp-specific `jid` / `last_server_id` cursor semantics):
    - `source_key TEXT PRIMARY KEY` (e.g., `wuzzuf`)
    - `name TEXT NOT NULL`
    - `kind TEXT NOT NULL` (e.g., `wuzzuf`)
    - `enabled INTEGER NOT NULL DEFAULT 0`
    - `last_fetched_at INTEGER`
    - `last_error TEXT`
    - `cursor TEXT` (optional Source-specific watermark)
    - `updated_at INTEGER NOT NULL`
  - Add a `post_sources` table linking Posts to non-Channel external Sources and enforcing strict per-Source deduplication:
    - `post_hash TEXT NOT NULL REFERENCES posts(hash) ON DELETE CASCADE`
    - `source_key TEXT NOT NULL REFERENCES sources(source_key) ON DELETE CASCADE`
    - `external_id TEXT NOT NULL`
    - `first_seen_at INTEGER NOT NULL`
    - `PRIMARY KEY (source_key, external_id)`
    - Secondary index on `(post_hash)` so Review UI queries join cheaply.
  - Keep `post_channels` intact for WhatsApp Channels so existing queries, history, and WhatsApp cursors do not churn. Unified Source lookup joins both `post_channels` (joined to `channels`) and `post_sources` (joined to `sources`).
  - Note on `posts.hash` for external Posts: compute `post_hash` from the normalized `content` as usual; if an exact hash collision already exists in `posts` (whether from WhatsApp or another external Source), attach the `post_sources` link pointing to that existing `post_hash` instead of failing on the primary key. Do **not** add canonical-URL matching or fuzzy matching between Wuzzuf and WhatsApp.
  - Note on `fetch_runs`: keep existing columns (`channels_total`, `channels_ok`, `channels_failed`, `new_posts`, `error`) intact for backwards compatibility and add nullable/defaulted per-Source summary columns (e.g., `sources_total`, `sources_ok`, `sources_failed`, `sources_json` recording per-Source counts/errors).
- **Wuzzuf Source module (plain HTTP, domain-agnostic, fail-clean):**
  - **Primary verified endpoint:** `GET https://wuzzuf.net/api/job?page[limit]=<N>&page[offset]=<M>&sort=-postedAt` (JSON:API, verified live `2026-12-21` returning active listings posted ~1 minute earlier in reverse chronological order). Do **not** use `/feeds/all-jobs.xml` (frozen/stale at `2026-12-03`, `14.9 MB`), do **not** use `include=company` (timed out in live testing), do **not** scrape Emotion CSS HTML, and do **not** need `sitemap-job-1.xml` for normal polling.
  - Send polite descriptive headers (`User-Agent`, `Accept-Encoding: gzip`, `Accept: application/vnd.api+json`, `Referer: https://wuzzuf.net/`) with an explicit HTTP timeout (e.g., `20s`).
  - **Pagination, watermark & safety caps:** Walk newest-first pages up to a hard `MAX_PAGES` safety cap (e.g., `10` pages per run) and stop early when `postedAt` is older than `sources.cursor` (with a 5-minute overlap window so same-second posts are never skipped) or when an entire page consists of already-seen External IDs or `max_new_per_run` is reached. First-ever run (empty cursor) stops at `max_new_per_run` / `MAX_PAGES` so it never walks the full `709,579`-job archive.
  - **Active filter & incremental skip:** Skip listings where `status != "active"`. Ask `Database` which candidate External IDs already exist in `post_sources` for `source_key = 'wuzzuf'` and skip them immediately in memory.
  - **Deterministic pre-filtering:** Apply any configured `sources.wuzzuf` pre-filters (`countries`, `cities`, `work_modes`, `career_levels`, `work_types`, `work_roles`, `max_experience_years`) to unseen listings **before** looking up company names or inserting into `posts`. Pre-filtered jobs are not inserted into `posts` (zero DB clutter, zero AI tokens burned). Advance `sources.cursor` to the newest fetched `postedAt` **only after the sweep finishes cleanly** (do **not** advance the cursor past unprocessed items if aborted by an error or truncated early by `max_new_per_run` / `MAX_PAGES`). Editing pre-filters applies to newly published jobs going forward; clear the cursor manually if re-scanning older listings is desired.
  - **Company resolution:** Resolve `relationships.company.data.id` via `GET https://wuzzuf.net/api/company/{id}` **only** for unseen jobs that pass pre-filters and have `hideCompany = false`. Cache company names in memory per run so multiple jobs from the same employer cost one request. If `hideCompany = true`, leave `company` as `None`. If a single company lookup fails, fall back to `company = None` without dropping the job.
  - **Timezone handling:** Live-verified `postedAt` values (e.g., `"12/21/2026 21:55:35"`) are **Cairo local time** (`Africa/Cairo`), not UTC. Convert using `Africa/Cairo` timezone rules (be mindful of DST and Windows PyInstaller `tzdata` availability) into Unix epoch seconds.
  - **Content formatting & HTML cleanup:** Strip HTML tags and unescape HTML entities (`description`, `requirements`) into clean plain text so markup does not inflate token counts or break Keyword matching. Prepend a concise structured header (`Title`, `Company`, `Location`, `Work mode`, `Career level`, `Experience`, `Work type`, `Categories`, `Salary` when `hideSalary = false`) above the description and requirements inside `content`, so both Keyword mode and AI mode see every field automatically without a separate Classifier.
  - **Canonical URL:** Construct `https://wuzzuf.net/jobs/p/{slug}` from the listing's `slug` (fallback to `uri` only if valid HTTP/HTTPS).
  - **Anti-bot / compliance handling:** On HTTP `403`, `429`, challenge HTML, timeout, or unexpected JSON shape, raise a clean Source error naming Wuzzuf and the status/reason — never retry with stealth headers, proxies, browsers, or challenge solvers.
  - **Domain-agnostic:** When pre-filters are empty, every job category (`workRoles`) is collected; never hardcode software/programming filters in the adapter.
  - **Windowless-safe:** Pure Python stdlib HTTP — never spawns subprocesses that could flash a console under `jsw.exe`.
- **Fetch orchestration & Source locking:**
  - Generalize `run_fetch` to accept an optional `source: str | None = None` filter (`whatsapp`, `wuzzuf`, or `None` for all enabled Sources) and injectable Source runners for tests.
  - Validate `--source` against known Source names; raise a clear user-facing error for unknown names.
  - Acquire `fetch.lock` around the entire run as today.
  - Only import/initialize `WhatsAppSession` and acquire `whatsapp.lock` when the WhatsApp Source is selected **and** has enabled Channels. Release `whatsapp.lock` before returning so Classification never holds it.
  - Isolate errors per Source: if Wuzzuf fails, record `last_error` on `sources`, collect the error message in `FetchResult`, and still run WhatsApp (and vice versa). Record `fetch_runs` status as `error` only when all attempted Sources failed (or surface partial errors cleanly in `error` / `sources_json` and CLI output when one Source succeeded and another failed — wait: prefer keeping `status = 'ok'` with non-empty `error` summary on partial success, or matching existing per-Channel semantics in `fetch.py` where `channels_failed > 0` is reported alongside `channels_ok`).
  - Existing `js fetch` exit code behavior and `on_fetch` classification trigger continue unchanged after `fetch.lock` and `whatsapp.lock` are released.
- **CLI surface:**
  - `js fetch [--source NAME]`: accepts optional `--source` (`whatsapp` | `wuzzuf`). Prints clear per-Source lines (`[wuzzuf] X new, Y skipped (seen), Z fetched`).
  - Minimal Source management: add `js sources` (list known external Sources with enabled status, last fetch, last error, and allow toggling `wuzzuf` enabled/disabled in `config.json`) — keep `js channels` strictly for WhatsApp Channels so existing muscle memory does not break.
  - `js status`: show enabled external Sources (name, enabled/disabled, last fetch, last error) alongside WhatsApp Channels.
  - `js config show`: include non-secret `sources` values.
  - Never add separate OS schedules; `js schedule` continues running `js fetch` (via `jsw.exe` on Windows bundle, `pythonw.exe` on source installs).
- **Review Web UI (minimal extension):**
  - Extend the Posts JSON payload returned by the existing web API with optional nullable metadata (`title`, `company`, `url`, `location`, `work_mode`, `published_at`, `expires_at`, `salary`) and unified `sources` list (combining Channel names and external Source names).
  - In the card UI: when `title`/`company`/`location`/`work_mode`/`salary`/`published_at` are present, render a compact metadata header above `content`, and when `url` is present and starts with `http://` or `https://`, render an external `Open listing` link (`rel="noopener noreferrer"`, `target="_blank"`). Build every DOM node with `textContent` (never `innerHTML`) so untrusted listing text cannot inject markup or scripts.
  - WhatsApp Posts (where all optional fields are `NULL`) render identically to today.
  - Keep `Pending warning`, `Review` / undo, read-only `Rejected` and `Failed` tabs, and zero UI-triggered classification unchanged.
- **MCP & AI Classification compatibility:**
  - `js classify`, `js mcp` (`get_pending_posts`, `apply_classifications`), and thin CLI wrappers continue operating on `posts` and `classifications` unchanged — they read `content` (which already contains Wuzzuf's title/company/location/salary/description/requirements) and require zero changes to `ADR-0009`.

## Testing Decisions

Good tests verify **external behavior and contracts** (inputs, persisted DB state, returned results, HTTP/JSON responses, CLI output, DOM-safe rendering) without coupling to internal helper layout.

Proposed seams (reusing existing repo seams rather than introducing many new ones):

1. **Primary orchestration seam — `run_fetch` (matching existing `tests/test_fetch.py`):**
   - Inject both the existing `session_factory` fake for WhatsApp and a lightweight external Source runner / HTTP transport fake for Wuzzuf.
   - Verify: combined fetch runs both Sources; `--source wuzzuf` skips WhatsApp (`session_factory` never called, `whatsapp.lock` never created); `--source whatsapp` skips Wuzzuf; Wuzzuf failure does not abort WhatsApp and vice versa; disabled Wuzzuf is skipped; `fetch.lock` prevents overlapping runs; `fetch_runs` records per-Source counts and errors.
2. **Storage seam — `Database` (matching existing `tests/test_db.py`):**
   - Verify upgrading a real schema-v1 SQLite database to schema-v2 preserves every existing WhatsApp Channel, Post, `post_channels` row, Classification, Review mark, and run log.
   - Verify `existing_external_ids(source_key)` returns stored IDs cleanly.
   - Verify inserting a Wuzzuf Post stores nullable structured fields, links `post_sources(source_key, external_id)`, and re-inserting the same `(source_key, external_id)` with modified text does not create a duplicate or reset Classification.
   - Verify exact `post_hash` collision with an existing WhatsApp Post attaches a `post_sources` link without error or duplicate row, and no fuzzy/URL matching runs.
   - Verify `posts_for_tab` returns unified `sources` (WhatsApp Channel + external Source) and optional metadata fields, with `NULL`s for WhatsApp Posts.
3. **Wuzzuf adapter seam — HTTP transport injection (new focused test module, e.g., `tests/test_wuzzuf.py`):**
   - Use static saved fixture payloads (no live network calls in CI/pytest) for `GET /api/job?sort=-postedAt` JSON:API pages and `GET /api/company/{id}` responses.
   - Verify: `status != "active"` listings are skipped; already-seen IDs and pre-watermark pages stop pagination early; `MAX_PAGES` and `max_new_per_run` cap a first run; pre-filters (`countries`, `cities`, `work_modes`, `career_levels`, `work_types`, `work_roles`, `max_experience_years`) drop non-matching jobs **before** company lookup or insertion; `hideCompany: true` leaves `company = None`; company lookups are cached per run; `hideSalary: true` leaves `salary = None`; `postedAt` parses as `Africa/Cairo` time; HTML tags/entities are cleanly stripped into `content` with structured header fields prepended; HTTP `403` / `429` / timeout / challenge HTML / malformed JSON raises a clean Source error without bypass retries; empty pre-filters collect both tech and non-tech roles.
4. **Thin surface checks (matching existing `test_config.py`, `test_cli.py`, `test_web.py`):**
   - Legacy `config.json` without `sources` loads with `sources.wuzzuf.enabled = False` and empty pre-filters; invalid `sources` or bad pre-filter types raise `ConfigError`.
   - `js fetch --source invalid` exits non-zero with a clear message; `js sources` toggles Wuzzuf cleanly; `js status` displays Wuzzuf state without error.
   - Web UI JSON includes optional metadata and unified `sources`; HTML safely rejects non-`http(s)` URLs (e.g., `javascript:`) and escapes untrusted text.

## Out of Scope

- **Telegram public channels (`t.me/s/...`)**: Deferred post-v1 (high duplication with already-followed WhatsApp mirrors such as `@bkk9a` and `@banking_jops_internships`, though curated non-mirrored channels like `@tawzeefy` can be added later as an opt-in Source adapter).
- **ATS watchlists (`Workable`, `Greenhouse`, `Lever`, `Ashby`, `SmartRecruiters`)**: Deferred post-v1 (when reopened, prioritize `Workable` first based on real Egypt DB evidence: `30` mentions vs `0` for Greenhouse/Lever/Ashby).
- **Global remote boards (`Himalayas`, `Jobicy`, `WWR RSS`, `Arbeitnow`, `RemoteOK`, `Remotive`, `HN Who is hiring`)**: Deferred post-v1 while priority is Egypt-only.
- **Third-party aggregators (`JSearch`, `SerpApi`, `Fantastic.jobs`, `Monid`, `Jooble Egypt`)**: Deferred post-v1.
- **Direct LinkedIn scraping (`jobs-guest`/`JobSpy`, Voyager/cookies, headless browsers), `Working Nomads`, `Adzuna`, `Bayt`/`Forasna`/`Naukrigulf`/`Tanqeeb`, and headless `Careerjet`**: Rejected.
- **Cross-platform fuzzy or canonical-URL deduplication between Wuzzuf and WhatsApp**: Explicitly excluded (`0.5%` overlap in real data; not worth complexity).
- **Wuzzuf `/feeds/all-jobs.xml` and Emotion CSS HTML scraping**: Excluded (feed is stale/frozen; HTML classes churn).
- **Anti-bot/Cloudflare/CAPTCHA bypass or proxy rotation**: Explicitly prohibited.
- **Changes to `jsw.exe` Windows windowless scheduling, local agent AI presets, OS `keyring` `Secrets`, or `js mcp`**: Already implemented in prior commits (`bcf17f9`, `6733169`, `a21cf15`).

## Further Notes

- **Pre-coding Wuzzuf API check status (resolved `2026-12-21`):** Confirmed live that `GET /api/job?page[limit]=N&page[offset]=M&sort=-postedAt` returns newest active listings in JSON:API format with full structured fields (`location`, `workplaceArrangement`, `careerLevel`, `workExperienceYears`, `workTypes`, fixed EN/AR `workRoles`, `salary`, `hideSalary`, `hideCompany`, `description`, `requirements`, `slug`, `status`). Confirmed `GET /api/company/{id}` resolves company names cleanly, while `include=company` timed out and must not be used. Confirmed `postedAt` is `Africa/Cairo` local time. Still verify during implementation: (a) bundling `tzdata` on Windows PyInstaller if `ZoneInfo("Africa/Cairo")` requires it, (b) exact `expireAt` format and whether `filter[...]` accepts any server-side shortcut (not required since `sort=-postedAt` + client-side pre-filtering already avoids wasted calls), and (c) collecting the canonical list of `workRoles` names for CLI help/docs if desired (note: `/api/work-role`, `/api/work-roles`, `/api/category`, `/api/job-categories` returned `404`; `/api/country` returned `200` with `164` countries).
- **Safe upgrade check against real data (verified on a scratch copy, 2026-12-21):** Read-only online backup of the real `5.18 MB` instance (`C:\Users\ahmed\Desktop\JobScraper\.jobscraper\data.db`, `user_version = 1`) migrated cleanly to `user_version = 2` in **`16.0 ms`** (idempotent on second run, `PRAGMA integrity_check = ok`, `PRAGMA foreign_key_check = []`). Users do **not** need to delete their DB — replacing the app binaries (`js.exe`, `jsw.exe`, `_internal/`) while keeping `.jobscraper/` intact upgrades in place, preserving all `13` Channels, `2,850` Posts, `2,898` `post_channels`, `2,850` Classifications (`363` Matched / `2,487` Rejected), `48` Reviewed Posts, `78` Fetch runs, and `67` Classify runs (with all new columns `NULL` on existing WhatsApp Posts). Still take a backup before upgrading the live DB.
- **Note on Wuzzuf default pre-filter recommendation:** Real `config.json` uses `filter.mode = "keywords"` with no country filter in `ai_prompt`, and `~3.2%` of active jobs in Wuzzuf's Egypt sitemap are non-Egypt (`50` Saudi Arabia, `28` US, `25` UAE, etc.). Pre-filters default to empty (`[]`) in code for domain-agnostic behavior, and users focused on Egypt should set `"countries": ["EG"]` in `sources.wuzzuf`.
- **Remaining minor open gap before splitting into tickets:** Decide whether `js sources` should print a helper tip showing example `work_roles` / `career_levels` values observed in fetched Wuzzuf listings so users do not have to guess exact spelling when editing `config.json`.
- **Remaining open items from the Wayfinder map unrelated to Wuzzuf:** Live CLI smoke tests for `codex`/`agy`/`opencode` (note `a21cf15` already aligned `agy 1.6` and `opencode v2` flags) and tuning AI prompt-injection truncation defaults remain separate follow-up tasks if desired.
- **Reference docs:**
  - [Wayfinder map](map.md)
  - [Wuzzuf research & live probe](research/wuzzuf-access.md)
  - [LinkedIn research (incl. Monid)](research/linkedin-access.md)
  - [Public job APIs research](research/public-job-apis.md)
  - [Ticket 08 — source selection](issues/08-grill-job-source-selection-and-risk.md)
  - [Ticket 09 — domain model](issues/09-grill-unified-source-domain-model.md)
  - Updated `GLOSSARY.md` and `docs/adr/0001`, `0005`, `0008`.
