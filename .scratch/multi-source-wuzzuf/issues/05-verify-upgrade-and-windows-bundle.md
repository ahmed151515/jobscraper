# 05: Verify real-DB upgrade copy, Windows bundle timezone, and live Wuzzuf run

**What to build:** Run the final end-to-end verification pass before release without ever modifying the user's live Desktop instance. Copy the real v1 database into an isolated test environment, verify in-place upgrade and full fetch → classify → Review UI flow with Wuzzuf enabled (`countries: ["EG"]`), verify `Africa/Cairo` timezone handling works inside the frozen Windows executable bundle (`js.exe`/`jsw.exe`, bundling `tzdata` if needed), and confirm scheduled windowless runs still flash zero console windows.

**Blocked by:** 02 (Config-level Wuzzuf pre-filters and GUI-ready filter options), 03 (Unified multi-source fetch isolation and CLI source management), 04 (Review UI metadata and links)

**Status:** ready-for-agent

## Acceptance criteria

- [ ] The user's live Desktop instance (`C:\Users\ahmed\Desktop\JobScraper`) is **never modified**; verification runs exclusively on an isolated copy of its `data.db` in a separate test directory.
- [ ] Upgrading the copied v1 `data.db` in place via the real application startup preserves every existing Channel, Post, `post_channels` row, Classification, Review mark, Fetch run, and Classify run, passes SQLite integrity and foreign-key checks, and requires users only to replace the application binaries while keeping `.jobscraper/`.
- [ ] A live read-only `js fetch --source wuzzuf` smoke test with `"countries": ["EG"]` collects real active Egyptian listings, preserves clickable `https://wuzzuf.net/jobs/p/...` URLs, drops non-Egypt jobs before company lookups/DB insertion, and records zero duplicates on an immediate second fetch.
- [ ] `ZoneInfo("Africa/Cairo")` (and `expireAt` parsing) works both from source and inside the frozen Windows `js.exe`/`jsw.exe` bundle (add `tzdata` dependency/hidden-import only if required by Windows Python/PyInstaller).
- [ ] Running the rebuilt `jsw.exe` windowless with Wuzzuf enabled exits cleanly, logs to `.jobscraper/logs/console-output.log`, and opens zero visible console windows.
- [ ] The full automated test suite passes (including all existing WhatsApp, AI preset, MCP, keyring, and scheduler tests plus all new multi-source Wuzzuf tests).
- [ ] Release/upgrade notes briefly document that existing users keep `.jobscraper/` intact, replace `js.exe`/`jsw.exe`/`_internal/`, and opt in via `js sources` (setting `"countries": ["EG"]` if Egypt-only).
