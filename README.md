# Job Scraper

Collect job posts locally from **WhatsApp Channels** you follow and **Wuzzuf**, filter them with keywords or AI, and triage matches in a portable **Desktop App** or the CLI.

> **Secondary WhatsApp number recommended.** WhatsApp access uses the unofficial `neonize` client and is **fetch-only** (never sends messages, never runs a live listener). No account is needed for Wuzzuf.

## Key features

- **Local-first & portable** — Single `.jobscraper/` folder beside the executable (SQLite + `config.json`, no cloud server). Copy-paste upgrades keep your data and OS-keyring API key intact on the same PC.
- **Multi-source collection** — Fetch from followed WhatsApp Channels and Wuzzuf (with structured pre-filters and per-source deduplication).
- **Keyword or AI filtering** — Include-only keywords, OpenAI-compatible HTTP APIs (including Ollama), or local CLI coding agents (`claude`, `codex`, `opencode`, `agy`). Sends the full job post and full prompt without truncation.
- **Desktop App & CLI** — Portable `PySide6` Desktop App (Dark, Warm Light, System themes; English & Arabic RTL; closes completely on `✕` with no tray daemon or notifications), plus standalone CLI and read-only browser fallback (`js ui`).
- **Triage & scheduling** — Separate **Applied** and **Dismissed** review outcomes, full-text search, `js mcp` bridge for interactive agents, and native OS fetch scheduling (Windows Task Scheduler / Linux `systemd --user`).

## Download & run

Grab a portable archive from GitHub Releases (no installer; keep the extracted folder together):

| Platform | Desktop + CLI (recommended) | Lean CLI only (no Qt) |
|---|---|---|
| Windows x64 | `job-scraper-desktop-X.Y.Z-windows-x64.zip` | `job-scraper-X.Y.Z-windows-x64.zip` |
| Linux x64 | `job-scraper-desktop-X.Y.Z-linux-x64.tar.gz` | `job-scraper-X.Y.Z-linux-x64.tar.gz` |

- **Windows:** Extract to a writable folder and launch `JobScraperDesktop\JobScraperDesktop.exe` (or `JobScraper\js.exe`). Unsigned builds may trigger SmartScreen (**More info → Run anyway** for trusted releases).
- **Linux (Ubuntu 22.04+):** Install `libmagic1` (and Qt XCB libraries for Desktop — see [docs/building.md](docs/building.md#requirements)), extract, and run `JobScraperDesktop/JobScraperDesktop` (or `JobScraper/js`).

### From source (Python 3.11+)

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[desktop]"   # omit [desktop] for CLI only
.\.venv\Scripts\js-desktop.exe
```

## Quick start

**Desktop App**

Launch `JobScraperDesktop`. First run creates `.jobscraper/` automatically and opens a 3-step onboarding wizard (storage check → Wuzzuf / WhatsApp QR → initial filter mode). Theme and language live inside **Settings**.

**CLI**

```powershell
js init
js auth                          # optional: link WhatsApp via terminal QR
js channels                      # select followed WhatsApp Channels
js sources enable wuzzuf         # optional: enable Wuzzuf
js filter set --include "backend,python,.net,c#"
js fetch
js ui                            # read-only browser view on 127.0.0.1:8765
```

For AI mode, run `js ai` to choose a backend (`api`, `claude`, `codex`, `opencode`, `agy`), discover models, and save an API key in the OS keyring (`JOBSCRAPER_AI_API_KEY` overrides it). Run `js config set classify.when manual` to control quota usage.

## Common commands

| Command | Purpose |
|---|---|
| `js-desktop` | Open the Desktop App (source install) |
| `js fetch [--source whatsapp\|wuzzuf]` | Collect new posts |
| `js classify` | Classify Pending and Failed posts |
| `js filter` | Inspect or switch keyword / AI filter mode |
| `js ai` | Interactive AI backend, model, and keyring picker |
| `js sources` / `js channels` | Toggle Wuzzuf or followed WhatsApp Channels |
| `js schedule install\|status\|print\|remove` | Manage native OS fetch schedule |
| `js mcp` / `js posts` | Narrow stdio MCP server / JSON bridge for coding agents |
| `js ui` | Read-only local web review UI |
| `js status` | Counts, last runs, cursors, and schedule status |

Run `js <command> --help` for full options.

## Upgrading & safety

- **Upgrading:** Extract the new release and copy your existing `.jobscraper/` folder into it. Database migrations run automatically after a rolling backup; legacy **Reviewed** posts migrate to **Applied**.
- **Moving folders:** Your API key stays linked on the **same PC** via `.jobscraper/instance_id`. On a new PC, re-enter it. After moving, click **Repair Schedule** in Desktop (or rerun `js schedule install`).
- **Keep private:** Never commit, share, or cloud-sync `.jobscraper/whatsapp-session.db` or any legacy `.jobscraper/secrets.json`.
- **AI privacy:** Only AI mode sends post text outside your machine. Use a local endpoint (e.g., Ollama) to keep everything offline.

## Documentation

- [docs/building.md](docs/building.md) — development setup, PyInstaller builds, Linux libraries, and release checks
- [GLOSSARY.md](GLOSSARY.md) — domain terms (Posts, Review outcomes, Sources, Filters)
- [docs/adr/](docs/adr/) — architectural decisions
