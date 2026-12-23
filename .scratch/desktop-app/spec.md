# Spec: Portable PySide6 Desktop App & Four-Target Release Builds

Status: ready-for-agent

## Problem Statement

Job Scraper currently ships only as a command-line tool (`js` / `jsw.exe`) paired with a minimal, read-only browser review page. Users who want to manage their job search comfortably without living in a terminal face several concrete gaps:

1. **Fragmented daily workflow:** linking WhatsApp via QR, toggling followed Channels, configuring Wuzzuf's seven structured pre-filters, editing Filter criteria and AI backends, running `Fetch` and `Classify`, managing the native OS `Schedule`, inspecting run errors/logs, and reviewing Matched Posts all require separate CLI commands.
2. **Incomplete human Review workflow:** Matched Posts only offer a single binary `Reviewed` action. In real use, users need to distinguish **Applied** from **Dismissed** (unsuitable, expired, or duplicate) with Undo, while keeping AI/keyword `Classification` state untouched.
3. **Hard portability traps:** launching a frozen bundle via a Desktop shortcut or Start Menu uses the process working directory instead of the portable folder, and the OS keyring entry hashes the resolved absolute folder path — so copying/moving the portable `.jobscraper/` folder to a new location on the same PC disconnects the saved API key and breaks the installed OS `Schedule`.
4. **Silent AI Post truncation:** `Classify` currently clips every Post body at 1,500 characters, silently dropping Wuzzuf's `Requirements:` section and hurting Classification accuracy even though the user's own Filter prompt is sent in full.
5. **Missing observability and discoverability:** `classifications` does not store which `AI backend` produced a decision, `classify_runs` does not store `backend` or `model`, there is no text/source/work-mode search in the review listing, and `Fetch` / `Classify` lack structured live progress events and graceful cancellation.
6. **Desktop-only gaps:** there are no Desktop release archives alongside the CLI releases, no integrated cross-platform Dark / Warm Light / System theme, and no full Arabic RTL interface option.

## Solution

Add a **portable `PySide6` Desktop Application** layered directly in-process on top of the existing Python/CLI core — keeping the CLI standalone, authoritative for native OS scheduling, and sharing the exact same `.jobscraper/` data directory, SQLite database, `config.json`, `Secrets`, and `FileLock`s:

- **One engine, two frontends:** Desktop invokes core modules directly in-process via background worker threads (`QThread`) with zero HTTP sidecar, zero Rust/Node toolchain, and zero port conflicts. `js ui` remains the lightweight read-only browser fallback.
- **Fully portable by default:** frozen bundles resolve `.jobscraper/` beside the executable (never `cwd`). Desktop auto-initializes a missing `.jobscraper/` on first launch, binds OS keyring `Secrets` to a non-secret `instance_id` inside `.jobscraper/` (surviving moves/copy-paste upgrades on the same PC), and offers one-click **Repair Schedule** when the portable path changes.
- **Clean, responsive, theme-aware UI:** Variant A split-pane workspace with a custom frameless integrated titlebar, opening maximized by default (restoring to `1180×720`, shrinking cleanly down to `640×360`), `System` (default) / `Dark` / Warm Calm `Light` themes, and `English` (default) with live toggle to full `Arabic RTL` — with Theme and Language controls placed exclusively inside Settings. Clicking close (`✕`) exits the application completely (no tray daemon, no desktop notifications).
- **Rich Review & Wuzzuf controls:** separate human `Review` outcomes (`Unreviewed`, `Applied`, `Dismissed` + Undo), search/source/work-mode/sort/pagination, full untruncated Post and prompt AI classification, Wuzzuf's seven pre-filters rendered as real searchable multi-select dropdowns (plus **Re-scan Recent Jobs**), WhatsApp fetch-only Channel management with live QR modal, Agents & Filter Studio with honest isolation badges, Runs & Live Console with graceful cancellation, and Settings covering Backups, Diagnostics, `js mcp` snippet, and First-run Onboarding.
- **Four portable release builds on version tags (`v*`):** lean CLI archives (Windows, Linux) and shared-runtime Desktop archives (Windows, Linux containing Desktop + CLI + `jsw.exe` on Windows sharing one `_internal/` directory), all built via Python + PyInstaller.

## User Stories

