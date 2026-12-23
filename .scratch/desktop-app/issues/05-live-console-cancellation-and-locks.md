# Live console, cancellation, and concurrent locks

Type: grilling
Status: resolved
Blocked by: 01

## Question

How should Desktop stream live progress, support stopping an active run, and handle locks shared with CLI or scheduled tasks?

Concrete gaps in the current codebase:
1. **`classify.py` progress callback** currently emits aggregate counters only (`done, total, note, result`), not per-post outcome lines like the mockup console.
2. **`fetch.py`** prints directly to stdout instead of emitting structured events (channel progress, Wuzzuf progress, errors).
3. **No cancellation mechanism**: the mockup has a `Stop Run` button, but neither `fetch.py` nor `classify.py` checks a cancellation event or terminates an active CLI agent subprocess cleanly.
4. **Shared `FileLock`s** (`fetch.lock`, `classify.lock`, `whatsapp.lock`): when a scheduled background fetch or manual CLI command holds a lock, Desktop must show a clear `Busy / Locked` status (identifying which process/lock is active) instead of throwing a generic error.
5. **Log access**: how Desktop surfaces `.jobscraper/logs/jobscraper.log` and `console-output.log` (especially for scheduled Windows `jsw.exe` runs).

## Answer

- **In-process event streaming (`QThread` + Qt signals):**
  - Since Desktop uses `PySide6` directly in-process, no SSE/WebSocket layer is required.
  - Add optional structured event callbacks (`on_event`) to `run_fetch()` and `run_classify()` emitting per-channel fetch progress, Wuzzuf fetch stats, per-batch/per-post classify outcomes, and errors — keeping CLI stdout output unchanged.
- **Graceful cancellation (`Stop Run`):**
  - Pass an optional `threading.Event` (`cancel_event`) into `run_fetch()` and `run_classify()`.
  - Stop cleanly **between** pages/channels/batches so SQLite transactions and Channel cursors stay consistent (never advancing a cursor ahead of saved Posts).
  - For active headless CLI agent subprocesses (`claude`, `codex`, `opencode`, `agy`), terminate the subprocess tree cleanly when cancelled.
  - Record cancelled runs cleanly in `fetch_runs` / `classify_runs` (`status = 'error'` with `"Cancelled by user"` or optional `'cancelled'` if migration `003` widens the `CHECK` constraint — note `001_initial.sql` currently restricts `status IN ('running', 'ok', 'error')`).
- **Shared `FileLock` awareness:**
  - Desktop inspects `fetch.lock`, `classify.lock`, and `whatsapp.lock` non-blockingly and shows a clear **Busy / Running in background** banner identifying which operation is locked, disabling conflicting buttons until released (instead of raising a raw error).
  - Keep separate locks per `ADR-0008` so Desktop can still browse/review/search Posts while a background fetch or classify run executes.
- **Log access:**
  - Add an **Open Logs Folder** button and a lightweight tail viewer inside **Runs & Console** for `.jobscraper/logs/jobscraper.log` and `.jobscraper/logs/console-output.log` (scheduled `jsw.exe` runs).
