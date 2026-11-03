# Job Scraper (`js`) - Python Implementation Plan

Version 1.5 - 2026-11-01

Status: Phase 0 PASSED on 2026-10-28 against a real Channel; see `docs/probe-results.md`. Design revised to split fetch from classify, move runtime settings to `config.json`, and add scheduler install/status/remove. Core implementation is complete: CLI, config, SQLite, auth/channels, fetch, keyword/AI classification, local UI, native schedule install/status/print/remove, real WhatsApp test, 92 passing tests, and a Windows PyInstaller one-directory build. Remaining: clean-VM packaging tests, Windows installer, and final cleanup.

This revision supersedes v1.4. The `js sync` command is removed. Collection is `js fetch`; classification is `js classify`. `js fetch` classifies only when `classify.when = on_fetch`. The UI never classifies.

## 0. Decision Summary

- **Product:** Job Scraper, a local-first WhatsApp Channel Post collector, filter, and review UI.
- **User model:** one person, one PC, one local instance. No accounts, shared server, or shared database.
- **WhatsApp access:** fetch-only. No live listener.
- **Client:** Python with `neonize==0.5.2`, pinned exactly.
- **Collection:** `js fetch` fetches enabled Channels.
- **Classification:** `js classify` classifies Pending and Failed Posts. It never connects to WhatsApp.
- **Automatic classification:** controlled by `classify.when`:
  - `on_fetch` (default): `js fetch` classifies after fetching.
  - `manual`: `js fetch` only stores Posts; the user runs `js classify`.
- **Schedule:** native OS task runs `js fetch` every `fetch.interval_minutes` (5-1440, default 15).
- **Settings:** `config.json` is the single source of truth. SQLite stores data only.
- **Storage:** SQLite, with a separate WhatsApp session database.
- **Filter:** one filter per user. Keyword mode (include-only, any-match) or AI mode (separate prompt). Modes are exclusive.
- **Review UI:** local web UI with Unreviewed, Rejected, Failed, and Reviewed tabs, plus a Pending warning.
- **Packaging:** prebuilt binaries are the final phase.
- **Read-only:** the tool never sends WhatsApp messages.

## 1. Purpose and Scope

**Purpose.** Job Scraper stores Posts from WhatsApp Channels the user already follows, classifies them against one Filter, and shows Matched Posts in a local review page. Fetching and classification are separate operations so the user can fetch cheaply and run classification when they choose.

**In scope (v1)**

- Link one WhatsApp account as a companion device by QR code in the terminal.
- Show the Channels the account already follows. Enable or disable Channels for collection.
- Fetch Posts from enabled Channels on demand or on a schedule.
- Store text and media captions. Skip Posts with no text.
- Deduplicate the same Post across several Channels.
- Classify Pending and Failed Posts with keywords or an OpenAI-compatible endpoint, on demand or immediately after fetch.
- Show a Pending count and warning in the UI. The UI never starts classification.
- Show Matched, Rejected, Failed, and Reviewed Posts.
- Mark Matched Posts as Reviewed, and undo Reviewed.
- Keep old classifications unchanged when the Filter changes.
- Install, inspect, and remove a native OS fetch schedule.
- Run on Windows and Linux without an open terminal.
- Ship prebuilt binaries at the end.

**Out of scope (v1)**

- Live listening, `MessageEv`, `newsletter_subscribe_live_updates`, subscription renewal, or heartbeat.
- Node.js, Baileys, or any sidecar process.
- Following, adding, or joining Channels. Only already-followed Channels are supported.
- Sending WhatsApp messages.
- Personal chats and groups.
- Images or videos without a caption; OCR.
- Multiple users, accounts, profiles, or a shared server.
- Reclassifying old Posts when the Filter changes.
- Exclude keywords, all-match mode, or a query language.
- Reviewing or manually retrying Rejected and Failed Posts.
- A Classify button or filter editor in the web UI.
- QR login in the web UI.
- macOS.
- Push notifications.

## 2. Confirmed Decisions

| Topic | Decision |
| --- | --- |
| Display name | Job Scraper |
| CLI command | `js` |
| Package / import | Distribution `job-scraper`; import package `jobscraper`; console alias `jobscraper` |
| Python | 3.11+ |
| Platforms | Windows x64; glibc Linux x64 / arm64 |
| WhatsApp library | `neonize==0.5.2` exact |
| WhatsApp session | Separate `whatsapp-session.db`, managed by `neonize` |
| Collection | `js fetch`, fetch-only |
| Classification | `js classify`, independent process, no WhatsApp |
| Auto classify | `classify.when` = `on_fetch` (default) or `manual` |
| Schedule | `js schedule install`; interval from `config.json` |
| Config | `config.json` is the single source of truth |
| Secrets | Optional `secrets.json`; environment overrides |
| Storage | Built-in `sqlite3`, no ORM, WAL |
| Filter | One filter, keyword or AI, exclusive |
| Keyword matching | Include-only, any-match, word boundaries, phrases |
| AI backend | One OpenAI-compatible HTTP client; covers Ollama |
| Dedup | SHA-256 of normalized text; raw text stored for display |
| Post / Channel | Many-to-many through `post_channels` |
| Statuses | `pending`, `matched`, `rejected`, `failed` |
| Review | `reviewed_at` on Matched Posts only |
| UI | Local web UI, loopback only, four tabs plus Pending warning |
| Scheduler | Windows Task Scheduler; Linux systemd user timer or cron fallback |
| Packaging | PyInstaller `--onedir`; final phase |

