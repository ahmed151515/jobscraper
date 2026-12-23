# 0007 - Use `config.json` as the single source of runtime settings

- Status: Accepted (amended 2026-12-21: optional AI API key moved from plain-text `secrets.json` to the OS credential store via `keyring`; amended 2026-12-23: keyring service name switched from absolute-path hash to a non-secret `instance_id` UUID inside `.jobscraper/`, and frozen portable bundles resolve `.jobscraper/` beside the executable)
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

- Data directory resolution follows strict precedence: explicit `--data-dir` or
  `JOBSCRAPER_DATA_DIR` override → `<executable_dir>/.jobscraper` when running as a
  frozen portable bundle (`getattr(sys, "frozen", False)`) → `<cwd>/.jobscraper`
  when running from source.
- `config.json` is validated on load and written atomically.
- Invalid edits keep the previous file.
- `secrets.json` holds the optional AI API key and is separate from `config.json`. *(Amended 2026-12-21: `ai_api_key` moves to the OS credential store via `keyring`, because Windows skips `chmod 0o600` leaving plain-text keys on disk; `JOBSCRAPER_AI_API_KEY` remains the env override, and headless setups without a keyring must use the env var rather than falling back to plain text. Existing `secrets.json` files trigger a migration/removal warning. Amended 2026-12-23: each initialized `.jobscraper/` stores a non-secret random UUID in `.jobscraper/instance_id`, and the OS keyring service name is `jobscraper:<instance_id>` instead of hashing the resolved absolute folder path. Moving or copy-pasting the portable folder on the same PC preserves the saved API key automatically. Existing path-hashed keyring entries remain readable via a one-time read fallback that migrates them to `jobscraper:<instance_id>` and removes the legacy entry; deleting the key clears both entries.)*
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