### Core Architecture & Portability
1. As a desktop user, I want the Desktop app to sit directly on top of the existing Python core, so that both Desktop and CLI operate on the exact same data, settings, and locks without duplicating logic.
2. As a CLI user, I want every existing `js` command, flag, output format, and `js schedule` behavior to keep working unchanged, so that adopting or ignoring the Desktop app never disrupts terminal workflows.
3. As a portable-app user, I want the frozen CLI and Desktop executables to resolve `.jobscraper/` next to the executable by default (even when launched from a Desktop shortcut, Start Menu, or another terminal working directory), so that my data never scatters into random folders.
4. As a power user, I want an explicit `--data-dir`, `JOBSCRAPER_DATA_DIR`, or Settings folder picker to override the default portable location, so that I can point Desktop at another existing `.jobscraper/` directory when needed.
5. As a first-time Desktop user, I want the app to automatically create `.jobscraper/`, `config.json`, and `data.db` on first launch and open the Onboarding Wizard, so that I never have to run `js init` manually.
6. As an upgrading user, I want to paste my existing `.jobscraper/` folder into a new release folder and have Desktop open it immediately (taking a rolling backup before any schema migration), so that upgrading never wipes my Posts, Channels, or WhatsApp session.
7. As a portable-app user moving my folder to a new path on the same PC, I want my saved AI API key in the OS credential store to keep working automatically without re-entering it or storing plain text on disk.
8. As a user moving my portable folder to a different PC, I want a clear message explaining that the API key lives in the OS credential store and must be re-entered on the new machine.
9. As a user who places the portable app inside a read-only directory, I want a clear warning prompting me to move the folder or choose a writable data directory rather than crashing silently.
10. As a user closing the Desktop window with `✕`, I want the app to exit completely (leaving the native OS `Schedule` unaffected), so that nothing lingers unexpectedly in the background or emits unwanted notifications.

### Window Chrome, Theme, Language & Responsiveness
11. As a desktop user, I want a custom frameless titlebar integrated into the active theme (with app logo, drag-to-move, double-click maximize/restore, edge/corner resizing, minimize, maximize/restore, and close buttons), so that no mismatched OS caption bar spoils the visual design.
12. As a desktop user, I want the app to launch maximized by default, restore to a comfortable `1180×720` window, and shrink gracefully all the way down to `640×360` with zero clipped text or buttons, so that it works equally well on large monitors, laptops, and narrow split-screen windows.
13. As a user on a narrow window (`< 860px`), I want the sidebar to collapse behind a menu button, metadata pills to wrap onto new lines, the Workspace list/detail split to stack vertically, and every settings/form page to scroll smoothly.
14. As a desktop user, I want `System` (default), `Dark`, and a calm, warm `Light` theme (no harsh pure-white glare), so that the app stays comfortable on my eyes across lighting conditions.
15. As a desktop user, I want English as the default UI language with a live option in Settings to switch the entire app (all screens, labels, dialogs, and layout direction) to Arabic RTL.
16. As a user reviewing mixed Arabic and English job Posts, I want embedded English terms, salaries, dates, times, hashes, and punctuation to render in the correct direction without scrambling or reversing, in both LTR and RTL UI modes.
17. As a desktop user, I want Theme and Language controls placed strictly inside Settings (never cluttering the main topbar), so that the topbar stays focused on search, filters, `Fetch`, and `Classify`.

