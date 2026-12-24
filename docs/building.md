# Building Job Scraper

This page covers the development environment, tests, PyInstaller builds (both lean CLI and shared-`_internal/` Desktop), and the four-target release workflow. For normal use, see [README.md](../README.md).

## Requirements

- Python 3.11+
- Windows x64 or Linux x64
- Linux: `libmagic1` (`sudo apt install libmagic1`) — keep installed until bundled `libmagic` is verified on a clean container without it
- Linux Desktop runtime (X11/XCB): `libegl1`, `libxkbcommon-x11-0`, `libxcb-cursor0`, `libxcb-icccm4`, `libxcb-image0`, `libxcb-keysyms1`, `libxcb-randr0`, `libxcb-render-util0`, `libxcb-shape0`, `libxcb-xinerama0`, `libxcb-xfixes0`
- The pinned dependencies from `pyproject.toml`, including `neonize==0.13.0`

## Development setup

Windows:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev,build-desktop]"
.\.venv\Scripts\python -m pytest -q
```

Linux:

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev,build-desktop]"
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
```

Extras in `pyproject.toml`:

- `dev` — installs `pytest`
- `build` — installs pinned PyInstaller for the **lean CLI** bundle (no Qt)
- `desktop` — installs `PySide6-Essentials`
- `build-desktop` — installs `PySide6-Essentials` + PyInstaller for the **Desktop** bundle

## Run from source

After an editable install:

```powershell
js --version
js --help
js-desktop
```

On Linux the virtual-environment scripts are `.venv/bin/js` and `.venv/bin/js-desktop`.

## Build portable one-directory bundles

Both bundles are intentionally **one-directory**. `neonize` loads a native DLL/SO at runtime, so one-file extraction adds startup cost and complicates native library loading. Always distribute the entire output directory together.

### 1. Lean CLI bundle (no Qt)

```powershell
python -m PyInstaller --noconfirm --clean packaging/jobscraper.spec
```

Explicitly excludes `PySide6`, `shiboken6`, `jobscraper.desktop`, and `pytest`.

Output:

```text
dist/
  JobScraper/
    js.exe          # Windows interactive CLI
    jsw.exe         # Windows windowless launcher for Task Scheduler
    js              # Linux
    _internal/
```

Smoke test:

```powershell
.\dist\JobScraper\js.exe --version
.\dist\JobScraper\js.exe --help
```

Linux:

```bash
./dist/JobScraper/js --version
./dist/JobScraper/js --help
```

### 2. Shared-`_internal/` Desktop bundle

```powershell
python -m PyInstaller --noconfirm --clean packaging/jobscraper_desktop.spec
```

Builds `JobScraperDesktop`, `js`, and (on Windows) `jsw.exe` sharing **one** `_internal/` directory. Collects `PySide6-Essentials` (`QtCore`, `QtGui`, `QtWidgets`, `QtSvg` for inline SVG theme icons, required platform/imageformat/iconengine plugins), `migrations/*.sql`, `skills/*.md`, `segno`, `tzdata`, `keyring`, `filelock`, and `neonize`, while excluding unused Qt modules (`QtWebEngine*`, `QtQml*`, `QtQuick*`, `Qt3D*`, `QtMultimedia*`, `QtSql*`, `QtNetwork*`, `QtPdf*`, `QtDesigner*`, `QtTest*`, `QtSensors*`, `QtPositioning*`, `QtSerialPort*`, `QtBluetooth*`, `QtNfc*`, `QtLocation*`, `QtWebSockets*`, `QtCharts*`, `QtDataVisualization*`, `QtGraphs*`, `QtOpenGL*`, `pytest`).

On Windows, `Qt6Network.dll`, `Qt6DBus.dll`, `Qt6OpenGL*.dll`, and `d3dcompiler_47.dll` are also pruned. On Linux they are kept conservative so `libqxcb.so` does not lose transitive links.

Output:

```text
dist/
  JobScraperDesktop/
    JobScraperDesktop.exe   # Windows GUI (console=False)
    js.exe                  # Windows interactive CLI
    jsw.exe                 # Windows windowless launcher for Task Scheduler
    JobScraperDesktop       # Linux GUI
    js                      # Linux CLI
    _internal/              # Single shared runtime directory
```

