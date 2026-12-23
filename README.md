# Job Scraper (`js`)

Job Scraper collects job Posts from WhatsApp Channels you already follow, filters them locally, and shows the matches in a local review page.

It is fetch-only. It never sends WhatsApp messages, never runs a live listener, and never asks you to create an account.

> **Use a secondary WhatsApp number if possible.** The tool uses an unofficial WhatsApp client. Fetch-only access lowers the risk but does not remove it. See [Safety and limitations](#safety-and-limitations).

## What it does

- Fetches new Posts from the Channels you enable.
- Stores Posts, classifications, and review state locally in SQLite.
- Filters Posts with keywords or an OpenAI-compatible AI endpoint.
- Shows Matched Posts in a local browser UI.
- Can run `js fetch` on a native Windows or Linux schedule.

Data is stored locally. There is no shared server and no remote database. AI mode is the one exception: it sends Post text to the endpoint you configure.

## What it does not do

- It does not send messages or reply to anyone.
- It does not listen for live messages.
- It does not follow Channels or use invite links.
- It does not classify or connect to WhatsApp from the review UI.
- It does not reclassify old Posts when you change the Filter.

## How it works

1. `js fetch` connects as a linked WhatsApp device and stores new Posts from enabled Channels.
2. Classification marks each Post as **Matched**, **Rejected**, or **Failed**. Unclassified Posts stay **Pending**.
3. `js ui` opens a local page where Matched Posts can be reviewed.

Fetching and classification are separate. `js fetch` can classify immediately, or it can leave Posts Pending until you run `js classify`.

## Requirements

| Use case | Requirements |
|---|---|
| Prebuilt Windows CLI or Desktop | Windows x64 |
| Prebuilt Linux CLI | Linux x64, `libmagic1` (until clean-container bundling is verified); targets Ubuntu 22.04 / glibc 2.35+ |
| Prebuilt Linux Desktop | Linux x64, `libmagic1`, and Qt XCB libs (e.g. `libxcb-cursor0`, `libxkbcommon-x11-0`, `libegl1`); targets Ubuntu 22.04 / glibc 2.35+ |
| Source install | Python 3.11+ on Windows or Linux |
| WhatsApp | An account that already follows the Channels you want to collect |

`neonize==0.5.2` is pinned. The tool reads Channels; it does not add them.

## Install

### Prebuilt release (recommended)

Download the latest release for your platform from GitHub Releases. Each version tag publishes **four portable archives** (without `v` in the filename):

| Archive | Contents |
|---|---|
| `job-scraper-X.Y.Z-windows-x64.zip` | Lean CLI (`JobScraper\js.exe`, `jsw.exe`, `_internal\`) — no Qt |
| `job-scraper-X.Y.Z-linux-x64.tar.gz` | Lean CLI (`JobScraper/js`, `_internal/`) — no Qt |
| `job-scraper-desktop-X.Y.Z-windows-x64.zip` | Desktop + CLI sharing one `_internal\` (`JobScraperDesktop\JobScraperDesktop.exe`, `js.exe`, `jsw.exe`, `_internal\`) |
| `job-scraper-desktop-X.Y.Z-linux-x64.tar.gz` | Desktop + CLI sharing one `_internal/` (`JobScraperDesktop/JobScraperDesktop`, `js`, `_internal/`) |

**Windows**

1. Download `job-scraper-desktop-X.Y.Z-windows-x64.zip` (or the lean CLI `job-scraper-X.Y.Z-windows-x64.zip`).
2. Extract it to a writable folder.
3. Run `JobScraperDesktop\JobScraperDesktop.exe` (or `JobScraper\js.exe`).

**Linux**

1. Download `job-scraper-desktop-X.Y.Z-linux-x64.tar.gz` (or the lean CLI `job-scraper-X.Y.Z-linux-x64.tar.gz`).
2. Extract it to a writable folder.
3. Install `libmagic1` if it is missing (and Qt XCB runtime libs for Desktop):
   ```bash
   sudo apt install libmagic1
   # Desktop only (X11/XCB):
   sudo apt install libegl1 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 \
     libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 \
     libxcb-shape0 libxcb-xinerama0 libxcb-xfixes0
   ```
   Linux archives attempt to bundle `libmagic.so.1` + `magic.mgc` via a `MAGIC` runtime hook, but keep `libmagic1` installed until clean-container verification confirms zero system dependency.
4. Run `JobScraperDesktop/JobScraperDesktop` (or `JobScraper/js`).

Keep the whole `JobScraper` or `JobScraperDesktop` directory together. `_internal` contains the Python runtime and native libraries (`neonize`, and `PySide6-Essentials` in Desktop builds).

**Portability & upgrading (copy-paste):**
- Frozen bundles store and read `.jobscraper/` **beside the executable** (never the shell working directory), unless overridden with `--data-dir` or `JOBSCRAPER_DATA_DIR`.
- To upgrade, extract the new release folder and copy your existing `.jobscraper/` folder into it (back up `.jobscraper/data.db` first). Schema migrations run automatically after a rolling backup.
- Your saved AI API key is stored in the OS credential store under `.jobscraper/instance_id` (`jobscraper:<instance_id>`), so moving or copy-paste upgrading on the **same PC** preserves the key automatically. On a **different PC**, re-enter the API key because OS keyrings do not roam across machines.
- If you move the portable folder on Windows/Linux, reopen Desktop or run `js schedule install` to update the OS schedule to the new executable path.
- **Unsigned binaries:** The executables are not code-signed, so Windows SmartScreen may show a warning on first launch (**More info > Run anyway** only if downloaded from a trusted release). There is no installer yet.

### From source

Windows:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e .
.\.venv\Scripts\js.exe --version
```

Linux:

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/js --version
```

The examples below use `js`. For a prebuilt build, replace it with `.\JobScraper\js.exe` on Windows or `./JobScraper/js` on Linux.

## First setup

Run these commands in the folder where you want `.jobscraper/` to live.

### 1. Create local data

```powershell
js init
```

This creates `.jobscraper/`, `config.json`, and `data.db`. It is safe to run again.

### 2. Link WhatsApp

```powershell
js auth
```

A QR code appears in the terminal. On the phone that follows the target Channels, open **WhatsApp > Linked devices > Link a device** and scan it.

The session is saved in `.jobscraper/whatsapp-session.db` and reused by `js channels` and `js fetch`. Those commands do not print a QR.

### 3. Choose Channels

```powershell
js channels
```

Only Channels the account already follows are listed. Use the checkbox UI:

- `Up` / `Down` move
- `Space` toggles
- `A` toggles all
- `I` inverts
- `Enter` saves
- `Ctrl+C` cancels

The tool cannot follow a new Channel. Follow it in WhatsApp first, then rerun `js channels`.

You can also select non-interactively:

```powershell
js channels --all
js channels --none
js channels --enable 1 3
js channels --disable 2
```

### 4. Set a Filter

Keyword mode is the default:

```powershell
js filter set --include "backend,python,.net,c#"
```

A Post is Matched when **any** keyword appears as a whole word or phrase. Matching is case-insensitive. Keyword matching ignores URLs.

### 5. Fetch Posts

```powershell
js fetch
```

The first fetch may take longer because it collects recent Posts from each Channel. `js fetch` prints the active Filter mode and whether classification will run.

### 6. Open the review page

```powershell
js ui
```

Open <http://127.0.0.1:8765> in your browser. Press `Ctrl+C` in the terminal to stop the server.

## Filtering

The Filter is either keyword mode or AI mode. The two modes are exclusive.

### Keyword mode

```powershell
js filter set --include "backend,python,.net,c#"
js filter mode keywords
js filter edit
js filter show
```

Keyword mode is include-only. There is no exclude list, so broad terms such as `software development` can admit roles you do not want. Use specific role and technology terms.

If the current mode is AI, `js filter set` saves the keywords but keeps AI active. Run `js filter mode keywords` to switch.

### AI mode

AI mode sends the configured prompt and Post text to an OpenAI-compatible endpoint.

```powershell
js filter ai --prompt "Match backend software roles using Python, .NET, or C#. Reject other roles."
js config set ai.base_url "http://127.0.0.1:11434/v1"
js config set ai.model "qwen2.5:7b"
js filter mode ai
```

Optional:

```powershell
js config set ai.timeout_seconds 180
js config set ai.api_key -
```

- `ai.timeout_seconds` is the time allowed for one request. Range 5-600; default 180.
- `js config set ai.api_key -` reads the key from stdin and stores it in `.jobscraper/secrets.json`.
- `JOBSCRAPER_AI_API_KEY` overrides the saved key. `js config show` and `js status` never print it.
- Use `js filter ai --edit` to edit a long prompt in your editor.

`classify.when` controls when classification runs:

```powershell
js config set classify.when manual
js classify
```

- `on_fetch` (default): `js fetch` classifies new Posts immediately.
- `manual`: new Posts stay Pending until `js classify`.

For a slow local model or a paid endpoint, `manual` is usually the better choice.

### Classification rules

- Only Pending and Failed Posts are classified.
- Failed Posts are retried on the next classification run.
- Existing Matched and Rejected Posts are never reclassified when the Filter changes.
- If AI returns an error for a batch, those Posts become Failed and are retried later.

## Review Posts

`js ui` serves a local page on `127.0.0.1:8765` by default.

| Tab | Shows |
|---|---|
| Unreviewed | Matched Posts you have not acknowledged |
| Rejected | Posts the Filter rejected (read-only) |
| Failed | Posts whose classification failed (read-only) |
| Reviewed | Matched Posts you have acknowledged |

In **Unreviewed**, the **Reviewed** button acknowledges a Post. In **Reviewed**, **Undo** moves it back. Rejected and Failed Posts cannot be reviewed.

Pending Posts are not a tab. The UI shows a Pending count and a warning; run `js classify` to process them. The UI never classifies, never connects to WhatsApp, and never starts a subprocess.

The server is local-only by default. Do not bind it to a public interface unless you understand the risk.

## Schedule automatic fetches

```powershell
js schedule install
js schedule status
js schedule print
js schedule remove
```

`js schedule install` creates a native user-level schedule for `js fetch`:

- Windows: Task Scheduler task `Job Scraper Fetch`
- Linux: systemd user timer `jobscraper-fetch.timer`, or use the cron line from `js schedule print`

The interval comes from `fetch.interval_minutes` (5-1440, default 15):

```powershell
js config set fetch.interval_minutes 30
js schedule install
```

Changing the interval in config does **not** silently rewrite the OS schedule. Run `js schedule install` again to apply it. `js schedule status` reports the configured interval and any mismatch.

The schedule runs only `js fetch`. If `classify.when = manual`, the schedule will not start an AI model.

Scheduled runs start without a console (`JobScraper\jsw.exe` for prebuilt Windows builds, `pythonw.exe` for source installs), so their progress goes to `.jobscraper/logs/console-output.log`. Use `js schedule status` for the last result and `js status` for the last fetch. If upgrading from `v0.1.0`, rerun `js schedule install` to switch the task from `js.exe` to `jsw.exe`.

## Data

By default, frozen bundles store everything in `.jobscraper/` **beside the executable** (even when launched from a shortcut or another working directory). Source installs use `.jobscraper/` in the current working directory. `config.json` is the single source of truth for settings; SQLite stores data only.

| Path | Purpose |
|---|---|
| `config.json` | Non-secret settings: interval, classification timing, Filter, AI endpoint, desktop theme/language, web bind |
| `instance_id` | Non-secret random ID used to scope OS keyring entries across portable folder moves on the same PC |
| `secrets.json` | Legacy plain-text AI API key file (if migrated, delete after confirming keyring storage) |
| `data.db` | Posts, classifications, review outcomes, and run history |
| `whatsapp-session.db` | Linked WhatsApp session |
| `logs/` | Logs and scheduled-run console output |
| `locks/` | Process locks |
| `backups/` | Local backups |

Override the location with `--data-dir PATH` or `JOBSCRAPER_DATA_DIR`.

Back up `config.json` and `data.db` while the app is not running. Do **not** copy `whatsapp-session.db` or `secrets.json` into Git, cloud sync, or a shared backup. Treat the session file like a password.

If an older `%APPDATA%\JobScraper` (Windows) or `~/.local/share/jobscraper` (Linux) folder exists, it is imported once into a project folder that has no session yet. Import never overwrites existing files. In a Git repository, `.jobscraper/` must be ignored first; otherwise the import is skipped.

## Status

```powershell
js status
```

`js status` shows Pending and Matched counts, last fetch and classify runs, Channel cursors, errors, and the installed scheduler state.

## Command reference

| Command | Purpose |
|---|---|
| `js init` | Create `.jobscraper/`, `config.json`, and `data.db` |
| `js auth` | Link WhatsApp with a terminal QR |
| `js channels` | Enable or disable followed Channels |
| `js filter` | Show or change the Filter |
| `js fetch` | Fetch new Channel Posts |
| `js classify` | Classify Pending and Failed Posts |
| `js ui` | Run the local review UI |
| `js schedule` | Install, inspect, print, or remove the fetch schedule |
| `js config` | Explain or change settings |
| `js status` | Show counts, runs, Channel progress, and errors |
| `js --version` | Show the version |

Run `js` with no command to see the full command list, or `js <command> --help` for one command's options. With no subcommand, `js filter` shows the current Filter, `js config` explains every setting, and `js schedule` shows schedule status.

## Troubleshooting

| Problem | What to try |
|---|---|
| QR code does not appear | Run `js auth` in a real terminal, not a redirected or captured stream. Try again; the QR is short-lived. |
| No Channels are listed | Follow the Channels in WhatsApp first, then rerun `js channels`. The tool cannot follow them for you. |
| New Posts stay Pending | Run `js classify`. If it refuses, check `js filter show` and complete the Filter. |
| Classification reports Failed | Run `js status` and check the AI endpoint, model, API key, and timeout. Rerun `js classify` to retry. |
| AI is very slow | Use `js config set classify.when manual`, raise `ai.timeout_seconds`, or use a smaller/local model. |
| Linux reports missing `libmagic` | Install it: `sudo apt install libmagic1`. |
| Windows SmartScreen warning | The binaries are unsigned. Choose **More info > Run anyway** only if you downloaded them from the release you trust. |
| Schedule interval looks wrong | Run `js schedule status`; after changing `fetch.interval_minutes`, run `js schedule install` again. |
| Scheduled fetch has no terminal output | Read `.jobscraper/logs/console-output.log`. Scheduled runs have no console. |
| UI port is already in use | Run `js ui --port 8766`. |

## Safety and limitations

- `neonize` is an unofficial WhatsApp Web client. WhatsApp may restrict accounts that use unofficial clients or automated access. Fetch-only mode reduces risk but does not guarantee account safety.
- Use a secondary WhatsApp number if possible. A restriction on the main number can affect contacts, chats, and WhatsApp-based account recovery.
- Do not share the terminal QR or `.jobscraper/whatsapp-session.db`.
- Do not put `.jobscraper/` in Git, OneDrive, Dropbox, or another cloud-synced folder.
- The review UI is local-only. Do not expose it to a public network.
- AI mode sends the configured prompt and Post text to the endpoint you choose. Use a local endpoint if you do not want Post content sent elsewhere.

## Development

See [docs/building.md](docs/building.md) for the development environment, tests, PyInstaller build, release workflow, and clean-machine checklist.

Quick checks:

```powershell
python -m pytest -q
python -m PyInstaller --noconfirm packaging/jobscraper.spec
```

## More documentation

- [GLOSSARY.md](GLOSSARY.md) — terms used by the tool
- [docs/probe-results.md](docs/probe-results.md) — WhatsApp probe results
- [docs/building.md](docs/building.md) — build and release details
- [init_plan.md](init_plan.md) — product specification and roadmap