### Workspace & Human Review Workflow
18. As a job seeker, I want a Variant A split-pane Workspace organized into `Unreviewed`, `Applied`, `Dismissed (You)`, `Rejected (AI)`, `Failed`, and `Pending` views with live counts, so that I can triage Matched Posts rapidly.
19. As a job seeker reviewing a `Matched` Post, I want separate **Applied** (`A`) and **Dismiss** (`X`) actions plus **Undo** (`U`), so that I can separate jobs I applied to from jobs I skipped/found expired or duplicate without corrupting AI `Classification` results.
20. As an upgrading user with legacy `Reviewed` Posts, I want them migrated automatically to `Applied`, so that my past review history is preserved cleanly.
21. As a user inspecting `Rejected (AI)` or `Failed` Posts, I want `Rejected` to stay read-only (no single-post `Re-classify` clutter) and `Failed` to display the exact error message with a `Retry` action.
22. As a user inspecting a `Matched` Wuzzuf Post, I want all structured fields displayed as wrapping pills (`Source`, `Location`, `Work mode`, `Career level`, `Work type`, `Salary`), plus `First seen`, `Published at`, `Expires at`, and **Open Wuzzuf** / **Copy Link** actions.
23. As a user with hundreds or thousands of stored Posts, I want live text search (Arabic + English across title, company, location, and content), `Source` filter (`All`, `Wuzzuf`, `WhatsApp`, or specific `Channel`), `Work mode` filter, `Sort` (`Newest seen` / `Newest published`), and pagination (`Newer` / `Older`).
24. As a user inspecting a classified Post, I want to see the actual `AI backend`, `Model`, `Filter version` (integer format `v1`, `v2`, ...), and classification `reason`.
25. As a keyboard-first user, I want shortcuts (`Ctrl+K` Search, `J`/`K` navigate, `A` Applied, `X` Dismiss, `U` Undo, `F11` toggle maximize/restore) that never fire while I am typing inside an input or prompt editor.
26. As a user inspecting an empty tab or unconfigured Filter, I want a friendly empty state with a direct action button to the relevant setup screen.

### Classification Accuracy & Unified Pipeline
27. As a user classifying long Wuzzuf listings, I want the **entire** Post text (including `Requirements:`) and my **entire** Filter prompt (even a full CV) sent to the AI backend with zero character truncation, so that critical qualifications are never clipped.
28. As a user receiving jobs from both WhatsApp and Wuzzuf, I want deduplication enforced within each Source (WhatsApp Channels deduplicate across Channels; Wuzzuf deduplicates within Wuzzuf), accepting overlap between WhatsApp and Wuzzuf.
29. As a user with both Sources enabled, I want one unified classification pipeline (Wuzzuf pre-filters act strictly as intake gating before company lookup, DB insert, and classification).

### Sources: WhatsApp Channels & Wuzzuf
30. As a WhatsApp user, I want the Channels view to state honestly that job Scraper is **fetch-only** (no live listener or fake heartbeat), display the secondary-number safety warning, and show each followed Channel's `Name`, `JID`, `Enabled` toggle, `Channel cursor`, Post count, and last fetch status/error.
31. As a WhatsApp user, I want to search followed Channels, enable/disable all at once, refresh followed Channels (`Sync`), and open a live QR link modal (using the existing QR callback with expiry timer and refresh button) — plus clear `Not linked` / `Logged out` recovery states.
32. As a Wuzzuf user, I want to configure `Enabled`, `max_new_per_run`, `page_size`, and floating-point `request_delay_seconds`, plus all seven structured pre-filters using **real searchable multi-select dropdowns with removable chips** driven by `wuzzuf_filter_options()` (`countries`, `cities`, strict `work_modes`, `career_levels`, `work_types`, `work_roles`, and a `No limit` toggle + integer spinner for `max_experience_years`).
33. As a Wuzzuf user who widens pre-filters, I want a **Re-scan Recent Jobs** button (with confirmation dialog) that clears Wuzzuf's cursor so skipped recent listings are evaluated again.

### Native OS Schedule
34. As a user configuring automatic background fetching, I want an OS Schedule tab showing the native Windows Task Scheduler or Linux `systemd --user` status, last run timestamp/exit code, next run, and interval.
35. As a user who changed `fetch.interval_minutes` without re-installing the task, I want an interval-mismatch warning with an **Install / Apply Interval** button.
36. As a user who moved the portable folder, I want a path-mismatch warning banner with a one-click **Repair Schedule** button to update the OS task/unit to the new location.
37. As a Linux or curious Windows user, I want a read-only copyable **View Cron / XML Plan** modal and a **Remove Schedule** button.