Smoke test:

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.\dist\JobScraperDesktop\JobScraperDesktop.exe --smoke-test --data-dir "$env:TEMP\js-desktop-smoke"
```

Linux:

```bash
QT_QPA_PLATFORM=offscreen ./dist/JobScraperDesktop/JobScraperDesktop --smoke-test --data-dir "$(mktemp -d)"
```

## Linux `libmagic1` bundling notes

`python-magic` loads `libmagic.so.1` via `ctypes.util.find_library("magic")` / `ctypes.CDLL("libmagic.so.1")` on Linux and reads `magic.mgc`. Both PyInstaller specs now include a best-effort Linux collector and runtime hook (`packaging/rthook_libmagic.py`):

1. When building on Linux (`ubuntu-22.04`), the spec stages `libmagic.so.1` and `magic.mgc` into `_internal/` if found on the runner.
2. At runtime, `rthook_libmagic.py` sets `MAGIC` to the bundled `magic.mgc` (unless `MAGIC` is already set) and preloads `_internal/libmagic.so.1`.
3. **Important:** Do **not** remove `sudo apt install libmagic1` from user docs until the resulting Linux archive is smoke-tested on a clean container/VM without `libmagic1` installed. Likewise, Linux Desktop requires Qt XCB runtime libraries (e.g. `libxcb-cursor0`, `libxkbcommon-x11-0`, `libegl1`) on minimal systems without a desktop environment.

## Release guards (`packaging/verify_archive.py`)

Both CI and local verification run `packaging/verify_archive.py`:

```powershell
python packaging/verify_archive.py --tag v0.1.1 --check-versions-only
python packaging/verify_archive.py --tag v0.1.1 --archive job-scraper-0.1.1-windows-x64.zip --kind cli
python packaging/verify_archive.py --tag v0.1.1 --archive job-scraper-desktop-0.1.1-windows-x64.zip --kind desktop
```

It fails if:

- The tag version drifts from `pyproject.toml` `[project].version` or `src/jobscraper/__init__.py` `__version__`.
- Any archive contains `.jobscraper/`, `*.db` (`*.db-wal`, `*.db-shm`, `*.sqlite*`), `secrets.json`, or `*.log`.
- A CLI archive contains any `PySide6`, `shiboken6`, or `Qt6` file/path.
- Expected executables (or `PySide6` for Desktop) are missing.

## Versioning

The release tag must match `__version__` in `src/jobscraper/__init__.py` and `project.version` in `pyproject.toml`.

Example: version `0.1.1` is released with tag `v0.1.1`. Archive filenames omit the leading `v` (e.g. `job-scraper-0.1.1-windows-x64.zip`).

## Release workflow

`.github/workflows/release.yml` triggers **only** on `push.tags: ["v*"]`.

It builds a 4-target matrix on Python 3.11:

| Job | Runner | Spec | Archive |
|---|---|---|---|
| `windows-x64-cli` | `windows-latest` | `packaging/jobscraper.spec` | `job-scraper-<ver>-windows-x64.zip` |
| `linux-x64-cli` | `ubuntu-22.04` | `packaging/jobscraper.spec` | `job-scraper-<ver>-linux-x64.tar.gz` |
| `windows-x64-desktop` | `windows-latest` | `packaging/jobscraper_desktop.spec` | `job-scraper-desktop-<ver>-windows-x64.zip` |
| `linux-x64-desktop` | `ubuntu-22.04` | `packaging/jobscraper_desktop.spec` | `job-scraper-desktop-<ver>-linux-x64.tar.gz` |

Each job:

1. Checks out the repository and validates tag version parity.
2. Installs dependencies (`dev,build` for CLI — no Qt; `dev,build-desktop` for Desktop).
3. Runs pytest (excluding `test_desktop_*.py` on Qt-free CLI jobs; full suite with `QT_QPA_PLATFORM=offscreen` on Desktop jobs).
4. Builds with PyInstaller.
5. Smoke-tests CLI (`--version`, `--help`, `init`, `status`, Windows `jsw.exe` log creation) and, on Desktop jobs, `QT_QPA_PLATFORM=offscreen JobScraperDesktop --smoke-test`.
6. Packages the archive and runs `packaging/verify_archive.py`.
7. Uploads the artifact; the final `release` job publishes all four archives to GitHub Releases.

The workflow uses `GITHUB_TOKEN`; no extra secrets are required.

### Release checklist

1. Update the version in `src/jobscraper/__init__.py` and `pyproject.toml`.
2. Run the full test suite (`python -m pytest -q`).
3. Run `git diff --check`.
4. Build and verify both Windows archives locally if packaging specs changed.
5. Commit the release changes and push the matching tag (`git tag -a vX.Y.Z -m "vX.Y.Z"` and `git push origin vX.Y.Z`).
6. Confirm all four matrix jobs and the `release` job pass.
7. Run the clean-machine checklist below on the downloaded assets.

Do not move or reuse a published tag. Fix issues in a new patch version.

## Portability & copy-paste upgrades

- Frozen executables resolve `.jobscraper/` **beside the executable** (never `cwd`). Pass `--data-dir` or set `JOBSCRAPER_DATA_DIR` to override.
- To upgrade an existing portable folder, copy your `.jobscraper/` folder into the newly extracted `JobScraper/` or `JobScraperDesktop/` directory (back up `.jobscraper/data.db` first). Schema migrations (e.g. v1 → v2 → v3) run automatically after a rolling backup.
- **Keyring `instance_id` portability:** `.jobscraper/instance_id` stores a non-secret random UUID used as the OS keyring service name (`jobscraper:<instance_id>`). Moving or copy-paste upgrading on the **same PC** preserves saved AI API keys without re-entry. Moving to a **different PC** requires re-entering the API key because OS keyrings do not roam between machines.
- **Moved folder schedule repair:** If you move a portable folder that has an installed OS schedule, open Desktop's Schedule view and click **Repair Schedule** (or run `js schedule install` from the new location).
- **Unsigned binaries:** Binaries are not code-signed, so Windows SmartScreen may warn on first launch (**More info > Run anyway** only from trusted releases).

## Clean-machine checklist

Test on machines without Python or the development environment.

### CLI (Windows & Linux)

- `js --version`, `js --help`
- Launch `js` from a **different** working directory (e.g. `%TEMP%` / `/tmp`) and verify `.jobscraper/` resolves **beside `js`**
- `js init`, `js status`
- `js auth` (confirm QR renders), `js channels`, `js fetch`, `js classify`
- `js schedule install`, `js schedule status`, `js schedule remove` (Windows: verify `jsw.exe` creates `.jobscraper\logs\console-output.log`)
- `js ui`
- Linux: test on a minimal container without `libmagic1` before dropping the `apt install libmagic1` doc line; verify glibc 2.35+ compatibility

### Desktop (Windows & Linux)

- Launch `JobScraperDesktop` from a shortcut / different working directory; verify `.jobscraper/` auto-initializes beside `JobScraperDesktop`
- Verify Onboarding Wizard appears on first launch and frameless window/resize/DPI render cleanly
- Verify SVG icons (spinbox arrows, combo chevrons, checkmarks) render in Dark and Warm Light themes
- Switch Language to Arabic (`ar`) and verify RTL layout direction and bidi Post rendering
- Verify `QT_QPA_PLATFORM=offscreen JobScraperDesktop --smoke-test --data-dir <temp>` exits `0` and creates DB v3
- Verify copy-paste upgrade of an existing `.jobscraper/` folder preserves Posts, Channels, WhatsApp session, and same-PC keyring API key
- Verify `Repair Schedule` updates the OS schedule after moving the folder
- Linux: verify required XCB runtime libs (e.g. `libxcb-cursor0`, `libxkbcommon-x11-0`, `libegl1`) and `libmagic1` status on a clean Ubuntu 22.04 container
- Confirm all four archives pass `packaging/verify_archive.py` with zero `.jobscraper/`, `*.db`, `secrets.json`, or `*.log` entries

## WhatsApp probe

The throwaway probe is `scripts/probe_whatsapp.py`. It is excluded from the package. Results are recorded in [probe-results.md](probe-results.md).
