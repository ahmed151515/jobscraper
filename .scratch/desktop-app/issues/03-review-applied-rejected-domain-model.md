# Review, Applied, and Human Reject domain model

Type: grilling
Status: resolved
Blocked by: none

## Question

How should we evolve the domain model (`GLOSSARY.md`), SQLite schema (v2 → v3), and backend APIs to support the user's real-world review workflow without corrupting AI classification state?

Concrete points to decide:
1. **Human decision states on a `Matched` Post**:
   - Today `posts.reviewed_at` is a binary timestamp (`Unreviewed` vs `Reviewed`).
   - From real usage, the user wants: **Applied** ("قدمت عليها") and **Human Reject / Dismiss** ("مش مناسبة / خلصت / مكررة") + **Undo** back to `Unreviewed`.
   - Confirm keeping human decision **separate** from `classifications.status` (`pending`, `matched`, `rejected`, `failed`), e.g., `posts.reviewed_at` + `posts.review_outcome` (`applied` | `dismissed`) — and confirm exact canonical Glossary terms!
2. **Manual Re-classify (single Post)**:
   - Should the user be able to re-classify a single Post (including from `Failed`, `Rejected`, or `Matched`) without losing its human `review_outcome` unless explicitly reset?
3. **Observability columns missing in DB**:
   - `classifications` stores `model` but not `ai_backend` (`api`/`claude`/`codex`/`opencode`/`agy`), so cards cannot accurately badge which CLI preset classified them.
   - `classify_runs` has no `backend`/`model` columns (mockup table displays `Agent`).
   - Confirm adding those columns in migration `003` (nullable for old rows).
4. **Search & filtering in `db.list_posts()`**:
   - Define v1 query filters needed by the Desktop Workspace: text search (title/company/content, Arabic + English), Source filter (`whatsapp` channel or `wuzzuf`), work mode / location, date range, and pagination size.
5. **CLI parity**:
   - Which new queries/actions should also be exposed as CLI flags/subcommands (e.g. `js status`, `js posts`)?

## Answer

- **Human Review states (strictly separate from AI Classification):**
  - Keep `classifications.status` (`pending`, `matched`, `rejected`, `failed`) untouched by human actions.
  - Add `posts.review_outcome` (`applied` | `dismissed` | `NULL`) alongside `posts.reviewed_at` in schema migration `003`:
    - `NULL` → **Unreviewed** (default for newly `matched` Posts)
    - `applied` → **Applied** ("تم التقديم")
    - `dismissed` → **Dismissed** ("مستبعدة بواسطتك" — unsuitable, expired, or duplicate)
    - **Undo** resets both `reviewed_at = NULL` and `review_outcome = NULL` back to **Unreviewed**.
  - **Migration rule for existing data:** any pre-v3 Post with `reviewed_at IS NOT NULL` is migrated to `review_outcome = 'applied'`.
- **Single-post `Re-classify` DROPPED for v1:**
  - User rightly challenged why re-running AI is needed on a `Matched`/`Rejected` Post when the human already makes the `Applied` / `Dismissed` decision directly.
  - `Re-classify` is removed from `Matched` and `Rejected` views.
  - `Failed` Posts are already retried by `Classify Pending` (`status IN ('pending', 'failed')`); optionally show a **Retry** button on `Failed` Posts only.
- **Observability columns (migration `003`):**
  - Add nullable `ai_backend TEXT` column to `classifications` (so cards accurately badge `api`, `claude`, `codex`, `opencode`, `agy`).
  - Add nullable `backend TEXT` and `model TEXT` columns to `classify_runs` (so Runs table displays the actual agent/backend used).
- **Workspace search & filters (`db.list_posts()`):**
  - Text search across `title`, `company`, `location`, and `content` (Arabic + English).
  - Source filter (`all`, `wuzzuf`, `whatsapp`, or specific Channel JID).
  - Work mode filter (`on_site`, `hybrid`, `remote`).
  - Sort order (`first_seen_at DESC` default, or `published_at DESC NULLS LAST`).
  - Pagination preserved for fast rendering at large DB sizes.
- **Follow-up during implementation:**
  - Update `GLOSSARY.md` (`Reviewed` → `Applied` / `Dismissed` / `Unreviewed`) and note the migration `003` contract alongside `db.py` tests.
  - Remove `Re-classify (R)` from the Desktop Workspace spec (Ticket `07`).
  - Also keep `posts.experience` as an optional follow-up if needed later (not required for v1).
