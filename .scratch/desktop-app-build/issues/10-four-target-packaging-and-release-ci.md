# 10: Four-target tag-only CI/CD, PyInstaller specs, and clean-machine verification

**What to build:** Package both lean CLI bundles (no Qt) and shared-`_internal/` Desktop bundles (`PySide6-Essentials` pruned) for Windows x64 and Linux x64, update the tag-only (`v*`) GitHub Release workflow to build, smoke-test, guard, and publish all four portable archives, investigate bundling Linux `libmagic.so.1` + `magic.mgc` to eliminate `apt install libmagic1`, and update build/user documentation.

**Blocked by:** 05, 06, 07, 08, 09

**Status:** ready-for-agent

- [ ] Existing CLI PyInstaller spec stays lean (zero `PySide6` modules/binaries), outputting `js.exe` + `jsw.exe` + `_internal/` on Windows and `js` + `_internal/` on Linux (`ubuntu-22.04`).
- [ ] New Desktop PyInstaller spec builds `JobScraperDesktop` + `js` (+ `jsw.exe` on Windows) sharing one `_internal/` directory, collecting `PySide6-Essentials`, SVG icons, translation/migration/skill assets, and excluding unused Qt modules (`QtWebEngine`, `QtQml`, `QtQuick`, `Qt3D`, `QtMultimedia`, `QtSql`, `pytest`).
- [ ] Release workflow triggers **only** on `push.tags: ["v*"]` and publishes all four portable archives:
  - `job-scraper-<ver>-windows-x64.zip`
  - `job-scraper-<ver>-linux-x64.tar.gz`
  - `job-scraper-desktop-<ver>-windows-x64.zip`
  - `job-scraper-desktop-<ver>-linux-x64.tar.gz`
- [ ] Smoke tests run on every matrix job: CLI checks (`--version`, `--help`, `init`, `status`, Windows `jsw.exe` log creation) and Desktop `--smoke-test` under `QT_QPA_PLATFORM=offscreen` (verifying auto-`init` into a temp folder, DB v3 schema, theme/i18n load, exit `0`).
- [ ] Release guards fail if the tag version drifts from `pyproject.toml` / package `__version__`, or if any archive contains `.jobscraper/`, `*.db`, `secrets.json`, or `*.log`.
- [ ] Linux `libmagic1` investigation tests bundling `libmagic.so.1` + `magic.mgc` (with a `MAGIC` runtime hook) inside the Linux archives on a clean container without `libmagic1` installed; only drop the `sudo apt install libmagic1` doc requirement if the clean-machine test passes (and record Linux Qt XCB runtime notes if needed).
- [ ] `README.md` and `docs/building.md` document all four portable archives, copy-paste upgrade preserving `.jobscraper/`, `instance_id` keyring portability, unsigned SmartScreen warning, and the clean-machine checklist for both CLI and Desktop.
