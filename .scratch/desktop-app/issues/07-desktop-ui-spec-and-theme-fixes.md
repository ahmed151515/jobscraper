# Corrected Desktop UI spec, missing screens, and Light/Dark/System theme

Type: prototype
Status: resolved
Blocked by: 01, 03, 04

## Question

Revise the 5 Stitch mockups (`stitch_ai_job_triage_desktop/`) and specify every missing screen/state so the Desktop UI accurately reflects the real domain model and supports `System` / `Light` / `Dark` themes.

Required fixes to the 5 existing screens:
- **Workspace**: replace `Applied / Reviewed` with the agreed human decision states (`Unreviewed`, `Applied`, `Dismissed/Human Rejected` + Undo); remove email/phone copy buttons; fix `filter_version` format (`v1`, `v2`, ...); add missing Wuzzuf fields (`salary`, `career_level`, `work_type`, `categories`, `published_at`, `expires_at`); add search/source/date filters; fix mixed Arabic/English RTL bidi (`dir="auto"` + `unicode-bidi: plaintext`); show `ai_backend` + `model` badge and Pending/Failed inspection.
- **Agents & Filter Studio**: remove `Exclude` keywords & hybrid pre-filter; move `batch_size` and `timeout_seconds` to global AI settings; rename `AG` → `agy`; add live model picker (`ai_picker.py`), `binary_path`, isolation/sandbox warnings (`AI_BACKENDS`), and OS keyring / `JOBSCRAPER_AI_API_KEY` status; auto-bump `filter_version` on change (remove manual bump phrasing).
- **Runs & Live Console**: show per-source breakdown (`sources_json`, Wuzzuf `filtered_out`/`skipped_seen`); show real `backend`/`model` in Classify Runs; live stream format + safe `Stop Run`; expandable row errors + log viewer links.
- **Sources & Schedule Manager**: remove fake live WhatsApp heartbeat & `@handles` (show fetch-only status, last fetch, Channel `name`, `jid`, cursor, post count, Sync button, secondary-number warning); remove `+ Add Source` illusion; **add real OS Schedule Manager section** (install/apply/remove, mismatch warning, cron print fallback).
- **Settings**: replace non-existent per-source classification toggles based on Ticket `04`; add portable data folder info/open/repair; add `MCP & Interactive Agents` panel (`js mcp`, `SKILL.md`); add `Backups & Diagnostics` (`secrets.json` legacy warning, `libmagic1` status, rolling backup restore); add `127.0.0.1` security warning on host/port; add **Theme selector (`System` / `Light` / `Dark`)** and light palette design; add Keyboard Shortcuts modal.

Missing screens/flows to design:
- **First-run Onboarding Wizard** (portable data folder check → WhatsApp QR or Wuzzuf opt-in → Filter/AI setup).
- **Wuzzuf Source Config screen** (all existing `wuzzuf_filter_options()` multi-selects + cursor reset to re-scan).
- **WhatsApp QR Link modal** (live QR refresh, expiry retry, logged-out recovery).
- **Pending Queue view** (inspect Pending posts before classifying).
- **Global Busy/Lock banner** (when CLI/scheduler holds `fetch.lock`, `classify.lock`, or `whatsapp.lock`).

## Answer

Full multi-screen interactive `PySide6` prototype built and visually verified at:
- `.scratch/desktop-app/prototype/pyside6_full_app_prototype.py`
  (Also keeps the earlier layout-comparison prototype `.scratch/desktop-app/prototype/pyside6_workspace_prototype.py`.)

