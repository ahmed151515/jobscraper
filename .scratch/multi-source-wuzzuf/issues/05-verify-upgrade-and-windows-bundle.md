# 05: Verify real-DB upgrade copy, Windows bundle timezone, and live Wuzzuf run

**What to build:** Run the final end-to-end verification pass before release without ever modifying the user's live Desktop instance. Copy the real v1 database into an isolated test environment, verify in-place upgrade and full fetch → classify → Review UI flow with Wuzzuf enabled (`countries: ["EG"]`), verify `Africa/Cairo` timezone handling works inside the frozen Windows executable bundle (`js.exe`/`jsw.exe`, bundling `tzdata` if needed), and confirm scheduled windowless runs still flash zero console windows.

**Blocked by:** 02 (Config-level Wuzzuf pre-filters and GUI-ready filter options), 03 (Unified multi-source fetch isolation and CLI source management), 04 (Review UI metadata and links)

**Status:** resolved

## Acceptance criteria

- [x] The user's live Desktop instance (`C:\Users\ahmed\Desktop\JobScraper`) is **never modified**; verification runs exclusively on an isolated copy of its `data.db` in a separate test directory.
- [x] Upgrading the copied v1 `data.db` in place via the real application startup preserves every existing Channel, Post, `post_channels` row, Classification, Review mark, Fetch run, and Classify run, passes SQLite integrity and foreign-key checks, and requires users only to replace the application binaries while keeping `.jobscraper/`.
- [x] A live read-only `js fetch --source wuzzuf` smoke test with `"countries": ["EG"]` collects real active Egyptian listings, preserves clickable `https://wuzzuf.net/jobs/p/...` URLs, drops non-Egypt jobs before company lookups/DB insertion, and records zero duplicates on an immediate second fetch.
- [x] `ZoneInfo("Africa/Cairo")` (and `expireAt` parsing) works both from source and inside the frozen Windows `js.exe`/`jsw.exe` bundle (add `tzdata` dependency/hidden-import only if required by Windows Python/PyInstaller).
- [x] Running the rebuilt `jsw.exe` windowless with Wuzzuf enabled exits cleanly, logs to `.jobscraper/logs/console-output.log`, and opens zero visible console windows.
- [x] The full automated test suite passes (including all existing WhatsApp, AI preset, MCP, keyring, and scheduler tests plus all new multi-source Wuzzuf tests).
- [x] Release/upgrade notes briefly document that existing users keep `.jobscraper/` intact, replace `js.exe`/`jsw.exe`/`_internal/`, and opt in via `js sources` (setting `"countries": ["EG"]` if Egypt-only).

## Answer

Verified on branch `feat/multi-source-wuzzuf` (`c0a6536`, `3113094`):
- Read-only SQLite online backup copy of the real v1 DB (`13` Channels, `2,850` Posts, `2,898` `post_channels`, `2,850` Classifications, `48` Reviewed, `78` Fetch runs, `67` Classify runs) upgraded cleanly to v2 via `Database.initialize()` (idempotent, `integrity_check = ok`, `foreign_key_check = []`, live Desktop DB verified untouched by size, mtime, and SHA-256).
- Installed `tzdata` (`2026.6`), added `collect_data_files("tzdata")` to `packaging/jobscraper.spec`, confirmed `_internal\tzdata\zoneinfo\Africa\Cairo` bundled, and removed fallback TZ code in `3113094`.
- Live `js.exe` and windowless `jsw.exe` smoke tests collected 30 unique active Egyptian Wuzzuf posts (`0` duplicates, `0` non-Egypt rows, canonical `https://wuzzuf.net/jobs/p/...` URLs, clean `Africa/Cairo` `published_at`/`expires_at`, cursor held on truncated runs and set on completed run, `jsw.exe` exit code `0` logging to `logs\console-output.log`).
- Added upgrade notes to `docs/building.md`. Full pytest suite passed (`451 passed`).
