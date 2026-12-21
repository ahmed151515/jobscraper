# Building Job Scraper

This page covers the development environment, tests, PyInstaller builds, and release packaging. For normal use, see [README.md](../README.md).

## Requirements

- Python 3.11+
- Windows x64 or Linux x64
- Linux: `libmagic1` (`sudo apt install libmagic1`)
- The pinned dependencies from `pyproject.toml`, including `neonize==0.5.2`

## Development setup

Windows:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev,build]"
.\.venv\Scripts\python -m pytest -q
```

Linux:

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev,build]"
.venv/bin/python -m pytest -q
```

`dev` installs pytest. `build` installs the pinned PyInstaller version.

## Run the CLI from source

After an editable install:

```powershell
js --version
js --help
```

On Linux the virtual-environment script is `.venv/bin/js`.

## Build a one-directory bundle

```powershell
python -m PyInstaller --noconfirm --clean packaging/jobscraper.spec
```

Output:

```text
dist/
  JobScraper/
    js.exe          # Windows interactive CLI
    jsw.exe         # Windows windowless launcher for Task Scheduler
    js              # Linux
    _internal/
```

The build is one-directory on purpose. `neonize` loads a native DLL/SO at runtime; one-file extraction adds startup cost and complicates loading native libraries. Keep the whole `JobScraper` directory together when distributing it.

Smoke-test the bundle:

```powershell
.\dist\JobScraper\js.exe --version
.\dist\JobScraper\js.exe --help
```

Linux:

```bash
./dist/JobScraper/js --version
./dist/JobScraper/js --help
```

## Versioning

The release tag must match `__version__` in `src/jobscraper/__init__.py` and the `project.version` in `pyproject.toml`.

Example: version `0.1.0` is released with tag `v0.1.0`.

## Release workflow

`.github/workflows/release.yml` runs when a tag matching `v*` is pushed.

It uses a matrix of:

- `windows-latest`
- `ubuntu-22.04` (older glibc baseline)
- Python 3.11

Each job:

1. Checks out the repository.
2. Installs dependencies with `pip install -e ".[dev,build]"`.
3. Runs `pytest -q`.
4. Reads the version from the tag.
5. Builds with PyInstaller.
6. Smoke-tests `--version`, `--help`, `init`, and `status`.
7. Produces an archive.

Assets:

```text
job-scraper-vX.Y.Z-windows-x64.zip
job-scraper-vX.Y.Z-linux-x64.tar.gz
```

A final job downloads both artifacts and publishes a GitHub Release with generated notes.

The workflow uses the repository `GITHUB_TOKEN`; no extra release secret is required. The AI key is never needed during the build or smoke tests.

### Release checklist

1. Update the version in `src/jobscraper/__init__.py` and `pyproject.toml`.
2. Run the full test suite.
3. Run `git diff --check`.
4. Build and smoke-test locally if the packaging files changed.
5. Commit the release changes.
6. Create and push the matching tag:

   ```bash
   git tag -a v0.1.0 -m "v0.1.0"
   git push origin v0.1.0
   ```

7. Confirm both matrix jobs and the release job pass.
8. Download both assets and run the clean-machine checklist below.

Do not move or reuse a published tag. If a release is broken after publication, fix it and publish a new patch version.

## Prebuilt archive notes

- The Windows archive contains `JobScraper\js.exe`, `JobScraper\jsw.exe` (windowless scheduled fetch), and `_internal`.
- The Linux archive contains `JobScraper/js` plus `_internal`.
- Linux users need `libmagic1`.
- The Linux build targets Ubuntu 22.04 / glibc 2.35+.
- The binaries are unsigned. Windows SmartScreen may warn on first launch.
- The current release produces portable archives, not a Windows installer.

## Upgrading an existing instance (v1 → v2 schema)

Existing WhatsApp-only instances do **not** need to delete their database:

1. Keep your `.jobscraper/` directory intact (take a backup of `.jobscraper/data.db` first).
2. Replace `js.exe`, `jsw.exe`, and `_internal/` (or `js` and `_internal/` on Linux) with the new release files.
3. On the next command or fetch, Job Scraper upgrades `data.db` atomically from schema v1 to v2, preserving all existing Channels, Posts, Classifications, Reviews, Fetch runs, and Classify runs.
4. Wuzzuf stays **disabled** by default. Opt in with `js sources enable wuzzuf`.
5. If you only want Egyptian jobs, add `"countries": ["EG"]` under `sources.wuzzuf` in `.jobscraper/config.json`. See [wuzzuf-prefilters.md](wuzzuf-prefilters.md) for all optional pre-filter keys and how to clear the Wuzzuf cursor to re-scan recent listings.

## Clean-machine checklist

Test on a machine without Python or the development environment.

Windows:

- `js.exe --version`
- `js.exe --help`
- `js.exe init`
- `js.exe status`
- `js.exe auth` — confirm the QR appears
- `js.exe channels`
- `js.exe fetch`
- `js.exe classify`
- `js.exe schedule install`
- `js.exe schedule status`
- `js.exe schedule remove`
- `js.exe ui`

Linux:

- Same commands with `JobScraper/js`
- Confirm `libmagic1` is the only extra runtime dependency
- Confirm the binary starts on the oldest supported glibc target

Also check that the archives contain no `.jobscraper/`, `secrets.json`, database, or log files.

## WhatsApp probe

The throwaway probe is `scripts/probe_whatsapp.py`. It is excluded from the package. Results are recorded in [probe-results.md](probe-results.md).

The probe covers the `neonize==0.5.2` behavior that the application depends on, including contentless/deleted Posts. Do not put real account identifiers or session data in the repository.