### Agents & Filter Studio
38. As a user editing my Filter, I want mutually exclusive `AI mode` and `Keyword mode` (include-only; no exclude keywords or hybrid pre-filter), showing only the active mode's editor while preserving the inactive mode's settings.
39. As a user configuring AI classification, I want global `ai.batch_size` (`1..50`) and `ai.timeout_seconds` (`5..600`), `classify.when` (`manual` recommended for CLI backends / `on_fetch`), clickable backend selection cards for `api`, `claude`, `codex`, `opencode`, and `agy` with honest isolation tier badges (`zero-tool`, `best-effort`, `no Windows OS sandbox`), a live `Model` picker, a `Browse…` button for custom `binary_path`, a `Test Connection` button, and a `Set / Clear Key` dialog showing OS keyring / `JOBSCRAPER_AI_API_KEY` status without ever exposing the secret.
40. As a user saving Filter changes, I want `Filter version` to bump automatically via `Filter fingerprint` only when the effective Filter actually changed.

### Runs, Live Console, Cancellation & Locks
41. As a user running `Fetch` or `Classify`, I want a live streaming console showing per-Channel fetch progress, Wuzzuf counts (`new`, `skipped_seen`, `filtered_out`), per-batch/per-Post classify outcomes, and errors — without changing CLI stdout output.
42. As a user reviewing history in **Runs & Console**, I want `Fetch runs` to display per-Source summaries and `Classify runs` to display the real `backend` and `model` used, with click-to-expand error details for failed runs.
43. As a user who starts a long run by mistake, I want a **Stop Run** button that cancels gracefully between pages/channels/batches (preserving SQLite consistency and Channel cursors) and cleanly terminates any active headless CLI agent subprocess.
44. As a user who opens Desktop while a scheduled fetch or CLI command holds `fetch.lock`, `classify.lock`, or `whatsapp.lock`, I want a clear non-blocking **Busy / Running in background** banner that disables conflicting triggers while allowing me to browse, search, and review Posts.
45. As a user troubleshooting scheduled runs, I want an **Open Logs Folder** button and a log tail viewer switching between `jobscraper.log` and `console-output.log`.

### Settings, Onboarding, Backups & Diagnostics
46. As a user configuring interactive coding agents, I want Settings to display a copyable `js mcp` JSON snippet and `SKILL.md` path/instructions.
47. As a user protecting local data, I want Settings to show the last rolling backup timestamp, **Backup Now** / **Restore…** actions, and a migration warning banner whenever a legacy plain-text `secrets.json` containing `ai_api_key` is detected.
48. As a user checking installation details, I want Diagnostics to show app version, bundle type, portable path status, and a keyboard shortcuts cheatsheet.
49. As a new user opening the app for the first time, I want a 3-step Onboarding Wizard (1. Portable folder auto-init check → 2. Enable Wuzzuf and/or link WhatsApp QR → 3. Choose initial Filter mode).

### Four-Target Portable Release Builds
50. As the maintainer pushing a version tag (`v*`), I want CI to build and publish all four portable archives to GitHub Releases: CLI Windows x64 (`.zip`), CLI Linux x64 (`.tar.gz`), Desktop Windows x64 (`.zip`), and Desktop Linux x64 (`.tar.gz`).
51. As a CLI-only user, I want the CLI archives to stay lean with zero Qt libraries included.
52. As a Desktop user, I want the Desktop archive to bundle Desktop, CLI, and (on Windows) `jsw.exe` sharing one `_internal/` directory so I only download one folder.
53. As a Linux user, I want CI to investigate bundling `libmagic.so.1` and its database (`magic.mgc`) into the Linux archives (verified on a clean machine) so I ideally do not have to install `libmagic1` manually.
54. As the maintainer, I want CI to fail the release if versions drift between tag and package metadata, if any archive fails headless smoke tests, or if any archive accidentally includes `.jobscraper/`, `*.db`, `secrets.json`, or `*.log`.

## Implementation Decisions

