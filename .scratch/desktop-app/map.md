# Desktop App + Dual CLI/Desktop Build Map

Status: resolved
Effort: `desktop-app`

## Destination

Produce a complete, decision-locked specification in `.scratch/desktop-app/` covering:
1. Desktop UI architecture layered directly on top of the existing Python/CLI core (without replacing the CLI or duplicating business logic or scheduling).
2. A fully portable distribution layout where the CLI, Desktop UI, and `.jobscraper/` data directory travel together.
3. Domain, database schema, `config.json`, `GLOSSARY.md`, and ADR updates needed to support full Desktop control, Human Review decisions (`Applied` / `Rejected by human`), Search, Wuzzuf configuration, and Light/Dark/System theme.
4. A 4-target CI/CD workflow producing portable builds for CLI (Windows, Linux) and Desktop (Windows, Linux) on pushes to `main` and official releases on `v*` tags.
5. A corrected screen-by-screen UI spec fixing every conflict and gap found in `stitch_ai_job_triage_desktop/`.

## Notes

- **Domain & tracker conventions**: `GLOSSARY.md`, `docs/adr/`, `docs/agents/domain.md`, `docs/agents/issue-tracker.md`.
- **Standing preferences**:
  - Planning only — do not write implementation code until the map is resolved and handed off.
  - Keep **Arabic user-facing summaries** clean and pure RTL (avoid mixing English identifiers inline inside Arabic sentences; put technical names on separate bullets/code spans).
  - **CLI stays the core engine**: Desktop is a new UI layer over the same Python core, `.jobscraper/`, file locks, and native OS scheduler.
  - **Portability is a hard requirement**: downloaded folder should contain the app and its data (no forced OS-wide appdata directory as primary store).
  - **Theme**: support `System` (default), `Light`, and `Dark` modes.
- **Skills to consult per ticket**: `grilling` + `domain-modeling` for `grilling` tickets; `research` for `research` tickets; `prototype` for `prototype` tickets.

## Decisions so far

