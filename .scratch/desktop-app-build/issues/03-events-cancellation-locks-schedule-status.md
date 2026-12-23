# 03: Structured run events, graceful cancellation, lock probe, and schedule status

**What to build:** Give the core `Fetch`, `Classify`, locking, logging, and `Schedule` modules optional Desktop-friendly hooks for live progress streaming, safe cancellation (including terminating active CLI agent subprocesses), non-blocking lock inspection, log tailing, and structured schedule mismatch reporting — without altering CLI behavior or stdout.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] `run_fetch()` and `run_classify()` accept optional `on_event` and `cancel_event` parameters defaulting to `None`; CLI stdout output and behavior stay unchanged when omitted.
- [ ] `on_event` emits structured dicts shaped `{"kind": "fetch"|"classify", "phase": "start"|"source"|"channel"|"batch"|"post"|"error"|"cancelled"|"done", "message": str, "data": dict}` covering per-Channel progress, Wuzzuf counts (`new`, `skipped_seen`, `filtered_out`), per-batch/per-Post classify outcomes, and errors.
- [ ] When `cancel_event` is set during `Fetch`, fetching stops cleanly between Channels/pages without advancing a Channel cursor ahead of saved Posts.
- [ ] When `cancel_event` is set during `Classify`, classification stops cleanly between batches, forwards cancellation to headless CLI runners so active subprocess trees are terminated cleanly, and records the run with `status = 'error'` and `"Cancelled by user"`.
- [ ] A non-blocking lock probe reports which of `fetch.lock`, `classify.lock`, or `whatsapp.lock` is currently held by another process without blocking or leaving stale lock files.
- [ ] A safe log tail reader returns the last `N` lines of `jobscraper.log` or `console-output.log` using bounded memory even on large files (returning empty output gracefully if missing).
- [ ] Native `Schedule` status exposes structured data (installed flag, executable path, data-dir path, installed interval, config interval, interval-mismatch flag, path-mismatch flag, last run time/result, next run, and raw XML/systemd/cron plan text) on both Windows and Linux.
- [ ] Automated tests cover `on_event` emission, graceful `Fetch` and `Classify` cancellation (verifying cursor/DB safety and subprocess kill), non-blocking lock probe, bounded log tail reader, and structured schedule mismatch parsing (both interval mismatch and moved-path mismatch).
