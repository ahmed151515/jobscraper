# 09: Desktop Runs & Live Console and Settings & Diagnostics

**What to build:** Build the **Runs & Live Console** screen (per-Source `Fetch run` stats, `Classify run` `backend`/`model`, `QThread` live streaming console, graceful **Stop Run**, expandable run errors, **Open Logs Folder** + bounded log tail viewer) and the **Settings & Diagnostics** screen (Theme and Language **exclusively here**, portable data folder open/change, `instance_id` note, rolling **Backup Now / Restore…**, legacy `secrets.json` warning, copyable `js mcp` snippet + `SKILL.md` pointer, shortcuts cheatsheet, and version info).

**Blocked by:** 01, 02, 03, 04

**Status:** ready-for-agent

- [ ] **Runs & Live Console** displays recent `Fetch runs` with per-Source breakdown (`WhatsApp` ok/fail + `Wuzzuf` `new`/`skipped_seen`/`filtered_out`) and `Classify runs` with actual `backend`/`model` and counts (wrapped in LTR isolates so Arabic RTL never reverses counts).
- [ ] Clicking any failed or completed run row opens a `RunErrorDialog` showing the full untruncated error and per-Source JSON summary.
- [ ] Running `Fetch` or `Classify` streams `on_event` lines live into the console with auto-scroll toggle, **Clear**, and graceful **Stop Run** wired to `cancel_event` (disabled cleanly once stopped/finished).
- [ ] **Open Logs Folder** opens `.jobscraper/logs/` in the OS file manager, and the log selector switches between live stream, `jobscraper.log`, and `console-output.log` using the bounded tail reader.
- [ ] **Settings → Appearance & Language** is the **only** place containing Theme (`System` / `Dark` / Warm Calm `Light`) and Language (`English` / `العربية (RTL)`), persisting immediately to `config.json` and re-theming/re-translating the running app live with zero restart required.
- [ ] **Settings → Portable Storage & Backups** displays the active data directory (warning clearly if read-only), `Open Folder`, `Change Folder…`, `instance_id` keyring portability note, last rolling backup timestamp, **Backup Now**, and validated **Restore…** (confirming and cleanly reopening SQLite after restore).
- [ ] **Settings → MCP & Interactive Agents** displays the copyable `js mcp` JSON snippet (referencing the local portable `js` binary) with a **Copy** button and the `SKILL.md` location/usage note.
- [ ] **Settings → Diagnostics & Shortcuts** shows app version, bundle type, legacy `secrets.json` warning (if present), and full keyboard shortcuts cheatsheet (`Ctrl+K`, `J`/`K`, `A`, `X`, `U`, `F11`). No notification toggle exists.
- [ ] Offscreen Qt tests verify run tables + RTL count isolation, error detail dialog, live event streaming + cancel wiring, log tail switching, Settings-only Theme/Language persistence, Backup/Restore confirmation flow, and MCP snippet copy.