### 1. Desktop Shell & Architecture (amends ADR-0008)
- Use **`PySide6` (`PySide6-Essentials`, LGPL)** as an optional dependency group (`desktop` / `build-desktop`), calling existing `jobscraper` core modules directly in-process from `QThread` workers.
- No HTTP sidecar, no Rust/Node toolchain, no port allocation.
- Keep CLI commands standalone and keep `js ui` as the lightweight read-only browser fallback.
- Add `ADR-0010` (or amend `ADR-0008`) documenting that the Desktop UI triggers `Fetch`, `Classify`, config edits, QR linking, and `Schedule` operations directly over the same core functions and `FileLock`s, while `js ui` stays read-only.
- **Window lifecycle:** frameless custom titlebar using `Fusion` style, global root-only QSS (never inline `setStyleSheet()` on scroll-area inner widgets — a verified Qt 6 quirk that strips `#primaryBtn` backgrounds inside subtrees), edge/corner resize hit-testing plus `QSizeGrip`, `showMaximized()` on first launch, `1180×720` restored size, `640×360` minimum responsive layout (`☰` collapsible sidebar below `860px`, `FlowLayout` for wrapping pills/chips, `QScrollArea` on every page/tab, vertical Workspace splitter below `820px`). Close button (`✕`) exits completely.
- **UI polish constraints captured from prototype:**
  - Escape `&` as `&&` in Qt button labels.
  - Custom thin rounded `QScrollBar` rules (eliminating Windows Classic checkerboard scrollbars).
  - Explicit `QPalette` + `#detailInner` / `#pageInner` root QSS rules so OS Dark mode never bleeds into Warm Calm Light mode scroll viewports.
  - Bright custom SVG `▲`/`▼` arrows for dark-mode spinboxes and crisp chevron on combo boxes.
  - Store `theme` (`system` | `dark` | `light`) and `language` (`en` | `ar`) in a lightweight desktop preference section inside `config.json` (or separate desktop UI pref keys in `config.json`, keeping `ADR-0007` single-source-of-truth intact).

  Warm Calm Light & Linear Dark palette tokens (from validated prototype):
  ```python
  DARK_TOKENS  = {"bg": "#0b0e14", "sidebar": "#10141c", "surface": "#151a24", "surface_alt": "#1a2130", "border": "#252c3d", "ink": "#e6eaf2", "muted": "#8b95a8", "accent": "#6c72f5"}
  LIGHT_TOKENS = {"bg": "#eeede8", "sidebar": "#f4f3ee", "surface": "#f9f8f4", "surface_alt": "#e7e5de", "border": "#d6d3ca", "ink": "#2b2a27", "muted": "#6c6961", "accent": "#4c5c96"}
  ```

- **Localization & Bidi rules (from validated prototype):**
  - Full English and Arabic string catalogs covering every screen, form label, button, tooltip, status, and modal (no untranslated secondary screens).
  - Arabic mode sets `Qt.LayoutDirection.RightToLeft`, swaps sidebar/listPane border from `border-right` to `border-left`, and aligns nav buttons right.
  - Wrap salaries, dates, times, hashes, JIDs, and run-count strings in LTR isolate marks (`\u2066...\u2069`), isolate embedded Latin runs inside Arabic Post lines, anchor trailing Arabic punctuation with `\u200f`, and truncate card snippets at word boundaries with `…`.

### 2. Portability, Data Directory & Keyring `instance_id` (amends ADR-0007)
- **Data directory resolution order:**
  1. Explicit `--data-dir` / `JOBSCRAPER_DATA_DIR` (or user override persisted by Desktop if chosen outside the default).
  2. In **frozen bundles** (`getattr(sys, "frozen", False)`): `<executable_dir>/.jobscraper`.
  3. In **source installs**: keep `<cwd>/.jobscraper`.
- **Desktop auto-`init`:** create `.jobscraper/`, `config.json`, and `data.db` automatically on startup if absent; trigger the 3-step Onboarding Wizard only on fresh instances. Check directory writability up front and show a clear read-only error if unwritable.
- **Keyring `instance_id`:** store a non-secret random UUID (`instance_id`) inside `.jobscraper/` (e.g., `.jobscraper/instance_id` or `config.json` metadata). Use `jobscraper:<instance_id>` as the OS keyring service name instead of hashing the resolved absolute path. Provide a one-time read fallback/migration from the legacy path-hashed keyring entry so existing users keep their saved key. Keep `JOBSCRAPER_AI_API_KEY` as highest-precedence env override and keep **no silent plain-text fallback**.
- **Schedule path-mismatch detection:** expose structured schedule status data from the scheduler module (installed flag, executable path, data dir path, installed interval, config interval, last run time/result, next run, raw plan text) so Desktop can display both **interval mismatch** and **moved portable path mismatch** with a one-click **Repair Schedule** action.

