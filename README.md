# Job Scraper (`js`)

Local WhatsApp Channel job collector and review UI.

- Fetch Posts from Channels you already follow.
- Filter by keywords or an OpenAI-compatible AI endpoint.
- Review Matched Posts in a local web UI.
- No sending, no live listener, no Node sidecar.

## Requirements

- Python 3.11+
- Windows x64 or glibc Linux x64/arm64
- A WhatsApp account that follows the Channels you want to collect

`neonize==0.5.2` is pinned. The deleted/contentless Post crash fixed in
0.5.2 is covered by the Phase 0 probe; see `docs/probe-results.md`.

## Install from source

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e .
```

Linux:

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
```

## Prebuilt Windows build

A one-directory Windows build is produced with PyInstaller:

```powershell
pyinstaller --noconfirm packaging/jobscraper.spec
.\dist\JobScraper\js.exe --version
```

Use `.\dist\JobScraper\js.exe` in place of `js` in the commands below. Keep the
whole `JobScraper` directory together; `_internal` contains the native neonize
library.

## First run

```powershell
js init
js auth
js channels
js filter set --include "backend,full stack,laravel"
js fetch
js ui
```

`js auth` prints a terminal QR. Scan it from WhatsApp on the phone that follows
the target Channels. The session is stored in `.jobscraper/whatsapp-session.db`
and is reused by `js channels` and `js fetch`; those commands never print a QR.

Run `js` with no command to see every command with a short explanation.

`js channels` lists only Channels the account already follows. In a terminal it
opens a multi-select checkbox: Up/Down move, Space toggles, A toggles all, I
inverts, Enter saves, Ctrl+C cancels. Selection is stored locally. The tool
cannot consume an invite link or follow a Channel.

## Commands

```text
js init
js auth
js channels [--enable INDEX|JID ...] [--disable INDEX|JID ...] [--all|--none]

js filter set --include "backend,full stack"
js filter edit
js filter mode keywords|ai
js filter ai --prompt "..."
js filter ai --edit
js filter show

js config set fetch.interval_minutes 15
js config set classify.when on_fetch|manual
js config set ai.base_url "http://127.0.0.1:11434/v1"
js config set ai.model "qwen2.5:7b"
js config set ai.timeout_seconds 180
js config set ai.api_key -          # read key from stdin
js config show
js config validate
js config edit
js config path

js fetch
js classify
js schedule install|status|print|remove
js ui [--host 127.0.0.1] [--port 8765]
js status
js --version
```

`js config` with no subcommand explains every setting, its allowed values, its
default, and the command that changes it. `js config show` prints the effective
settings as JSON.

`ai.timeout_seconds` controls how long one AI request may take. The default is
180 seconds and the allowed range is 5-600. Raise it when a local model needs
more time for a batch.

`js fetch` stores Posts and can run classification immediately when
`classify.when = on_fetch`. It prints the active Filter mode and whether
classification will run. Set it to `manual` to leave Posts Pending until you
run `js classify`. Fetching does not require a Filter; classification does.

## Schedule

`js schedule install` creates a native user-level schedule for `js fetch`:

- Windows: Task Scheduler task `Job Scraper Fetch`
- Linux: systemd user timer `jobscraper-fetch.timer` (or use the cron line from
  `js schedule print`)

The interval comes from `fetch.interval_minutes` (5-1440, default 15). To change
it:

```powershell
js config set fetch.interval_minutes 30
js schedule install
```

Changing the interval does not silently modify the OS schedule; run
`js schedule install` again to apply it. `js schedule status` reports the
configured interval and a mismatch.

The schedule runs only `js fetch`. If `classify.when = manual`, no AI model is
started by the schedule.

Scheduled runs start without a console, so their progress is written to
`.jobscraper/logs/console-output.log` instead of the terminal. Use
`js schedule status` for the last result and `js status` for the last Fetch.

## Data

By default everything lives in `.jobscraper/` in the folder where you run `js`:

```text
.jobscraper/
  config.json
  secrets.json
  data.db
  whatsapp-session.db
  logs/
  locks/
  backups/
```

Override with `--data-dir PATH` or `JOBSCRAPER_DATA_DIR`. If an older
`%APPDATA%\JobScraper` (Windows) or `~/.local/share/jobscraper` (Linux) folder
exists, it is imported once into a project folder that has no session yet. A
project folder contains `.git`, `pyproject.toml`, or `AGENTS.md`. Import never
overwrites existing files. In a Git repository, `.jobscraper/` must be ignored
first; otherwise the import is skipped.

Back up `config.json` and `data.db`. Do not copy `whatsapp-session.db` or
`secrets.json` into a repository.

## Status and UI

`js status` shows counts, last runs, Channel cursors, errors, and the installed
scheduler state.

`js ui` serves a local review page on `127.0.0.1:8765` by default. Tabs:
Unreviewed, Rejected, Failed, Reviewed. Pending Posts are shown as a count and a
warning; the UI never classifies and never starts a subprocess.

## Development

```powershell
.\.venv\Scripts\python -m pytest -q
```

The throwaway probe is `scripts/probe_whatsapp.py`. It is excluded from the
package.
