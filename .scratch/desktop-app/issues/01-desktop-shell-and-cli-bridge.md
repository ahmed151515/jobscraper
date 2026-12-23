# Desktop shell and CLI-backend bridge

Type: grilling
Status: resolved
Blocked by: none

## Question

Which desktop shell and local backend bridge should wrap the existing Python `jobscraper` core while keeping the CLI standalone and sharing `.jobscraper/`, locks, and OS scheduling?

Key options to settle:
1. **Desktop shell**:
   - **Tauri v2 + React/TypeScript**: best match for the Stitch Linear Dark mockups, small runtime footprint, mature tray/notifications/autostart plugins, clean Light/Dark/System CSS variables. Adds Rust + Node to the CI toolchain and ships a second native binary alongside the PyInstaller Python bundle.
   - **pywebview (WebView2 / WebKitGTK)**: 100% Python, single PyInstaller build, zero Rust/Node in CI. Weaker native tray/notifications/autostart ecosystem and trickier Linux WebKitGTK bundling.
2. **Backend communication**:
   - **Local loopback HTTP/SSE API** served by the existing Python core (extending `src/jobscraper/web/` on `127.0.0.1` with ephemeral port or configured port + per-launch bearer token for desktop mode). Same modules as CLI, fast reads, live event streaming for console/progress.
   - **Direct CLI subprocess invocations** per action. Simpler isolation, higher startup overhead per PyInstaller call (especially Windows), harder to stream structured live progress.
3. **Impact on existing `js ui` and `ADR-0008`**:
   - Should `js ui` remain a lightweight read-only browser fallback, or share the same API server (with write/action routes disabled unless desktop mode + auth token is active)?
   - Record the ADR update (`ADR-0010` or amending `ADR-0008`).

## Answer

- **Desktop shell:** `PySide6` (`PySide6-Essentials`, LGPL) — 100% Python, calling the existing `jobscraper` core modules directly in-process. Zero HTTP sidecar, zero Rust/Node toolchain, zero port conflicts.
- **Layout & chrome:** **Variant A (Linear Split-Pane)** with a **custom frameless integrated titlebar** matching the active theme.
- **Theme:** `System` (default), `Dark`, and **Warm Calm `Light`** (`#eeede8` canvas, `#f9f8f4` surface, `#2b2a27` ink, `#4c5c96` slate-indigo accent — no harsh pure white glare).
- **Language:** **English by default**, with a live toggle to **full Arabic RTL** (`Qt.LayoutDirection.RightToLeft` + sidebar/list border flip + explicit LTR isolates for embedded English tokens, salaries, dates, and hashes).
- **CLI & `js ui`:** CLI stays standalone and authoritative (`ADR-0003` scheduling unchanged); `js ui` remains the lightweight read-only browser UI.
- **Trade-off accepted:** larger portable bundle (`PySide6-Essentials` wheel is ~82 MB before extraction) in exchange for single-language Python simplicity, direct in-process core calls, native tray/notifications, and zero WebView2/WebKitGTK packaging friction.
- **Validated prototype:** `.scratch/desktop-app/prototype/pyside6_workspace_prototype.py` (move to a throwaway branch before implementation lands on `main`).
- **Implementation notes for production:**
  - Always set explicit `QPalette` + `#detailContainer`-scoped QSS so OS Dark mode never bleeds into app Light mode `QScrollArea` viewports.
  - Escape `&` as `&&` in button text (`Sources && Wuzzuf`).
  - Wrap salaries, dates, times, and hashes in `\u2066...\u2069` (LTR isolate) so Arabic RTL tables/footers never reverse `45,000 - 65,000 EGP` or timestamps.
  - Truncate card snippets at word boundaries with `…`.
  - Swap sidebar/listPane borders (`border-left` in RTL, `border-right` in LTR).
  - Update `ADR-0008` / add `ADR-0010` documenting that the PySide6 Desktop app calls fetch/classify/config directly over the same locks while `js ui` stays read-only.
