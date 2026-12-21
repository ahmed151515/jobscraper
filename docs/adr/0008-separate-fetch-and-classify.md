# 0008 - Separate fetch and classification

- Status: Accepted (updated 2026-12-21)
- Date: 2026-11-01

## Context

Fetching Posts uses `neonize` and the WhatsApp session. Classification may use a
keyword matcher or a local/remote AI model. Users want to fetch on a schedule but
choose when an AI model runs. A single `js sync` command couples the two operations
and makes that choice harder.

## Decision

Use two commands:

- `js fetch` reads all enabled Sources (or one Source with `--source <name>`), isolates per-source errors so a failure in one Source (e.g., Wuzzuf) does not abort others (e.g., WhatsApp), stores new Posts, and records a fetch run.
- `js classify` classifies Pending and Failed Posts from all Sources and records a classification run. It never imports `neonize` or contacts external job boards.

`classify.when` controls only whether `js fetch` starts classification after fetching:

- `on_fetch`: classify after each successful fetch.
- `manual`: leave Posts Pending; the user runs `js classify`.

`js fetch` never requires a filter. Without a configured filter, Posts remain Pending.
`js classify` refuses to run without a complete filter.

Fetching and classification use separate locks. Any Source lock (such as the WhatsApp session lock) is released before
classification starts. The web UI never classifies Posts and never starts a subprocess.

## Consequences

- Fetching can run every few minutes without invoking an AI model.
- The user can classify on demand while a local model is available.
- Pending Posts are visible in the UI, with a warning that classification is waiting.
- Failed classifications are retried by the next classification run.
- There is no `js sync` command.
