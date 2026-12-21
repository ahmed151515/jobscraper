# 03: Shared CLI runner, fatal-error abort, and pre-run rolling backup

**What to build:** Establish the shared execution and safety foundation for all local CLI presets: an injectable Windows-safe subprocess runner, a shared strict client-side JSON validator reused by all backends, fatal-vs-transient error taxonomy in `js classify` (aborting immediately on fatal errors while leaving unprocessed batches `Pending`), and a single WAL-safe rolling SQLite backup taken before the first write of each classify run.

**Blocked by:** 02 (Multi-backend AI config schema, `api` rename, and `classify.when` guard)

**Status:** ready-for-agent

- [ ] A backend factory selects either the existing OpenAI-compatible `api` client or a CLI preset adapter behind the same `classify_batch(posts)` interface, preserving `run_classify`'s `ai_client_factory` test seam.
- [ ] The shared subprocess runner executes with `shell=False`, `CREATE_NO_WINDOW` on Windows, an empty temporary working directory, UTF-8 `stdin` written and explicitly closed (or `DEVNULL` when unused), separate `stdout` and `stderr` pipes (never merged), and strict timeout enforcement with process-tree termination on timeout.
- [ ] Strict JSON extraction and validation (covering exact count, unique in-range integer `index`, boolean `match`, string `reason` capped at 500 chars, and optional markdown fence stripping) is shared across `api` and all CLI presets; Posts remain truncated to 1,500 chars.
- [ ] Fatal AI errors (missing binary, missing/expired auth, quota/rate limit, untrusted workspace, sandbox/policy fail-closed violation, or forbidden `tool_use` event) abort the `js classify` run immediately, leaving the current batch and all remaining batches `Pending` without incrementing `attempts`, and record the error on `classify_runs`.
- [ ] Transient per-batch errors (timeout, malformed or schema-invalid JSON) mark only that batch `Failed`, increment `attempts`, and continue processing remaining batches.
- [ ] Before the first write of a classify run, a single WAL-safe rolling backup (`data.pre-classify.db` inside `.jobscraper/backups/`) is written using SQLite's online `backup()` API and atomic temp-file replace; no backup is created if there are zero Pending/Failed Posts or if the run aborts before any write, and a subsequent run replaces the previous backup.
- [ ] Tests cover subprocess options (via injectable runner), timeout/tree-kill handling, shared JSON validation, fatal abort vs transient `Failed` behavior, and rolling backup creation/skipping/replacement.
