# 03: Unified multi-source fetch isolation and CLI source management

**What to build:** Run WhatsApp Channels and enabled Wuzzuf together inside one `js fetch` command and one native OS Schedule (`jsw.exe` / `pythonw.exe`), isolating errors per Source so one Source failing never blocks the other. Keep `js channels` strictly for WhatsApp Channels while adding a concise `js sources` command to inspect and toggle external Sources, and surface Wuzzuf state cleanly in `js status` and `js config show`.

**Blocked by:** 01 (End-to-end Wuzzuf fetch tracer bullet)

**Status:** ready-for-agent

## Acceptance criteria

- [ ] A combined `js fetch` (no `--source`) runs every enabled Source sequentially under `fetch.lock`, acquiring `whatsapp.lock` and initializing `neonize` only when WhatsApp is selected and has enabled Channels, and releasing all locks before `on_fetch` Classification runs.
- [ ] Per-Source error isolation guarantees that if Wuzzuf fails (e.g., `403`, timeout, malformed response), enabled WhatsApp Channels still fetch and save normally — and if WhatsApp fails, Wuzzuf still fetches and saves normally.
- [ ] Each Source's outcome (`last_fetched_at`, `last_error`) updates in `sources` / `channels`, and `fetch_runs` records per-Source totals and summary details (`sources_total`, `sources_ok`, `sources_failed`, `sources_json`) plus partial-error visibility.
- [ ] `js fetch` prints clear per-Source progress lines (including new, skipped-seen, filtered-out when applicable, and error counts) and validates `--source` values with a non-zero exit code and clear message for unknown names.
- [ ] `js sources` lists known external Sources (starting with Wuzzuf) showing enabled/disabled state, last fetch time, last error, and allows enabling/disabling `wuzzuf` in `config.json` (plus optionally displaying example observed `work_roles` / `career_levels` values to help users configure filters).
- [ ] `js channels` remains WhatsApp-only with unchanged behavior.
- [ ] `js status` displays external Source status alongside WhatsApp Channels in one view, and `js config show` prints non-secret `sources` settings (never introducing or leaking secrets).
- [ ] `js schedule` continues installing a single OS task targeting `js fetch` (no per-Source OS schedules).
- [ ] Tests cover combined fetch, partial-failure isolation in both directions, disabled Wuzzuf skip, `fetch.lock` overlap skip, `js sources` toggling, `js status`, `js config show`, and invalid `--source` CLI exit handling.
