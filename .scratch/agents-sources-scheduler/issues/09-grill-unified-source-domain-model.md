# Generalize domain model and glossary for multi-source jobs

Type: grilling
Status: resolved
Blocked by: 08

## Question

How should `GLOSSARY.md` and the unified single-pipeline domain model evolve to represent both WhatsApp Channels and the external job sources chosen in [Select v1 job sources and risk boundaries](08-grill-job-source-selection-and-risk.md) inside one `js fetch` command, one native OS schedule, and one Review UI?

Resolve:

1. Canonical vocabulary updates in `GLOSSARY.md` (currently `Channel` = WhatsApp newsletter, `Source` = a Channel carrying a Post, `Post` = WhatsApp text/caption, `First seen` = fetch time, `Post hash` = normalized-text SHA-256, `Fetch` = WhatsApp-only fetch).
2. What optional structured metadata a collected item carries (e.g., title, company, URL, location, remote flag, published timestamp, external ID) and how existing WhatsApp Posts fit with nullable fields.
3. Deduplication identity when the same job appears both in a WhatsApp Channel and on Wuzzuf/LinkedIn/a public board (and across re-fetches of the same board listing).
4. Per-source enable/disable, error isolation, optional `js fetch --source ...`, and whether source search configurations live in `config.json` (respecting `ADR-0007`) vs SQLite tables.
5. Which ADR updates/additions are needed (`ADR-0001`, `ADR-0005`, `ADR-0008`).

## Answer

*Resolved 2026-12-21 via grilling and domain modeling (no production code modified).*

### 1. Canonical Vocabulary (`GLOSSARY.md` updated)

- Keep **`Post`** as the single unified unit stored, classified, and reviewed (both WhatsApp items and external job listings such as Wuzzuf).
- Keep **`Channel`** strictly for WhatsApp newsletters.
- Generalize **`Source`** to mean any enabled origin in which a Post was seen (a WhatsApp Channel or an external job source such as Wuzzuf). One Post can have several Sources.
- Generalize **`Fetch`** (`js fetch`) to read all enabled Sources (not WhatsApp only), while keeping **`Classify`** (`js classify`) completely source-agnostic.
- Keep **`First seen`** as the fetch time (always present) and add **`Published at`** as the optional original publication timestamp reported by an external Source.
- Add **`External ID`** (stable identifier assigned by an external Source, e.g., Wuzzuf job UUID/slug) and note that **`Post hash`** deduplicates identical text within WhatsApp Channels (and exact matches only).

### 2. Optional Structured Metadata on `Post`

Add nullable optional fields on a `Post` (existing WhatsApp Posts keep `NULL` values untouched):

- `title`
- `company`
- `url`
- `location`
- `work_mode` (remote / hybrid / onsite)
- `published_at`
- `expires_at`
- `salary`

`content` remains the full text read by the Filter, Classifier, and Review UI.

### 3. Deduplication Identity (Simplified — No Cross-Platform Wuzzuf ↔ WhatsApp Matching)

- **Within an external Source (e.g., Wuzzuf):** Deduplicate strictly by **`(source_key, external_id)`**. Already-seen IDs are skipped in memory before detail fetching or classification, so re-fetches never duplicate or re-classify jobs even if text/formatting shifts slightly.
- **Within WhatsApp Channels:** Existing normalized **`Post hash`** (SHA-256) deduplication across Channels stays unchanged (`ADR-0001`).
- **Between Wuzzuf and WhatsApp:** **Do not add cross-source fuzzy or canonical-URL deduplication.** Real DB analysis (`2,850` posts) showed only `14` Wuzzuf links (`0.5%`), so the extra complexity is not warranted. Exact identical normalized text hashes may still naturally link as multiple Sources with zero added machinery.

### 4. Configuration vs Operational State & Error Isolation

- **`config.json`** (per `ADR-0007`): holds non-secret Source enable/disable flags and user search settings (e.g., `sources.wuzzuf.enabled`, optional search filters/limits).
- **SQLite (`data.db`)**: holds Source operational state and collected data only (last fetch time, last error, watermarks/cursors, external IDs, `post_sources` links).
- **Single `js fetch` command:** runs all enabled Sources with **isolated per-source error handling** (a Wuzzuf failure never blocks WhatsApp, and vice versa), plus optional `js fetch --source <name>` to run one Source on demand.

### 5. ADR Updates Applied

- [`docs/adr/0001-keep-every-source-channel.md`](../../../docs/adr/0001-keep-every-source-channel.md) — generalized to keep every Source for a Post, adding `(source_key, external_id)` for external Sources and explicitly skipping Wuzzuf ↔ WhatsApp fuzzy/URL dedup.
- [`docs/adr/0005-fetch-only-neonize.md`](../../../docs/adr/0005-fetch-only-neonize.md) — scoped `neonize==0.5.2` to the WhatsApp Source only; `js fetch` skips loading `neonize` when fetching only non-WhatsApp Sources.
- [`docs/adr/0008-separate-fetch-and-classify.md`](../../../docs/adr/0008-separate-fetch-and-classify.md) — generalized `js fetch` to all enabled Sources with isolated per-source errors and optional `--source`; `js classify` remains source-agnostic.