`neonize` has no Alpine/musl wheel. Use Debian/Ubuntu or another glibc distribution for Linux. Supported wheels cover Windows x64/arm64, glibc Linux x64/arm64, and macOS; macOS is out of scope for v1.

## 3. Why Fetch-Only

Verified `neonize` 0.5.2 support:

| Capability | Support | v1 use |
| --- | --- | --- |
| `get_subscribed_newletters()` | Yes | List already-followed Channels |
| `get_newsletter_messages(jid, count, before)` | Yes | Fetch Posts and paginate |
| `extract_text()` | Yes | Plain text, extended text, image/video/document captions |
| `newsletter_subscribe_live_updates()` | Yes, metadata only | Not used. It reports views/reactions/forwards, not new Post content |
| `MessageEv` for new Channel Posts | Possible, unproven | Not used |
| Deleted/contentless Posts | Fixed in 0.5.2 | Skip safely; Phase 0 passed |
| `neonize` 0.6.0 | Not on PyPI | Do not use |

Why this is the best v1:

- Fetching is confirmed and returns the text we need.
- Live new-Post delivery through `MessageEv` is not proven. Building v1 around it is unnecessary risk.
- Live metadata is irrelevant to job filtering.
- Fetching and classification have different costs and failure modes; separating them lets the user fetch often and run a local model only when wanted.
- The scheduled task only fetches. If `classify.when = manual`, the schedule never loads the AI model.
- It works on a PC or a headless server.
- Live delivery can be added later without changing the database, classifier, or UI.

## 4. Architecture

```text
                         +----------------+
                         |  js CLI        |
                         +--------+-------+
                                  |
              +-------------------+-------------------+
              |                   |                   |
       +------v------+     +------v------+     +------v------+
       | Fetch       |     | Classify    |     | Web UI      |
       | service     |     | service     |     |             |
       +--+-------+--+     +------+------+     +------+------+
          |       |               |                   |
  +-------v--+  +-v--------+      |                   |
  | WhatsApp |  | SQLite   |<-----+-------------------+
  | adapter  |  | database |
  +----+-----+  +----------+
       |
  +----v-----+
  | neonize  |
  | 0.5.2    |
  +----------+
```

Components:

1. **CLI (`js`)**: parses commands, loads config, opens locks, and calls the services. It does not contain SQL or `neonize` details.
2. **WhatsApp adapter**: owns one `NewClient`, handles QR, connection events, Channel listing, and page fetching. It returns application dataclasses, never raw protobuf objects.
3. **Database**: owns SQLite schema, migrations, transactions, and queries. It never imports `neonize` or the classifier.
4. **Fetch service**: the only component that uses both the WhatsApp adapter and the database.
5. **Classifier**: keyword matcher or OpenAI-compatible HTTP client. Reads and writes classifications in SQLite. It never imports the WhatsApp adapter.
6. **Web UI**: reads and reviews Posts. It never connects to WhatsApp, never imports the classifier, and never starts `js classify`.

No listener process exists. `js fetch`, `js classify`, and `js ui` are separate processes. `js fetch` closes WhatsApp before any automatic classification. The UI can run while fetch or classify is running.

## 5. Package Layout

```text
jobscraper/
├── pyproject.toml
├── src/jobscraper/
│   ├── __init__.py
│   ├── cli.py              # argparse commands and wiring
│   ├── paths.py            # data dirs, file paths, permissions
│   ├── config.py           # config.json, secrets.json, validation, fingerprint
│   ├── models.py           # Channel, FetchedPost, FetchedPage, classifications
│   ├── db.py               # sqlite3 connections, migrations, queries
│   ├── migrations/
│   │   └── 001_initial.sql
│   ├── hashing.py          # normalization and SHA-256
│   ├── whatsapp.py         # neonize adapter and WhatsAppSession
│   ├── fetch.py            # fetch orchestration
│   ├── filtering.py        # keyword matcher
│   ├── ai.py               # OpenAI-compatible client and response parser
│   ├── classify.py         # classify orchestration
│   ├── scheduler.py        # install/status/print/remove
│   ├── status.py           # status queries and formatting
│   ├── web/
│   │   ├── app.py          # ThreadingHTTPServer and routes
│   │   ├── templates/
│   │   └── static/
│   └── assets/
├── scripts/
│   └── probe_whatsapp.py   # throwaway Phase 0 probe
└── tests/
```

Dependencies:

- `neonize==0.5.2`
- `questionary>=2.0` (multi-select Channel picker)
- `filelock`
- `pytest` (development only)

Use built-ins for everything else: `sqlite3`, `hashlib`, `json`, `urllib`, `subprocess`, `http.server`, `threading`, `argparse`.

Entry points:

```toml
[project.scripts]
js = "jobscraper.cli:main"
jobscraper = "jobscraper.cli:main"
```

`jobscraper` remains an alias because Linux already has a `js` JavaScript shell in some environments.

## 6. Data Model

### Paths

