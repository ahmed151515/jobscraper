# 04: PySide6 desktop shell, themes, full EN/AR RTL, and onboarding tracer bullet

**What to build:** Introduce the runnable `PySide6` (`PySide6-Essentials`) Desktop application shell in its own subpackage (never imported by CLI commands), with a custom frameless integrated titlebar, edge/corner resize, Maximized launch (`1180×720` restore, `640×360` responsive compact layout), `System` / `Dark` / Warm Calm `Light` themes, full English + Arabic RTL catalog and bidi helpers, auto-`init` on first launch with a 3-step Onboarding Wizard, complete exit on `✕`, `--smoke-test` headless check, and `ADR-0010` documenting the desktop architecture.

**Blocked by:** 01, 02

**Status:** ready-for-agent

- [ ] `PySide6-Essentials` is added as an optional dependency group (`desktop` / `build-desktop`); running CLI commands never imports `PySide6`.
- [ ] Desktop preferences (`theme`: `"system"` | `"dark"` | `"light"`, `language`: `"en"` | `"ar"`, optional explicit data-dir override) persist cleanly in `config.json` with safe defaults (`"system"`, `"en"`) for legacy configs.
- [ ] Custom frameless titlebar uses `Fusion` style, global root-only QSS (no inline `setStyleSheet()` on scroll-area inner widgets), thin rounded scrollbars, bright inline SVG `▲`/`▼` arrows for spinboxes and chevron for combo boxes, drag-to-move, double-click maximize/restore, full edge/corner resizing plus `QSizeGrip`, and `F11` toggle.
- [ ] Launches maximized by default, restores to `1180×720`, shrinks cleanly down to **`640×360`** with collapsible `☰` sidebar below `860px`, reusable `FlowLayout` for wrapping pills/chips, and `QScrollArea` on every page/tab.
- [ ] Palette tokens match the validated prototype: Linear Dark (`#0b0e14` bg, `#10141c` sidebar, `#151a24` surface, `#6c72f5` accent) and Warm Calm Light (`#eeede8` bg, `#f4f3ee` sidebar, `#f9f8f4` surface, `#2b2a27` ink, `#4c5c96` accent). Explicit `QPalette` prevents OS Dark mode from bleeding into Light scroll viewports.
- [ ] Complete English and Arabic translation catalogs cover every shell, screen, dialog, label, and status string; switching to Arabic applies `RightToLeft`, swaps sidebar/listPane border side, right-aligns nav text, and provides bidi isolate helpers (`\u2066...\u2069`, `\u200f`, word-boundary snippet ellipsis). Button labels escape `&` as `&&`.
- [ ] Reusable `MultiSelectDropdown` widget supports searchable popup, checkboxes, removable chips, `Clear all`, `Done`, and optional custom-value input gated by `allow_custom`.
- [ ] Startup auto-initializes a missing `.jobscraper/` (showing a clear read-only warning if unwritable) and launches the 3-step `OnboardingDialog` (portable folder check → Wuzzuf / WhatsApp QR opt-in → initial Filter mode) on fresh instances.
- [ ] Clicking close (`✕`) exits the application completely with no tray daemon and no desktop notifications; `--smoke-test` boots headlessly under `QT_QPA_PLATFORM=offscreen`, verifies theme/i18n/DB v3 init into a temp dir, and exits `0`.
- [ ] `ADR-0010` documents in-process `PySide6` control over shared core locks while `js ui` remains read-only.
- [ ] Offscreen Qt tests verify startup auto-`init`, Onboarding trigger, Theme switching, EN/AR RTL flip, `MultiSelectDropdown` strict vs custom behavior, `640×360` minimum resize acceptance, and clean exit on close.
