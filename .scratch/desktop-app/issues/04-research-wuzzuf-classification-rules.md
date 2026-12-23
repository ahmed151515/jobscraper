# Research Wuzzuf pre-filters vs per-source classification rules

Type: research
Status: resolved
Blocked by: none

## Question

Does Wuzzuf's existing pre-filter pipeline (`src/jobscraper/wuzzuf.py`, `src/jobscraper/config.py`, `src/jobscraper/fetch.py`, `docs/wuzzuf-prefilters.md`, `src/jobscraper/classify.py`) already eliminate the need for per-source classification rules (like the mockup's "Classify WhatsApp posts" / "Classify Wuzzuf posts or auto-accept structured query matches"), or is there a genuine gap that justifies adding per-source rules in v1?

Report:
- Exactly what Wuzzuf pre-filters filter today, and **when** they run (before company lookup, DB insert, and classification).
- What Wuzzuf posts look like when stored in `posts` (which fields are structured vs full text `content`, and what `classify.py` actually passes to the AI/keyword classifier today!).
- Any real blind spot (for example, does `classify.py` drop structured fields like `title`/`company`/`location`/`salary` when building the AI prompt, or does Wuzzuf return broad/irrelevant jobs even after pre-filters?).
- Clear options and recommendation for v1: (A) keep unified classification pipeline and ensure structured fields are included if missing, (B) add per-source auto-accept toggle, or (C) add per-source prompt/rules.

## Answer

**Recommendation for Desktop v1: Option A — keep the unified classification pipeline.**

### Key verified facts
- **Wuzzuf pre-filters** (`countries`, `cities`, `work_modes`, `career_levels`, `work_types`, `work_roles`, `max_experience_years`) run inside `fetch_wuzzuf()` (`src/jobscraper/wuzzuf.py:708-710`) **before** company lookup, DB insertion, and classification. Dimensions combine with AND; entries within a list combine with OR. Missing fields drop the listing except `max_experience_years` (passes when `workExperienceYears.min` is absent).
- **Wuzzuf `posts.content` already includes all 9 structured fields** (`Title`, `Company`, `Location`, `Work mode`, `Career level`, `Experience`, `Work type`, `Categories`, `Salary`) prepended before description and `Requirements:` (`wuzzuf.py:538-571`). So both `filtering.py` and `ai.py` already see them — even though `db.pending_posts()` selects only `hash`, `content`, `first_seen_at`, `status`, `attempts`.
- **Why NOT `auto_accept` (Option B):** Wuzzuf pre-filters have no title/stack/negative-term gating, so even tight filters let through unrelated roles (QA, SAP, WordPress, mobile, DevOps). Also `classifications.mode` has `CHECK (mode IN ('keywords', 'ai'))` (`001_initial.sql:35`).
- **Why NOT per-source AI prompt (Option C) in v1:** adds config/UI/fingerprint complexity with little gain when both sources already feed unified `content`.

### Real gaps uncovered (feed into v1 Desktop & small backend fixes)
1. **AI truncation bug (`ai.py:15, 127`):** `POST_TRUNCATE_CHARS = 1500` can silently cut off Wuzzuf's `Requirements:` section after the header block and description. Fix: raise budget or prioritize `Title`/`Requirements` within the limit.
2. **Cursor advances past pre-filtered jobs (`wuzzuf.py:691-697`):** widening pre-filters won't re-scan skipped recent jobs unless `sources.cursor` is cleared. Expose a **Re-scan recent jobs** button on the Wuzzuf config screen.
3. **Stale prompt wording (`ai.py`):** `SYSTEM_INSTRUCTION` still says `"Channel posts"` instead of `"job posts"`.
4. **No cross-source dedup between WhatsApp and Wuzzuf:** exact `post_hash` on `content` won't collide because Wuzzuf prepends structured headers.
5. **Minor metadata gaps:** `experience` has no DB column; `db.observed_source_values()` omits `countries`, guesses `cities` via `parts[-2]`, and returns raw `work_type` labels instead of normalized tokens.
6. **Silent company-lookup failures (`wuzzuf.py:603-607`)** cache `None` for the run.