### 3. Database Schema Migration `003` (v2 → v3)
```sql
ALTER TABLE posts ADD COLUMN review_outcome TEXT CHECK (review_outcome IN ('applied', 'dismissed'));
UPDATE posts SET review_outcome = 'applied' WHERE reviewed_at IS NOT NULL AND review_outcome IS NULL;

ALTER TABLE classifications ADD COLUMN ai_backend TEXT;
ALTER TABLE classify_runs ADD COLUMN backend TEXT;
ALTER TABLE classify_runs ADD COLUMN model TEXT;
```
- `review_post(digest, outcome)` accepts `'applied'`, `'dismissed'`, or `None` (Undo, clears both `reviewed_at` and `review_outcome`). Rejects non-`matched` Posts. Keep legacy boolean wrapper semantics compatible if called by `js ui` (`True` → `'applied'`, `False` → `None`).
- `db.update_classification(...)` records `ai_backend` alongside `model`; `db.start_classify_run(...)` / `finish_classify_run(...)` record `backend` and `model`.
- `db.list_posts(...)` gains optional `search: str | None`, `source: str | None` (`"wuzzuf"`, `"whatsapp"`, or Channel JID), `work_mode: str | None`, and `sort: str = "first_seen"` (`"first_seen"` | `"published"`). Queries stay parameterized against SQL injection.
- Add `db.list_fetch_runs(limit)` and `db.list_classify_runs(limit)` for Runs & Console history tables, plus `db.reset_source_cursor(source_key)` for Wuzzuf **Re-scan Recent Jobs**.
- Always take a rolling backup before migrating an existing v2 database to v3 on upgrade.
- Update `GLOSSARY.md` terms to reflect `Unreviewed`, `Applied`, and `Dismissed` human outcomes (keeping `Classification` strictly separate from `Review`).

### 4. Untruncated AI Classification & Unified Pipeline
- Remove `POST_TRUNCATE_CHARS = 1500` clipping from prompt building so the **entire** Post text (`content`) and the **entire** `criteria` prompt are always transmitted.
- Update `SYSTEM_INSTRUCTION` wording from `"Channel posts"` to `"job posts"`.
- Keep the unified classification pipeline across WhatsApp and Wuzzuf; keep per-source deduplication only (no cross-source WhatsApp ↔ Wuzzuf dedup).
- Small follow-up polish inside Wuzzuf config/observed values: ensure `db.observed_source_values()` returns normalized `work_type` tokens (matching `wuzzuf.py`), and keep `max_experience_years = None` distinct from `0` in both config validation and UI.

### 5. Structured Events, Graceful Cancellation & Lock Awareness
- Add optional `on_event: Callable[[dict[str, Any]], None] | None = None` and `cancel_event: threading.Event | None = None` parameters to `run_fetch()` and `run_classify()` (defaulting to `None` so CLI behavior and stdout remain unchanged):
  - Event payload shape: `{"kind": "fetch"|"classify", "phase": "start"|"source"|"channel"|"batch"|"post"|"error"|"cancelled"|"done", "message": str, "data": dict}`.
- Check `cancel_event.is_set()` cleanly between Channels/pages in `Fetch` and between batches in `Classify`; forward `cancel_event` to the headless CLI runner so an active agent subprocess tree is terminated cleanly when cancelled.
- Record cancelled runs cleanly with `status = 'error'` and error `"Cancelled by user"` (avoiding unnecessary `CHECK` constraint churn).
- Provide a non-blocking lock probe helper (`is_lock_held(path)`) checking `fetch.lock`, `classify.lock`, and `whatsapp.lock` so Desktop displays an accurate busy banner while allowing browsing/review/search.
- Expose a safe log tail reader returning the last N lines of `jobscraper.log` and `console-output.log` without loading huge files into memory.