### Locked v1 screen set (all 9 views)
1. **Workspace (Variant A split-pane)**: `Unreviewed`, `Applied`, `Dismissed (You)`, `Rejected (AI)`, `Failed`, `Pending`; search + Source + Work Mode filters; `Applied (A)` / `Dismiss (X)` / `Undo (U)` / `Retry` on `Failed` only (no single-post `Re-classify`); full Wuzzuf metadata pills; bidi-safe Arabic/English content; Open Wuzzuf link; global Busy/Lock banner.
2. **Sources → WhatsApp Channels**: fetch-only banner (no fake live heartbeat), secondary-number warning, Sync Followed Channels, channel table (`Enabled`, `Name`, `JID`, `Cursor`, `Posts`, `Last Status`).
3. **WhatsApp QR Link Modal**: secondary-number warning, live QR canvas (`qr_callback`), expiry countdown, Refresh QR button.
4. **Sources → Wuzzuf**: `Enabled`, collection limits, all 7 structured pre-filters, and **Re-scan Recent Jobs (Reset Cursor)**.
5. **Sources → OS Schedule**: Task Scheduler / systemd status, moved-path warning banner with one-click **Repair Schedule**, interval apply, cron/XML plan viewer, remove.
6. **Agents & Filter Studio**: mutually exclusive `AI Mode` vs `Keyword Mode` (include-only, no exclude/hybrid pre-filter), global `batch_size`/`timeout_seconds`/`classify.when`, all 5 backends (`api`, `claude`, `codex`, `opencode`, `agy`) with honest isolation badges, `model`/`binary_path`, OS keyring (`instance_id`-bound), full untruncated prompt editor, auto `filter_version`.
7. **Runs & Live Console**: `Fetch Runs` per-source breakdown (`WA` + `Wuzzuf filtered_out/skipped_seen`), `Classify Runs` with real `Backend / Model`, live `QThread` console stream with safe **Stop Run**, **Open Logs Folder**.
8. **Settings & Diagnostics**: Theme (`System` / `Dark` / Warm Calm `Light`), Language (`English` default / `Arabic RTL`), **no notifications**, Portable Data Directory (`Open`/`Change`), `instance_id` note, rolling backups + Restore, `js mcp` snippet + `SKILL.md` pointer, version & shortcuts.
9. **First-run Onboarding Wizard (3 steps)**: portable folder auto-init check → pick Sources (Wuzzuf / WhatsApp QR) → pick Filter mode.

### Final polish note
- Language switcher (`English` / `Arabic RTL`) lives **only inside Settings → Appearance & Language** (removed from the main topbar so action controls stay clean and uncluttered).

### Full GUI Audit Findings (verified empirically 2026-12-22)

**Fixed in prototype (`pyside6_full_app_prototype.py`):**
1. **Wuzzuf pre-filters** replaced raw text boxes with real `MultiSelectDropdown` controls driven by `config.wuzzuf_filter_options()` (searchable popup, checkboxes, removable chips, `Clear all`, custom-value input only where `allow_custom=True`; strict on `work_modes`).
2. **`max_experience_years`** gained a `No limit` checkbox distinguishing `None` from `0`.
3. **`request_delay_seconds`** switched from int `QSpinBox` to float `QDoubleSpinBox`.
4. **Window sizing & responsive layout**: opens `showMaximized()` by default, restores to `1180×720`, shrinks cleanly to **`640×360`** via collapsible sidebar (`☰`), `FlowLayout` pill wrapping, `QScrollArea` on every page/tab, vertical splitter fallback below `820px`, and `QSizeGrip` resize handle.
5. **Qt nested stylesheet bug caught & fixed**: removing inline `setStyleSheet()` on scroll-area inner widgets restored `#primaryBtn` backgrounds across `Wuzzuf`, `Agents`, and `Runs`.
6. **Workspace polish**: added `Sort` dropdown (`Newest seen` / `Newest published`), page count label, `Copy Link` button, and `wordWrap=True` on `reason` / `error` boxes.
7. **Agents & Filter Studio**: clickable active backend highlight border, dynamic `AI Mode` vs `Keyword Mode` view, live `Model` dropdown, `Browse…` for `binary_path`, `Set / Clear Key…` for OS Keyring.
8. **Runs & Live Console**: `ltri()` wraps counts/timestamps so Arabic RTL never reorders `6M · 11R · 0F`; added log source selector and `Clear` button.
9. **Settings**: Theme & Language live **only inside Settings**; clean topbar; added `Copy MCP Config`.

**Remaining items to implement during production build:**
- Full 100% Arabic string table for every secondary form label, dialog, tooltip, and status message (not only headings/nav).
- Bright custom SVG `▲`/`▼` icons for dark-mode `QSpinBox` / `QDoubleSpinBox` buttons and crisp `▾` chevron on `QComboBox`.
- Full edge/corner frameless window resize hit-testing (beyond bottom-right `QSizeGrip`) + Windows 11 snap-layout / DWM shadow support.
- Real pagination buttons (`Newer` / `Older`) wired to `db.list_posts(page=...)`.
- Click-to-expand error detail drawer for failed Fetch/Classify runs + real log tail reader for `jobscraper.log` and `console-output.log`.
- Real `Test Connection` button on AI backends + `Set / Clear Key` dialog + legacy `secrets.json` migration warning + read-only portable folder warning.
- Real `View Cron / XML Plan` copyable modal + separate interval-mismatch banner in `OS Schedule`.
- `WhatsApp` live channel filter + bulk enable/disable wiring + `Logged Out` / `Not linked` empty states.
- Confirm close-button (`✕`) behavior during implementation (normal exit vs optional minimize-to-tray, with zero notifications).