By default the data folder is project-local, `.jobscraper/` in the directory
where `js` runs. This keeps the session, database, config, and logs together.

```text
<job folder>/.jobscraper/
```

Override with `--data-dir PATH` or `JOBSCRAPER_DATA_DIR`. A legacy
`%APPDATA%\JobScraper` (Windows) or `~/.local/share/jobscraper` (Linux) folder is
imported once into a project folder that has no session yet.

Contents:

```text
config.json
secrets.json            # optional API key, mode 600
data.db
whatsapp-session.db
logs/
locks/
  fetch.lock
  classify.lock
  whatsapp.lock
backups/
```

`whatsapp-session.db` is never opened by application code. It contains full companion-device credentials. Back up `data.db` and `config.json`; exclude `whatsapp-session.db` and `secrets.json`.

### Runtime Settings

`config.json` is the single source of truth for non-secret settings. It is not duplicated in SQLite.

```json
{
  "schema_version": 1,
  "fetch": {
    "interval_minutes": 15
  },
  "classify": {
    "when": "on_fetch"
  },
  "filter": {
    "mode": "keywords",
    "keywords": ["backend", "full stack"],
    "ai_prompt": "",
    "version": 1,
    "fingerprint": "sha256:..."
  },
  "ai": {
    "base_url": "http://127.0.0.1:11434/v1",
    "model": "qwen2.5:7b"
  },
  "web": {
    "host": "127.0.0.1",
    "port": 8765
  }
}
```

Rules:

- `fetch.interval_minutes`: integer, 5-1440, default 15.
- `classify.when`: `on_fetch` or `manual`, default `on_fetch`.
- `filter.mode`: `keywords` or `ai`.
- `filter.keywords`: JSON array of strings. Empty means not configured.
- `filter.ai_prompt`: string. Empty means not configured in AI mode.
- `filter.version`: integer, starts at 1, increments when the effective filter changes.
- `filter.fingerprint`: `sha256:` over canonical mode, sorted keywords, and prompt. Manual file edits that change the fingerprint increment the version on load.
- `ai.base_url` and `ai.model`: strings.
- `ai.timeout_seconds`: integer, 5-600, default 180.
- `web.host`: default `127.0.0.1`; `web.port`: default 8765.

`secrets.json`:

```json
{"ai_api_key": "..."}
```

API key precedence:

1. CLI flag where applicable.
2. `JOBSCRAPER_AI_API_KEY`.
3. `secrets.json`.
4. No key.

`js config show` and `js status` never print the key. `secrets.json` is mode `600` where the OS supports it.

Config writes are atomic: write a temporary file in the same directory, flush, then replace. Invalid edits keep the old file. `js config edit` validates after the editor exits. `js config set` validates before writing.

### SQLite Settings

- `PRAGMA journal_mode=WAL`
- `PRAGMA foreign_keys=ON`
- `PRAGMA busy_timeout=5000`
- `PRAGMA synchronous=NORMAL`
- Short-lived connection per operation.
- No global connection shared across threads.
- Explicit `BEGIN IMMEDIATE` for writes.
- Timestamps are UTC Unix seconds.
- Schema version tracked with `PRAGMA user_version`.
- Migrations are idempotent SQL files.

### Tables

```text
app_state(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
)

channels(
    jid TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    last_server_id INTEGER NOT NULL DEFAULT 0,
    last_fetched_at INTEGER,
    last_error TEXT,
    created_at INTEGER NOT NULL
)

posts(
    hash TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    first_seen_at INTEGER NOT NULL,
    reviewed_at INTEGER
)

post_channels(
    post_hash TEXT NOT NULL REFERENCES posts(hash) ON DELETE CASCADE,
    channel_jid TEXT NOT NULL REFERENCES channels(jid) ON DELETE CASCADE,
    server_id INTEGER NOT NULL,
    first_seen_at INTEGER NOT NULL,
    PRIMARY KEY (post_hash, channel_jid)
)

classifications(
    post_hash TEXT PRIMARY KEY REFERENCES posts(hash) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN ('pending', 'matched', 'rejected', 'failed')),
    reason TEXT,
    mode TEXT CHECK (mode IN ('keywords', 'ai')),
    model TEXT,
    filter_version INTEGER,
    error TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    classified_at INTEGER
)

fetch_runs(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at INTEGER NOT NULL,
    finished_at INTEGER,
    status TEXT NOT NULL CHECK (status IN ('running', 'ok', 'error')),
    channels_total INTEGER NOT NULL DEFAULT 0,
    channels_ok INTEGER NOT NULL DEFAULT 0,
    channels_failed INTEGER NOT NULL DEFAULT 0,
    new_posts INTEGER NOT NULL DEFAULT 0,
    error TEXT
)

classify_runs(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at INTEGER NOT NULL,
    finished_at INTEGER,
    status TEXT NOT NULL CHECK (status IN ('running', 'ok', 'error')),
    total INTEGER NOT NULL DEFAULT 0,
    matched INTEGER NOT NULL DEFAULT 0,
    rejected INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    error TEXT
)
```

Indexes:

- `idx_classifications_status ON classifications(status)`
- `idx_posts_reviewed_at ON posts(reviewed_at)`
- `idx_posts_first_seen_at ON posts(first_seen_at DESC)`
- `idx_post_channels_channel ON post_channels(channel_jid)`
- `idx_fetch_runs_started ON fetch_runs(started_at DESC)`
- `idx_classify_runs_started ON classify_runs(started_at DESC)`

`app_state` is only for UI state such as `last_opened_at`. It is not a settings store.

### Status Meaning

- `pending`: stored, not classified yet.
- `matched`: satisfies the Filter.
- `rejected`: does not satisfy the Filter.
- `failed`: classification could not be completed. Retried by the next classification run.

`reviewed_at` is only set for `matched` Posts. Rejected and Failed Posts are read-only in the UI.

## 7. WhatsApp Integration

### Client Lifecycle

Use:

```python
NewClient(str(session_db), uuid="jobscraper")
```

The session path and uuid behavior passed Phase 0. Keep the `uuid` stable.

`connect()` blocks until the Go context is stopped. It must run in a worker thread. Use `WhatsAppSession`:

1. Register the QR callback before connecting.
2. Register `ConnectedEv`, `DisconnectedEv`, and `LoggedOutEv`.
3. Start `connect()` in a non-daemon worker thread.
4. Wait for `ConnectedEv` or a fatal event.
5. Call `get_me()`.
6. Yield the client.
7. In `finally`, call `client.stop()` and join the worker.

Rules:

- Only one Python thread calls `get_subscribed_newletters`, `get_newsletter_messages`, and `get_me`.
- Callbacks only set `threading.Event` values or error objects.
- Callbacks never open SQLite or write data.
- `stop()` is used to close the client. `disconnect()` alone does not stop the blocking `connect()` call.
- `js auth` prints the terminal QR and waits without a timeout.
- `js channels` and `js fetch` disable QR output, use a 30-second connection timeout, and instruct the user to run `js auth` on failure.
- `connect()` calls an FFmpeg availability check. Phase 0 confirmed text-only fetching works without FFmpeg; media operations remain unavailable.
- `js classify` and `js ui` never import this module.

### Listing Channels

```python
client.get_subscribed_newletters()
```

The method name contains the exact typo `newletters`. Use it as written.

For each result, store:

- JID as text, ending in `@newsletter`.
- Channel name from `ThreadMeta.Name.Text`.
- `enabled` only if the user selected it.

No `follow_newsletter`, no `get_newsletter_info_with_invite`, and no add-by-invite flow.

### Fetching Posts

```python
client.get_newsletter_messages(
    jid,
    count=50,
    before=MessageServerID(cursor),
)
```

`before=0` requests the latest page. `before=oldest_server_id` requests older Posts. Phase 0 confirmed newest-first ordering and exclusive `before`.

For each `NewsletterMessage`:

- Read `MessageServerID` as an integer.
- Skip if `Message` is absent. This is the deleted/contentless case fixed in 0.5.2.
- Extract text with `extract_text(item.Message)`.
- Skip empty text.
- Convert to `FetchedPost` with Channel JID, server ID, text, and fetch time.
- Always include every server ID in the page metadata so the Channel cursor advances even when the Post is textless or a duplicate.

`NewsletterMessage` has no timestamp field; it contains only `MessageServerID`, view/reaction metadata, and an optional `Message` content. Store the fetch time as `first_seen_at` in v1. The UI orders by `first_seen_at DESC` and shows "First seen", not a claimed WhatsApp posting time. If a reliable timestamp is found later, add a nullable `posted_at`; v1 does not depend on it.

### Cursor and Pagination

Per Channel:

```text
first fetch:
    fetch the latest page (50 Posts)
    save it
    set last_server_id to the largest server ID seen
    set last_fetched_at to the fetch time

later fetch:
    fetch the latest page
    store only Posts with server_id > last_server_id
    continue to older pages until a page contains a server ID
        <= last_server_id, or no more messages arrive
    stop early if a page has fewer than 50 items
    set last_server_id to the largest server ID seen
    set last_fetched_at to the fetch time
```

The cursor advances for textless Posts and duplicates. This prevents repeatedly fetching the same contentless Post.

No full historical backfill in v1. The first fetch stores the latest 50 Posts per Channel. Later fetches page back until the previous cursor is reached, with a safety limit of 100 pages. If that limit is hit, record a Channel error, leave `last_server_id` unchanged, and do not silently skip the gap; `js status` shows the backlog.

### Error Handling

- Persist a page only after it is fully fetched. Update `last_server_id` only after the catch-up loop reaches the old cursor or finishes; a failed page must not skip older Posts.
- A per-Channel fetch error is recorded in `channels.last_error` and `fetch_runs`; continue with the next Channel. Clear `last_error` after a successful fetch.
- A login, logout, or session error aborts the WhatsApp phase. The user must run `js auth`.
- Wait 2-3 seconds between Channels.
- Catch per-Channel exceptions; do not let one broken Channel stop the entire run.

## 8. Fetch and Classify

### Fetch

`js fetch` steps:

1. Acquire `fetch.lock`. If another fetch is running, print a message and exit `0`; an overlapping schedule is expected and is not a failure.
2. Open `data.db`.
3. Acquire `whatsapp.lock`.
4. Start `WhatsAppSession` without QR output.
5. For each enabled Channel, fetch pages and save them in one transaction per page.
6. Close WhatsApp.
7. Record the `fetch_runs` row.
8. Release `whatsapp.lock` and `fetch.lock`.
9. If `classify.when = on_fetch`, run the classification phase. If `manual`, leave Posts pending and stop.