- **Planning first before implementation**: produce a locked spec and resolve gaps before coding (confirmed by user 2026-12-22).
- **CLI remains the engine; Desktop is a UI layer**: Desktop does not replace or alter CLI behavior; both share the same Python core, `.jobscraper/`, locks, and native OS scheduler (`ADR-0003` remains the scheduling foundation).
- **CI trigger policy for the 4 builds**: build all 4 portable targets (CLI Windows/Linux, Desktop Windows/Linux) and publish a GitHub Release on `push.tags: ["v*"]` only (user runs end-to-end tests locally before tagging).
- **Human decision separate from AI Classification**: separate human actions (`Applied` / human `Reject`) from AI/keyword `classifications.status` (`matched`, `rejected`, `failed`) so AI accuracy and undo remain clean (detailed schema/labels finalized in [Review, Applied, and Human Reject domain model](issues/03-review-applied-rejected-domain-model.md)).
- **Portable-by-default data location**: everything lives in the same portable folder downloaded by the user (edge cases finalized in [Portable folder layout, paths, keyring, and scheduler traps](issues/02-portable-layout-paths-and-keyring.md)).
- **Theme support**: include `Light` (warm, soft off-white palette — no harsh pure white glare), `Dark`, and `System` (default) modes across every screen.
- **Language**: English by default, with live toggle to full Arabic RTL (`Qt.LayoutDirection.RightToLeft` + LTR isolates for mixed English/salaries/dates/hashes).
- **Integrated custom titlebar**: frameless/custom-styled titlebar matching the active Dark/Light theme instead of the default mismatched OS caption bar.
- [Desktop shell and CLI-backend bridge](issues/01-desktop-shell-and-cli-bridge.md): `PySide6` (`PySide6-Essentials`) in-process over the existing Python core, Variant A split-pane, custom frameless titlebar, Warm Calm Light/Dark/System, English default with full Arabic RTL toggle; `js ui` stays read-only.
- [Portable folder layout, paths, keyring, and scheduler traps](issues/02-portable-layout-paths-and-keyring.md): frozen bundles resolve `.jobscraper/` next to `sys.executable`; Desktop archive bundles CLI+`jsw.exe`+Desktop sharing `_internal/`; keyring binds to a non-secret `instance_id` (survives folder moves on same PC, legacy fallback); auto-init on Desktop first launch; one-click Repair Schedule when path changes.
- [Review, Applied, and Human Reject domain model](issues/03-review-applied-rejected-domain-model.md): separate `posts.review_outcome` (`applied` | `dismissed` | `NULL`) with Undo (legacy `reviewed_at` migrates to `applied`); drop single-post `Re-classify` for v1 (`Failed` retries via `Classify Pending`/Retry); add `ai_backend` to `classifications` and `backend`/`model` to `classify_runs`; add search/source/work-mode/sort filters to `list_posts()`.
- [Live console, cancellation, and concurrent locks](issues/05-live-console-cancellation-and-locks.md): in-process `QThread` + optional `on_event` callbacks (CLI stdout unchanged); graceful `cancel_event` between pages/batches (+ terminate active CLI agent subprocess); non-blocking lock banner for `fetch.lock`/`classify.lock`/`whatsapp.lock`; Open Logs Folder + log tail viewer.
- [Four-target CI/CD workflow and portable releases](issues/06-four-target-ci-and-portable-releases.md): tag-only (`v*`) 4-target Python/PyInstaller release (lean CLI + shared-`_internal/` Desktop on Windows/Linux); offscreen smoke tests; archive leak guard; investigate bundling Linux `libmagic.so.1` + `magic.mgc` to eliminate `apt install libmagic1`.
- **No truncation in AI classification**: send full `criteria` prompt (already untruncated) and remove `POST_TRUNCATE_CHARS = 1500` in `src/jobscraper/ai.py` so the full job post text is always sent (handle small context windows by lowering `ai.batch_size`, never by clipping text).
- **Per-source deduplication only**: WhatsApp Channels deduplicate across Channels via `post_hash`, Wuzzuf deduplicates within Wuzzuf via `(source_key, external_id)`; overlap between WhatsApp and Wuzzuf is intentionally accepted.
- **User-selectable data folder defaulting to portable folder**: Desktop lets the user pick a data folder, defaulting to `.jobscraper/` next to the executable / CLI binary.
- [Research Wuzzuf pre-filters vs per-source classification rules](issues/04-research-wuzzuf-classification-rules.md): keep unified classification pipeline for v1 (Wuzzuf pre-filters are too broad to auto-accept); add a Wuzzuf re-scan / re-filter button (clearing `sources.cursor`) and remove the 1500-char post truncation.
- [Corrected Desktop UI spec, missing screens, and Light/Dark/System theme](issues/07-desktop-ui-spec-and-theme-fixes.md): full 9-view interactive `PySide6` prototype covering Workspace, WhatsApp Channels + QR modal, Wuzzuf (7 pre-filters + Re-scan), OS Schedule (+ Repair), Agents & Filter Studio, Runs & Live Console, Settings/MCP/Backups, Onboarding Wizard, and Busy/Lock banner — English default with full Arabic RTL toggle, Warm Calm Light/Dark/System, zero notifications.

## Not yet specified

*(All initial map tickets are resolved. Ready to hand off to implementation spec / phased build.)*

## Out of scope

- **Desktop notifications**: explicitly ruled out by user (2026-12-22).
- **Minimize-to-tray / background tray daemon**: `✕` exits the Desktop app completely (confirmed by user 2026-12-22).
- **Dry-run filter preview (`Test on 5 Pending`)**: deferred beyond v1.
- **Automatic email/phone extraction** from job posts: explicitly ruled out by user (2026-12-22).
- **Exclude keywords / hybrid Keyword+AI pre-filter**: ruled out / not required for this effort (user 2026-12-22).
- **Replacing CLI or changing CLI scheduling semantics**: CLI remains standalone and authoritative for scheduling (`ADR-0003`).
- **4-target CI builds on every feature branch push**: only `v*` tags trigger full 4-target packaging.
- **Persistent live WhatsApp listener / heartbeat**: contradicts fetch-only `ADR-0005` and increases account restriction risk.
- **Dynamic arbitrary Source plugins (`+ Add Source`)**: currently only `whatsapp` and `wuzzuf` exist; adding new scrapers is a separate effort.
- **Cross-source deduplication (WhatsApp ↔ Wuzzuf)**: explicitly accepted by user (2026-12-22); dedup stays scoped within each source.
- **Single-post `Re-classify` on Matched/Rejected posts**: dropped for v1 (user makes Applied/Dismissed decision directly).