### 6. UI Screens & Shared Component Modules
Keep Desktop code cleanly separated from core modules (never imported by CLI commands):
- A dedicated desktop subpackage housing: theme/palette/QSS + SVG icons, i18n catalog (`en`/`ar`) + bidi helpers, reusable widgets (`FlowLayout`, `MultiSelectDropdown`, `CustomTitleBar`), background `QThread` workers, dialogs (`QRLinkDialog`, `OnboardingDialog`, `ApiKeyDialog`, `SchedulePlanDialog`, `RunErrorDialog`), and the 5 primary screens (`Workspace`, `Sources & Schedule`, `Agents & Filter Studio`, `Runs & Live Console`, `Settings & Diagnostics`).
- Ensure every existing Wuzzuf filter dimension comes dynamically from `wuzzuf_filter_options(observed=...)`, enforcing `allow_custom=False` on `work_modes`.
- Wire live `Test Connection` for `api` (checking `GET {base_url}/models`) and CLI backends (binary discovery + version probe, zero quota burn).
- Re-use existing `ai_picker.py` model discovery functions (off the UI thread inside a worker) for `Model` dropdown population.
- Re-use existing `backup.py` logic for **Backup Now** and safe validated **Restore…** (confirming before replacing `data.db` and closing open handles cleanly).
- Re-use existing `WhatsAppSession(..., allow_qr=True, qr_callback=...)` inside a worker thread for live QR rendering in `QRLinkDialog` using `segno` (already a `neonize` dependency) to emit crisp SVG/PNG pixels.

### 7. Four-Target Tag-Only Release Workflow
- Update the release workflow (triggered **only** on `push.tags: ["v*"]`) to build four portable archives:
  - `job-scraper-<ver>-windows-x64.zip` — `js.exe`, `jsw.exe`, `_internal/` (lean spec, excludes `PySide6`).
  - `job-scraper-<ver>-linux-x64.tar.gz` — `js`, `_internal/` (built on `ubuntu-22.04`, lean spec).
  - `job-scraper-desktop-<ver>-windows-x64.zip` — `JobScraperDesktop.exe`, `js.exe`, `jsw.exe`, shared `_internal/` (Desktop spec with `PySide6-Essentials`, excluding unused Qt modules like QML, WebEngine, 3D, Multimedia, SQL).
  - `job-scraper-desktop-<ver>-linux-x64.tar.gz` — `JobScraperDesktop`, `js`, shared `_internal/` (built on `ubuntu-22.04`, Desktop spec).
- Headless smoke test for Desktop bundles via a `--smoke-test` flag run under `QT_QPA_PLATFORM=offscreen` (verifies PySide6 import, theme/QSS load, i18n load, auto-`init` into a temp dir, DB v3 initialization, clean exit `0`).
- Release guard step checks: tag version matches `pyproject.toml` and package `__version__`; archives contain zero `.jobscraper/`, `*.db`, `secrets.json`, or `*.log` entries.
- Linux `libmagic1` investigation task: attempt bundling `libmagic.so.1` and `magic.mgc` (with a runtime hook setting `MAGIC`) into the Linux PyInstaller bundles; verify on a clean container/environment without `libmagic1` before removing the `apt install libmagic1` instruction from docs.

## Testing Decisions

A good test verifies external behavior at the highest practical seam (real temp SQLite DBs, real temp `.jobscraper/` directories, real config/keyring fakes, real `QApplication` offscreen widget state) without asserting private implementation details.

### Primary Test Seams
1. **Core data/config/secrets seam (highest backend seam):**
   - Schema migration `v2 → v3` (legacy `reviewed_at` → `review_outcome = 'applied'`, nullable new columns, rolling backup safety).
   - `review_post()` transitions (`applied`, `dismissed`, `None`/Undo, conflict on `rejected`/`failed`/`pending`).
   - `list_posts()` search (Arabic + English), source filter (including Channel JID), work mode filter, sort (`first_seen` vs `published`), and pagination.
   - `paths` frozen-bundle resolution (executable dir beats arbitrary `cwd`; `--data-dir` and `JOBSCRAPER_DATA_DIR` beat executable dir).
   - `secrets` `instance_id` persistence (same ID across folder move keeps keyring key reachable; legacy path-hash fallback migrates cleanly; no plain-text fallback).
   - `ai.build_classification_prompt()` sends full Post text exceeding 1,500 chars and full `criteria` prompt without truncation.
   - `run_fetch()` / `run_classify()` structured `on_event` emission, graceful `cancel_event` stop preserving cursors/SQLite consistency, and CLI subprocess termination on cancel.
   - `scheduler` structured status parser reporting both interval mismatch and moved-path mismatch.
   - `observed_source_values()` returning normalized `work_type` tokens.
   - *Prior art:* existing `tests/test_db.py`, `tests/test_paths.py`, `tests/test_secrets.py`, `tests/test_ai.py`, `tests/test_classify.py`, `tests/test_fetch.py`, `tests/test_scheduler.py`, `tests/test_wuzzuf.py`.