Fetch does not require a configured Filter. If no Filter is configured, Posts remain `pending`; `js fetch` prints a warning. With `on_fetch`, missing Filter configuration does not fail the fetch; it only skips classification.

If `on_fetch` classification is requested and another classification is already running, print a warning and leave Posts pending. Do not wait indefinitely.

Exit codes:

- `0`: fetch completed, or another fetch already held `fetch.lock`, or classification was skipped because it was already running or the Filter is missing.
- `1`: fatal authentication, database, or `whatsapp.lock` error.

### Classify

`js classify` steps:

1. Acquire `classify.lock`. If another classification is running, print a message and exit `0`.
2. Load and validate `config.json`.
3. Require a complete Filter:
   - Keyword mode: non-empty keyword list.
   - AI mode: non-empty prompt and valid AI base URL/model.
4. Open `data.db`.
5. Select `pending` and `failed` Posts, newest first.
6. Classify in batches and update each Post transactionally.
7. Record the `classify_runs` row.
8. Release `classify.lock`.

`classify.when` only controls whether `js fetch` calls this phase. `js classify` is always available and always uses the current Filter.

Exit codes:

- `0`: classification completed, or another classification already held `classify.lock`. Individual batch failures are recorded as `failed` and do not change the exit code.
- `1`: missing/invalid Filter or AI config, database error, or other fatal error.

Failed Posts are retried by the next `js classify` or `on_fetch` run. There is no manual retry button.

### Locks

- `fetch.lock`: only `js fetch`.
- `whatsapp.lock`: `js auth`, `js channels`, and the WhatsApp phase of `js fetch`.
- `classify.lock`: only `js classify` and the automatic classification phase of `js fetch`.

Lock order for `js fetch` with `on_fetch`:

1. Acquire and release `fetch.lock` around the fetch.
2. Acquire and release `whatsapp.lock` around the WhatsApp session.
3. Acquire and release `classify.lock` around classification.

Never hold `whatsapp.lock` while classifying. The UI never acquires any of these locks.

## 9. Filter and Classification

### Keyword Mode

- One include list.
- Any keyword matches.
- Case-insensitive.
- Word boundaries: `java` must not match `javascript`.
- Phrases are supported, for example `full stack`.
- Unicode NFKC, case folding, whitespace collapse, and basic Arabic normalization.
- Ignore URLs before matching.
- Text and captions only.
- No exclude keywords, no all-match mode, no regex, no query language.

An empty keyword list means the Filter is not configured. `js classify` refuses to run. `js fetch` still stores Posts as pending.

Matched reason: list the matching keywords. Rejected reason: `no include keyword matched`.

### AI Mode

AI mode ignores keywords. It uses `filter.ai_prompt` as the criteria.

- OpenAI-compatible `POST {base_url}/chat/completions`.
- Base URL examples: `https://api.openai.com/v1`, `http://127.0.0.1:11434/v1`.
- Request body: `model`, `temperature: 0`, `messages`.
- Batch up to 10 Posts; truncate each Post to 1,500 characters.
- Ask for strict JSON:

```json
{
  "results": [
    {"index": 1, "match": true, "reason": "Backend role"},
    {"index": 2, "match": false, "reason": "Not a job"}
  ]
}
```

- Parse the response content. Strip Markdown code fences. Require one result for every index in `1..N`, with a boolean `match` and a string `reason`.
- Missing, duplicate, out-of-range, malformed, HTTP, timeout, or authentication errors mark the whole batch `failed`; increment `attempts`; retry on the next classification run.
- Use `response_format={"type": "json_object"}` only if the provider supports it. The prompt must work without it.
- Never log the API key.
- No keyword pre-filter and no hybrid mode.

`js config set ai.base_url ...` and `js config set ai.model ...` configure the endpoint. `js config set ai.timeout_seconds ...` sets the per-request timeout (5-600 seconds, default 180). `js config set ai.api_key` reads from stdin or `JOBSCRAPER_AI_API_KEY`; the key is stored in `secrets.json`, not `config.json`.

When the user switches to AI mode with `js filter mode ai`, print a notice if `classify.when = on_fetch`:

```text
AI mode is active. classify.when = on_fetch, so every fetch will call the AI model.
For a local model or cost control, run:
  js config set classify.when manual
  js classify
```

### Filter Changes

- Any effective change to keywords, AI prompt, or mode increments `filter.version`.
- Existing `matched` and `rejected` classifications stay unchanged.
- `pending` and `failed` Posts use the current Filter on retry.
- No `js reclassify` command.
- Switching to AI Mode requires a non-empty prompt and valid AI configuration.
- Switching to Keyword Mode requires a non-empty keyword list.
- Keywords are retained when switching to AI; the prompt is retained when switching back.
- Manual edits to `config.json` are detected by fingerprint and increment `filter.version` on next load.

### Filter Editor

