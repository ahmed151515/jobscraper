# Portable folder layout, paths, keyring, and scheduler traps

Type: grilling
Status: resolved
Blocked by: none

## Question

The user requires the whole application (CLI + Desktop + `.jobscraper/`) to be **portable** — living in the same downloaded folder. What exact directory layout and behavior fixes every portability trap?

Concrete problems already verified in the codebase:
1. **`default_data_root()` uses `Path.cwd() / ".jobscraper"`** (`src/jobscraper/paths.py`), not the executable's directory. Launching Desktop from a shortcut, Start Menu, or autostart can make `cwd` equal `System32` or `$HOME`. What exact resolution order should apply for frozen bundles vs source installs vs explicit `--data-dir` / `JOBSCRAPER_DATA_DIR`?
2. **Read-only locations**: Linux AppImage FUSE mounts and Windows `Program Files` are not writable next to the binary. Confirm shipping **portable directory archives** (`.zip` on Windows, `.tar.gz` on Linux) and defining a clear fallback/error if the app folder is read-only.
3. **Moving the portable folder breaks two absolute-path references**:
   - `keyring_service_name()` in `src/jobscraper/secrets.py` hashes the resolved absolute path of `.jobscraper/` — moving the folder makes the saved OS keyring API key unreachable! Should the user be warned, re-keyed, or given an optional portable key warning? (Remember `ADR-0007`: no silent plain-text fallback.)
   - OS Task Scheduler / systemd units store absolute paths to `jsw.exe` / `js` and `--data-dir`. How should Desktop detect a stale/moved path and offer a one-click `Repair Schedule`?
4. **Shared folder vs separate folders**: should CLI and Desktop share ONE portable folder (containing `js`, `jsw.exe`, `JobScraperDesktop`, `_internal/`, and `.jobscraper/`), OR ship as two separate downloadable archives that can point to a shared `.jobscraper/`?
5. **Upgrading without wiping data**: how should release archives be structured so extracting a new version doesn't overwrite or bury `.jobscraper/`?

## Answer

- **Data directory resolution order:**
  1. Explicit `--data-dir` flag or `JOBSCRAPER_DATA_DIR` env var (or user-selected data folder in Desktop settings).
  2. In **frozen portable bundles** (`getattr(sys, "frozen", False)`): `Path(sys.executable).resolve().parent / ".jobscraper"` — so launching via a Desktop shortcut, Start Menu, autostart, or another terminal `cwd` ALWAYS resolves to the portable app folder, never `Desktop` or `System32`.
  3. In **source installs**: keep existing `Path.cwd() / ".jobscraper"` behavior.
  4. If the portable folder is read-only (e.g., `Program Files` or `/usr/bin`), show a clear warning asking the user to move the portable folder to a writable path or pick a writable data directory.
- **Portable archive contents (4 builds):**
  - **CLI Windows / Linux**: lean portable archive containing only `js` (+ `jsw.exe` on Windows) and `_internal/`.
  - **Desktop Windows / Linux**: portable directory archive containing `JobScraperDesktop`, `js`, (+ `jsw.exe` on Windows), and shared `_internal/` so CLI and Desktop share one runtime and one `.jobscraper/` folder without duplicating size. No read-only AppImage / `Program Files` installer as primary distribution.
  - Release archives **never** include `.jobscraper/`, `data.db`, `whatsapp-session.db`, or `secrets.json`.
- **Moving the portable folder on the same machine — keyring fix:**
  - Replace the path-hash keyring service name in `src/jobscraper/secrets.py` with a non-secret random `instance_id` UUID stored inside `.jobscraper/` (e.g., `.jobscraper/instance_id` or a field in `config.json`), so `jobscraper:<instance_id>` survives folder moves/copy-paste upgrades on the **same PC** without ever writing plain-text keys to disk (`ADR-0007` compliant).
  - Include one-time backward-compatible lookup/migration from the legacy path-hashed keyring entry so existing users don't lose saved keys.
  - When moved to a **different PC**, show a friendly prompt to re-enter the API key into the new OS keyring (and note explicitly in Settings that the API key lives in the OS Credential Store, not inside `.jobscraper/`).
- **Moving the portable folder — OS scheduler repair:**
  - On Desktop startup (and in Schedule view), compare the installed OS task/systemd unit's executable and `--data-dir` paths against the current portable path. If mismatched, show a warning banner with a one-click **Repair Schedule** action.
- **First-launch auto-`init` & copy-paste upgrades:**
  - Desktop automatically creates `.jobscraper/`, `config.json`, and `data.db` on first launch if missing (no manual `js init` needed) and opens the Onboarding Wizard.
  - If an existing `.jobscraper/` is pasted into a new release folder, Desktop detects it, takes a rolling backup before any schema migration (v2 → v3), and opens all existing data untouched.
  - CLI `js init` stays unchanged.
