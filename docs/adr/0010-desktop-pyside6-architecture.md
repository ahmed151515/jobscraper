# 0010 - In-process PySide6 Desktop architecture

- Status: Accepted
- Date: 2026-12-23
- Amends: [0008-separate-fetch-and-classify.md](0008-separate-fetch-and-classify.md)

## Context

Users managing WhatsApp Channels, Wuzzuf pre-filters, AI Filter settings, native OS
scheduling, run logs, and human Post Review wanted a cohesive cross-platform Desktop
application without running separate terminal commands. At the same time, the CLI
(`js` / `jsw.exe`) must stay lean and standalone with zero Qt dependency, and `js ui`
must remain a lightweight read-only browser fallback.

## Decision

Build the optional Desktop application inside `src/jobscraper/desktop/` using
`PySide6-Essentials` (LGPL), calling core Python modules directly in-process from
background `QThread` workers:

- **One engine, two frontends:** Desktop shares the exact same `.jobscraper/` data
  directory, SQLite schema v3 database, `config.json`, `instance_id`-bound OS keyring
  `Secrets`, and `FileLock`s (`fetch.lock`, `classify.lock`, `whatsapp.lock`).
  No HTTP sidecar, no Node/Rust toolchain, and no local port allocation are needed.
- **Strict CLI isolation:** `PySide6` is declared under optional dependency groups
  (`desktop` and `build-desktop`). No core or CLI module ever imports
  `jobscraper.desktop` or `PySide6`.
- **Control vs read-only boundary:** Desktop may explicitly trigger `Fetch`,
  `Classify`, config edits, QR linking, backups/restore, and `Schedule` operations
  over shared core functions and `FileLock`s (respecting cooperative cancellation via
  `threading.Event`). The browser UI (`js ui`) remains strictly read-only.
- **Lifecycle & window chrome:** Custom frameless integrated titlebar using the
  `Fusion` style, global root-only QSS (never inline `setStyleSheet()` on scroll-area
  inner widgets), explicit `QPalette` to prevent OS Dark mode bleed into Warm Calm
  Light mode, thin rounded scrollbars, runtime SVG spinbox/combo arrows, full EN/AR
  RTL catalogs and bidi helpers, `showMaximized()` launch (`1180×720` restore,
  `640×360` responsive minimum), and complete process exit on `✕` (no tray daemon,
  no desktop notifications).
- **Theme & Language placement:** `desktop.theme` (`system`/`dark`/`light`) and
  `desktop.language` (`en`/`ar`) persist in `config.json` and are controlled strictly
  inside Settings — never in the main topbar.

## Consequences

- Desktop and CLI stay 100% consistent with zero duplicated business logic.
- Lean CLI release archives stay completely free of Qt libraries.
- Running a CLI command or scheduled `js fetch` concurrently with Desktop is safe:
  held `FileLock`s surface a non-blocking busy banner while browsing and Review stay
  available.
- First-run Desktop launches auto-initialize a missing `.jobscraper/` directory and
  open the 3-step `OnboardingDialog` (or warn clearly if the directory is read-only).