- `js filter edit` opens `$VISUAL` or `$EDITOR`; Windows falls back to Notepad; Linux falls back to `nano`, then `vi`.
- One keyword per line. Blank lines are ignored.
- `js filter set --include "backend,full stack"` is the quick non-interactive form.
- `js filter ai --edit` opens the multi-line AI prompt editor.
- `js filter ai --prompt "..."` is the quick non-interactive form.
- Empty input is rejected and the previous Filter is kept.
- Unchanged input does not increment `filter.version`.
- The web UI has no Filter editor.

## 10. Web UI

`js ui` starts a local server from `web.host`/`web.port` (default `127.0.0.1:8765`). Use `ThreadingHTTPServer` and server-rendered HTML with minimal JavaScript. No Node build.

Four tabs:

| Tab | Query |
| --- | --- |
| Unreviewed | `status = 'matched' AND reviewed_at IS NULL` |
| Rejected | `status = 'rejected'` |
| Failed | `status = 'failed'` |
| Reviewed | `status = 'matched' AND reviewed_at IS NOT NULL` |

Header:

- Show `Pending: N` even though Pending is not a tab.
- If `N > 0`, show:
  `N Posts are waiting for classification. Run js classify in a terminal.`

Behavior:

- Newest first; 50 Posts per page.
- Tab counts and Pending count refresh every 30 seconds.
- Reviewed button appears only in Unreviewed.
- Undo appears only in Reviewed.
- Rejected and Failed are read-only; show reason or error.
- Failed is retried automatically by the next classification run. No manual retry action.
- Show source Channel names from `post_channels`.
- Show the classification reason.
- Arabic/English RTL support with `dir="auto"`.
- Render Post content with `textContent`, never `innerHTML`.
- Empty state and error state for each tab.
- No Classify button.
- No QR, settings, or Filter editor.
- No authentication; bind loopback by default.
- `js ui` never imports the WhatsApp adapter or classifier, never starts a subprocess, and never acquires a lock.

Optional `--host` and `--port` exist for headless use. The default remains loopback; there is no authentication.

## 11. CLI

```text
js init
js auth
js channels

js filter set --include "backend,full stack,laravel"
js filter edit
js filter mode keywords|ai
js filter ai --prompt "..."
js filter ai --edit
js filter show

js config set fetch.interval_minutes 15
js config set classify.when on_fetch|manual
js config set ai.base_url "http://127.0.0.1:11434/v1"
js config set ai.model "qwen2.5:7b"
js config show
js config validate
js config edit
js config path

js fetch
js classify

js schedule install
js schedule status
js schedule print
js schedule remove

js ui [--host 127.0.0.1] [--port 8765]
js status
js --version
```

No `js sync`, no `js listen`, no `js reclassify`, no `js channels --add`, no `--exclude`, and no `--match all`.

`js init` creates the data directory, `config.json`, `secrets.json` placeholder if needed, and initializes `data.db`.

`js channels` connects, lists already-followed Channels, and lets the user enable or disable them. It preserves `last_server_id` and `last_fetched_at`.

`js config set` supports dotted keys and validates values. `js config edit` opens the file in an editor and validates after saving. `js config path` prints the absolute path. `js config show` prints effective settings with the API key redacted.

`js status` shows:

- Last fetch time and status.
- Last classification time and status.
- Per-Channel progress and last error.
- Counts: pending, matched unreviewed, matched reviewed, rejected, failed.
- Filter mode and filter version.
- `classify.when`, fetch interval, and scheduler state.
- AI base URL and model (never the key).
- Failed classification errors.

## 12. Scheduler

`js schedule` implements Option B: explicit install, status, print, and remove. It never modifies the OS silently when config changes.

### Install

`js schedule install` reads `fetch.interval_minutes` from `config.json` (5-1440, default 15).

Windows:

- Task name: `Job Scraper Fetch`.
- Runs `js fetch` with the absolute executable path and working directory.
- Hidden, no terminal.
- `StartWhenAvailable = true`.
- `MultipleInstances = IgnoreNew`.
- Runs as the current user, no admin required.
- Default: only when the user is logged on. Document the stored-password option for logged-off/headless runs.
- Implement with PowerShell ScheduledTasks cmdlets or a generated task XML; avoid fragile `schtasks` quoting.

Linux:

- User units `~/.config/systemd/user/jobscraper-fetch.service` and `.timer`.
- `OnUnitActiveSec` uses the configured interval; `Persistent=true`.
- `systemctl --user daemon-reload`, enable, and start the timer.
- For headless runs, document `loginctl enable-linger $USER`.
- Print a cron fallback `*/N * * * *`.

Install is idempotent: re-running updates the existing task/unit.

### Status

`js schedule status` reports:

- Installed or not installed.
- Configured interval from `config.json`.
- Interval in the installed task/unit.
- Command path.
- Mismatch warning: "Config says N minutes; installed task uses M. Run `js schedule install`."
- On Windows, read the scheduled task; on Linux, read the unit/timer or `systemctl --user`.

### Print

`js schedule print` is read-only. It prints the exact command, task XML, systemd units, or cron line without changing the system.

### Remove

`js schedule remove` deletes only the `Job Scraper Fetch` task or `jobscraper-fetch` user units. It does not delete data.

Changing `fetch.interval_minutes` writes config and prints:

```text
Run `js schedule install` to apply the new interval.
```

Manual `js fetch` always runs; the interval only controls the scheduler.

