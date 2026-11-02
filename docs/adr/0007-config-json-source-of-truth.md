# 0007 - Use `config.json` as the single source of runtime settings

- Status: Accepted (updated 2026-11-02)
- Date: 2026-11-01
- Supersedes: the `settings` table in the v1.4 schema

## Context

The application has a small number of non-secret runtime settings: fetch interval,
classification timing, filter mode and criteria, AI endpoint, and web binding. Some
settings are edited by hand. Duplicating them in SQLite creates two sources of truth
and makes manual edits ambiguous.

## Decision

Store non-secret runtime settings in one `config.json` file under the project-local
`.jobscraper/` data directory. SQLite stores application data only.

- `config.json` is validated on load and written atomically.
- Invalid edits keep the previous file.
- `secrets.json` holds the optional AI API key and is separate from `config.json`.
- `filter.version` increments when the effective filter changes.
- `filter.fingerprint` detects manual edits and increments `filter.version` on load.
- There is no `settings` table in SQLite.
- A legacy per-user data folder is imported once into `.jobscraper/`, only when
  run inside a project folder. Existing files are never overwritten, and the
  import is skipped in a Git worktree unless `.jobscraper/` is ignored.

## Consequences

- A user can inspect and edit settings without a database tool.
- The web UI reads settings but does not edit them.
- The scheduler reads `fetch.interval_minutes`; changing it does not silently
  reconfigure the OS task. The user runs `js schedule install` to apply it.
- Configuration and data can be backed up independently.
- The data directory travels with the project. Do not commit `.jobscraper/`.
