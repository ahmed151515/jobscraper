# Four-target CI/CD workflow and portable releases

Type: grilling
Status: resolved
Blocked by: 01, 02

## Question

How should `.github/workflows/` be structured to produce all **4 portable builds** on pushes to `main` (artifacts) and `v*` tags (GitHub Release)?

Targets:
1. CLI — Windows x64 (`.zip`: `js.exe`, `jsw.exe`, `_internal/`)
2. CLI — Linux x64 (`.tar.gz` on `ubuntu-22.04` for glibc 2.35+: `js`, `_internal/`, requires `libmagic1`)
3. Desktop — Windows x64 (portable `.zip`)
4. Desktop — Linux x64 (portable `.tar.gz` on `ubuntu-22.04` or lowest compatible runner — verify WebKitGTK/GTK deps if Tauri/pywebview is chosen!)

Decisions to lock:
- Single unified workflow vs split `ci.yml` + `release.yml` (reusing shared build steps).
- Feature branch checks (`pytest` + frontend typecheck/build only) vs `main` (all 4 builds as downloadable artifacts) vs `v*` tags (GitHub Release).
- Smoke tests for all 4 bundles (including Desktop launch/health check on headless Linux via `xvfb-run` if needed).
- Archive naming, version sync check (`__version__`, `pyproject.toml`, Desktop manifest), and ensuring no `.jobscraper/`, DB, or secrets ever leak into release archives.
- Documenting unsigned binary warnings (Windows SmartScreen) and Linux runtime dependencies (`libmagic1`, WebKitGTK if applicable).

## Answer

- **Trigger:** **Tag-only (`push.tags: ["v*"]`)** inside `.github/workflows/release.yml`, matching the existing release flow (user runs end-to-end tests locally before tagging).
- **4 portable build targets (all Python 3.11 + PyInstaller — zero Rust/Node/WebView toolchain):**
  1. **CLI — Windows x64** (`job-scraper-<ver>-windows-x64.zip`: `js.exe`, `jsw.exe`, `_internal/`, built from `packaging/jobscraper.spec` without Qt).
  2. **CLI — Linux x64** (`job-scraper-<ver>-linux-x64.tar.gz` on `ubuntu-22.04`: `js`, `_internal/`).
  3. **Desktop — Windows x64** (`job-scraper-desktop-<ver>-windows-x64.zip`: `JobScraperDesktop.exe`, `js.exe`, `jsw.exe`, shared `_internal/`, built from `packaging/jobscraper-desktop.spec` with `PySide6-Essentials`, pruning unused Qt modules).
  4. **Desktop — Linux x64** (`job-scraper-desktop-<ver>-linux-x64.tar.gz` on `ubuntu-22.04`: `JobScraperDesktop`, `js`, shared `_internal/`).
- **Smoke tests on all 4 archives:**
  - CLI Windows/Linux: `--version`, `--help`, `init`, `status`, plus `jsw.exe` log check on Windows.
  - Desktop Windows/Linux: headless startup health check (`QT_QPA_PLATFORM=offscreen`) verifying auto-`init` into a temp folder, DB load, and theme load.
- **Safety checks:**
  - Verify tag version matches `pyproject.toml` and `src/jobscraper/__init__.py`.
  - Fail the release if any archive contains `.jobscraper/`, `*.db`, `secrets.json`, or `*.log`.
  - Document unsigned Windows SmartScreen warning.
- **Linux `libmagic1` follow-up (good catch by user):**
  - `neonize==0.5.2` depends on `python-magic-bin` on Windows (bundles DLL) but `python-magic` on Linux (expects system `libmagic1`).
  - During implementation on Linux CI, investigate bundling `libmagic.so.1` + `magic.mgc` directly inside the PyInstaller Linux archive (or setting `MAGIC` runtime hook) so Linux users do not need `sudo apt install libmagic1` — and verify clean-machine Linux Qt XCB requirements at the same time.