## 13. Phase 0 - Live WhatsApp Probe

Phase 0 PASSED on Windows, 2026-10-28. See `docs/probe-results.md` for the full command log, evidence, warnings, and redacted JIDs.

The throwaway probe is `scripts/probe_whatsapp.py`. It is not part of the package. It confirmed:

1. Fresh Python 3.11 virtual environment with `neonize==0.5.2`.
2. Terminal QR auth and session persistence across restarts.
3. `get_subscribed_newletters()` listing the followed Channel.
4. `get_newsletter_messages()` returning plain text, extended text, and an image caption.
5. `before` pagination returning older Posts and stopping.
6. Duplicate suppression across repeated fetches.
7. A deleted/contentless Post (`Message=False`) did not crash; the probe skipped it.
8. `stop()` returned cleanly and the process exited.

The keyword matcher was not run; it is deferred to Phase 5. The probe is strictly read-only; test Posts were published manually from the phone.

## 14. Implementation Phases

### Phase 1 - Skeleton, Paths, and Config

- Create `pyproject.toml`, `src/jobscraper/`, and entry points.
- Add `paths.py` with Windows/Linux data directories, `config.json`, `secrets.json`, `data.db`, session DB, logs, locks, and backups.
- Add config load/validate/atomic write and filter fingerprint.
- Add `js init`, `js --help`, and `js --version`.
- Add logging.

Acceptance: `js init` creates the directory tree and valid default `config.json`; `js --version` works; no WhatsApp connection is attempted.

### Phase 2 - Database

- Add SQL migrations and schema initialization.
- Add `app_state`, `fetch_runs`, and `classify_runs`.
- Add WAL, foreign keys, busy timeout, and explicit transactions.
- Add `filelock` locks.
- Add unit tests for migrations, config validation, fingerprint/version, and permissions.

Acceptance: an empty database initializes; migrations run twice safely; manual config edits increment `filter.version`; concurrent UI writes do not raise unhandled `database is locked`.

### Phase 3 - Auth and Channels

- Implement `js auth` with terminal QR and session persistence.
- Implement `js channels` listing and enable/disable selection.
- Enforce `whatsapp.lock`.
- Refuse `js channels` when no saved session exists.
- Do not add follow/add-by-invite behavior.

Acceptance: session survives restart; selections persist; existing progress is preserved.

### Phase 4 - Fetch

- Implement `WhatsAppSession` and page fetching.
- Implement cursor pagination.
- Implement normalized hashing and cross-Channel deduplication.
- Implement `post_channels`, cursor updates, and `fetch_runs`.
- Enforce `fetch.lock` and `whatsapp.lock`.
- Close WhatsApp before any classification.
- Leave Posts pending; do not classify in this phase.

Acceptance: second fetch inserts zero duplicates; textless Posts advance the cursor; deleted Posts do not crash; a broken Channel does not abort the run; fetch works with no Filter configured.

### Phase 5 - Keyword Classification

- Implement normalization and include-only any-match matching.
- Implement word boundaries, phrases, and URL stripping.
- Implement `js classify` for `pending` and `failed` Posts.
- Refuse classification when the keyword list is empty.
- Implement `classify.when` behavior in `js fetch`.
- Record reason and filter version.

Acceptance: `java` does not match `javascript`; Arabic/English fixtures pass; empty Filter refuses classification but does not block fetch; `manual` leaves Posts pending; `on_fetch` classifies.

### Phase 6 - AI Mode

- Implement the OpenAI-compatible client.
- Implement the batch prompt and strict JSON parser.
- Implement mode switching and configuration checks.
- Mark failures as `failed`, increment attempts, and retry on the next classification run.
- Ensure the API key is never logged.

Acceptance: mocked API success/failure paths pass; switching modes does not reclassify old Posts; missing configuration refuses `js classify` but not `js fetch`; `js filter mode ai` prints the `on_fetch` notice.

### Phase 7 - Web UI

- Implement the four tabs, counts, pagination, polling, review, and undo.
- Add the Pending count and warning; no Classify button.
- Show reasons, errors, and source Channels.
- Keep Rejected and Failed read-only.
- Render safely with `textContent`.
- Bind from `web.host`/`web.port`, default `127.0.0.1`.

Acceptance: review moves a Post to Reviewed; undo restores it; pending count updates; no classifier or subprocess is invoked; XSS fixture renders as text; no WhatsApp import in the UI process.

### Phase 8 - Scheduler and Status

- Implement `js schedule install`, `status`, `print`, and `remove`.
- Implement Windows Task Scheduler and Linux systemd user timer.
- Implement `js status` with fetch/classify run history and scheduler state.
- Verify the scheduled `js fetch` catches up after sleep.
- Verify interval mismatch reporting.
- Verify `MultipleInstances=IgnoreNew` behavior.

Acceptance: no terminal is needed; install is idempotent; status reports the configured and installed intervals; remove deletes only Job Scraper's task/unit; the scheduled command runs `js fetch`, not `js classify`.

### Phase 9 - Tests and Documentation