2. **Desktop headless UI seam (`QT_QPA_PLATFORM=offscreen`):**
   - Smoke tests for Desktop startup, auto-`init` into an empty temp dir, Onboarding trigger, Theme switching (`system`/`dark`/`light`) and Language switching (`en`/`ar` RTL layout direction + zero untranslated placeholders).
   - Workspace review actions (`Applied`/`Dismiss`/`Undo`), search/filter/sort/pagination updates, `Failed` retry visibility (and absence of `Re-classify` on `Matched`/`Rejected`).
   - `MultiSelectDropdown` wired to `wuzzuf_filter_options()` enforcing `allow_custom=False` on `work_modes`, plus `No limit` vs `0` for `max_experience_years`.
   - Window resize down to `640×360` succeeds without forcing a larger minimum width.
   - Close event exits cleanly without lingering threads.
   - Lock banner activates when a temp `fetch.lock` is held and disables conflicting buttons while keeping browsing enabled.
3. **Packaging & Release smoke seam (CI + manual clean-machine checklist):**
   - Verify all 4 archives build, pass CLI/Desktop `--smoke-test` checks, match tag version, and contain zero sensitive/data files.
   - Clean-machine verification on Windows and Linux (including checking bundled `libmagic` + Qt XCB requirements on Linux).

## Out of Scope

- **Desktop notifications / background tray daemon / minimize-to-tray** (explicitly excluded by user; `✕` exits completely).
- **Automatic email/phone extraction** from job Posts (explicitly excluded by user).
- **Exclude keywords / hybrid Keyword+AI pre-filter** (mutually exclusive modes remain).
- **Per-source AI prompts or Wuzzuf auto-accept bypass** (unified classification pipeline retained per Ticket 04 research).
- **Single-post `Re-classify` on `Matched` or `Rejected` Posts** (dropped for v1; `Failed` retries via `Classify Pending` or `Retry`).
- **Cross-source deduplication between WhatsApp and Wuzzuf** (explicitly accepted overlap; dedup stays scoped within each source).
- **Dry-run filter preview (`Test on 5 Pending`)** (deferred beyond v1).
- **Dynamic arbitrary Source plugins (`+ Add Source`)** (only `whatsapp` and `wuzzuf` exist).
- **Persistent live WhatsApp listener or heartbeat** (`ADR-0005` fetch-only remains enforced).
- **Replacing the CLI, altering `ADR-0003` OS scheduling, or running 4-target builds on every feature-branch push** (tag-only `v*` releases).
- **Code signing / auto-updater** (unsigned portable archives remain for v1).

## Further Notes

- **Reference documents:**
  - Wayfinder decision map: `.scratch/desktop-app/map.md` and resolved tickets `01`–`07`.
  - Validated throwaway prototype: `.scratch/desktop-app/prototype/pyside6_full_app_prototype.py` (move to a throwaway branch before implementation merges to `main`, keeping only production code on `main`).
  - Layout comparison prototype: `.scratch/desktop-app/prototype/pyside6_workspace_prototype.py`.
- **Implementation sequencing hint (for `/to-tickets`):**
  1. Core backend prerequisites (migration `003`, `review_outcome`, `list_posts()` filters, untruncated AI prompt, `paths` frozen resolution, `secrets` `instance_id`, `scheduler` structured status, `on_event` + `cancel_event`, `GLOSSARY.md` + `ADR-0010`).
  2. Desktop shell foundation (theme/QSS/SVG icons, i18n EN+AR catalog, bidi helpers, `FlowLayout`, `MultiSelectDropdown`, frameless titlebar + edge resize, responsive `640×360` layout, `QThread` workers + lock banner, `--smoke-test`).
  3. Desktop screens & dialogs (`Workspace`, `WhatsApp Channels` + `QRLinkDialog`, `Wuzzuf`, `OS Schedule`, `Agents & Filter Studio`, `Runs & Live Console`, `Settings & Diagnostics`, `OnboardingDialog`).
  4. PyInstaller specs (lean CLI + shared-`_internal/` Desktop), Linux `libmagic` bundling experiment, 4-target `release.yml`, and end-to-end tests + clean-machine verification.