- Unit tests: normalization, hash dedup, matcher, config fingerprint/version, AI parser, cursor, review transitions, migrations.
- Integration tests: fake WhatsApp adapter, temporary SQLite, stub AI endpoint.
- Add tests for fetch/classify separation and the `on_fetch`/`manual` matrix.
- Update `GLOSSARY.md`: Fetch, Classify, Pending warning, Config, Schedule; remove Sync/Listener/Heartbeat.
- Update ADR 0003 for `js fetch` and `js schedule`.
- Update ADR 0005 for `js fetch`.
- Update ADR 0006 for `js classify` and `classify.when`.
- Add an ADR for `config.json` as the settings source of truth.
- Add an ADR for the fetch/classify split if the rationale is not covered by ADR 0003/0005.
- Update this plan if Phase 0 changes a verified detail.

Acceptance: the test suite passes; docs agree with the implementation; no stale `js sync` references remain.

### Phase 10 - Prebuilt Binaries

- Build with PyInstaller `--onedir`, including the `neonize` native library.
- Windows: Inno Setup installer and portable ZIP.
- Linux: `.tar.gz` and AppImage if practical.
- Add a GitHub Actions release workflow (`.github/workflows/release.yml`).
- Test on clean Windows and Linux VMs without Python installed.

Acceptance: `js init`, `js auth`, `js fetch`, `js classify`, `js schedule install`, and `js ui` work on a clean machine; session and data paths are correct.

## 15. Testing Strategy

- **Unit tests:** hashing, normalization, matcher, config validation, fingerprint/version, AI response parser, cursor logic, review transitions, migrations.
- **Integration tests:** fake WhatsApp adapter, temporary SQLite, local HTTP stub for the AI API.
- **Behavior tests:** `on_fetch` vs `manual`; fetch without Filter; classify refuses without Filter; Pending warning; lock conflicts.
- **Scheduler tests:** print output, interval validation, install/status/remove with mocked OS commands, mismatch detection.
- **UI tests:** tab queries, review/undo, read-only tabs, Pending count, XSS-safe rendering, Arabic/English layout, no classifier import.
- **Packaging tests:** clean VM, no Python, native `neonize` library loads.

Fixtures:

- Arabic and English job Posts.
- Non-job Posts.
- Cross-posted identical text from two Channels.
- Text with `java` and `javascript`.
- Phrase `full stack`.
- Empty text and captionless media.
- Deleted/contentless Post.
- Malformed AI response.
- `<script>alert(1)</script>` Post.
- Config with manual filter edits.

## 16. Security and Reliability

- **Account risk:** WhatsApp does not officially support this client. Use a secondary account if possible. The tool is read-only and never sends messages.
- **Session isolation:** `whatsapp-session.db` contains full companion keys. Restrict it to the OS user. Do not back it up or commit it.
- **API key:** prefer `JOBSCRAPER_AI_API_KEY`; optional `secrets.json` is mode `600`. Never log it.
- **Config safety:** validate before atomic replace; invalid edits keep the previous file; schedule commands never embed secrets.
- **Prompt injection:** Channel Posts are untrusted. The AI has no tools; output is parsed as data and never executed. False classifications remain possible.
- **No callback writes:** Go callbacks only set events. All SQLite writes happen on the command thread.
- **No concurrent WhatsApp sessions:** `whatsapp.lock` covers `js auth`, `js channels`, and `js fetch`.
- **No overlapping fetches:** `fetch.lock` covers `js fetch`.
- **No overlapping classifications:** `classify.lock` covers `js classify` and automatic classification.
- **SQLite concurrency:** WAL, short transactions, `busy_timeout`, retry on busy. The UI may review while fetch or classify runs.
- **Deleted Posts:** pin 0.5.2; skip absent `Message`; advance the cursor.
- **Failure visibility:** Failed classification rows show the error; `js status` summarizes. Per-Channel fetch failures are recorded in `fetch_runs` and `channels.last_error`.
- **UI isolation:** no classifier, no subprocess, no WhatsApp, no locks.
- **Backups:** back up `data.db` and `config.json`; exclude the WhatsApp session and `secrets.json`.

## 17. Out of Scope

- Live listener, `MessageEv`, `newsletter_subscribe_live_updates`, subscription renewal, heartbeat.
- Node/Baileys sidecar.
- Following or adding Channels.
- Sending messages.
- Multi-user, accounts, shared server, shared database.
- Exclude/all-match/regex/query language.
- Reclassification.
- Reviewing Rejected or Failed Posts.
- Classify button or filter editor in the UI.
- QR in the UI.
- Image/video OCR.
- macOS.
- Push notifications.

## 18. Definition of Done

- Phase 0 probe passes on Windows, and on Linux before release.
- `js init` creates a valid config and database.
- `js auth` persists a session and never prints QR during `js fetch`.
- `js channels` persists enable/disable selections.
- `js fetch` fetches enabled Channels, deduplicates, and catches up after sleep.
- `js fetch` works without a Filter and leaves Posts pending.
- `on_fetch` classifies after fetch; `manual` does not.
- `js classify` classifies Pending and Failed Posts and refuses without a Filter.
- The UI shows a Pending count and warning, and never classifies.
- The four-tab UI supports review and undo; read-only tabs stay read-only.
- `js schedule install`, `status`, `print`, and `remove` work and do not silently change the schedule.
- Tests and docs match the implementation.
- Prebuilt Windows and Linux artifacts work on clean machines without Python.
