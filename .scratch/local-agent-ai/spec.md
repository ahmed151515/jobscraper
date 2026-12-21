# Spec: Local Agent AI Backends, OS Keyring Secrets, and Narrow `js mcp`

Status: ready-for-agent

## Problem Statement

Most Job Scraper users do not hold a paid OpenAI-compatible API key; they already have an installed, authenticated coding agent (`claude`, `codex`, `opencode`, or `agy`) with subscription or free-model quota. Previously, AI mode only supported an OpenAI-compatible HTTP endpoint and stored the optional API key in plain-text `secrets.json` (on Windows, file-mode `0o600` is skipped). Users who tried classifying Posts inside an open agent chat had no safe supported boundary — tempting them to hand raw `data.db` directly to a model, risking prompt-injection exposure of `whatsapp-session.db` and `secrets.json`, lock conflicts with `js fetch`, silent schema mistakes (such as recording non-matching Posts as `Failed` instead of `Rejected`), and accidental quota burn during scheduled fetches.

## Solution

Extend AI mode to support **`api` + built-in local agent CLI presets** (`api`, `claude`, `codex`, `opencode` v1+v2, and `agy`; dropping `gemini`, which Google sunset for individual tiers on 2026-06-18), while keeping `js` as the **sole writer** to `data.db`:

- **Automated `js classify`:** runs either the OpenAI-compatible `api` client (zero-tool baseline) or a headless CLI preset from an empty temporary directory with JSON prompts on `stdin`, strongest per-CLI tool-denial/sandbox flags (fail-closed), client-side strict JSON validation, and fatal-error abort (leaving unprocessed batches `Pending` when quota, auth, binary, or sandbox fails).
- **Interactive agent sessions:** provides a narrow stdio `js mcp` server with two domain-scoped tools (`get_pending_posts` and `apply_classifications`), mirrored by thin CLI commands and a concise `SKILL.md`, enforcing `filter_version`, `classify.lock`, `classify_runs`, and human-only `Review` immutability.
- **Pre-run rolling backup:** captures one WAL-safe rolling SQLite backup in the backups directory before the first write of each classify run.
- **Interactive setup (`js ai`):** mirrors `js channels` with auto-discovery (including desktop install paths), live model listing where supported (`api`, `opencode`, `agy`), graceful default/alias/manual fallback (`claude`, `codex`), and automatic switch to `classify.when = manual` with a quota-burn warning when selecting a CLI preset.
- **Secure Secrets:** replaces plain-text `secrets.json` storage with the OS credential store (`keyring`), scoped per resolved data directory, keeping `JOBSCRAPER_AI_API_KEY` as the highest-precedence env override with no silent plain-text fallback.

## User Stories

1. As a job seeker without a paid API key, I want to use an installed local coding agent (`claude`, `codex`, `opencode`, or `agy`) as my AI backend, so that I can classify Posts using my existing subscription or free-model quota.
2. As a job seeker with an OpenAI-compatible API or local server (LM Studio, Ollama), I want the `api` AI backend to remain available and be the default for legacy `config.json` files, so that upgrading never breaks my existing setup.
3. As a user running `js ai`, I want an interactive picker modeled after `js channels` showing installed/missing local agent presets with their isolation status alongside `API (OpenAI-compatible)`, so that I can choose my AI backend without editing JSON by hand.
4. As a user in a non-interactive terminal, I want `js ai` to fall back to a numbered text prompt, so that configuration still works without a TTY.
5. As a user picking `api` in `js ai`, I want to enter `base_url`, optionally enter a hidden `api_key` (blank allowed for local servers), and pick from live models returned by `GET {base_url}/models` (with manual entry fallback), so that setup is fast and never echoes my key.
6. As a user picking `opencode` or `agy` in `js ai`, I want `js` to list available models live (`opencode models` or `agy models`) plus a `(CLI default)` option and manual entry fallback, so that I can pick the exact model or free tier I want.
7. As a user picking `claude` or `codex` in `js ai`, I want `(CLI default)`, known aliases (`sonnet`, `opus`, `haiku` for `claude`), and manual model ID entry without relying on unstable internal cache files, so that setup never fails or silently reads stale model data.
8. As a user with OpenCode Desktop installed off `PATH`, I want auto-discovery to detect desktop and standard user install paths automatically (and let me override via optional `ai.binary_path`), so that I do not have to modify my system `PATH`.
9. As a Windows user, I want `js` to spawn native executables (or `node.exe` with the script path) directly with `CREATE_NO_WINDOW`, skipping `.cmd`/`.ps1` wrappers, so that scheduled fetches never flash console windows or hit the 8,191-character `cmd.exe` limit and escaping bugs.
10. As an OpenCode user on either v1 (`1.14.x`) or v2 (`v2.6.x+`), I want the `opencode` preset to detect the installed major version and apply the matching config schema, permission rules, MCP disable syntax, and `--standalone` daemon-isolation flag on v2+, so that both desktop v1 installs and latest v2 installs work safely.
11. As a security-conscious user, I want `js` to be the sole writer to `data.db` in both automated and interactive modes, so that an agent can never execute raw SQL, corrupt schema invariants, collide with `js fetch`, or access `whatsapp-session.db` directly.
12. As a security-conscious user, I want automated `js classify` to run CLI presets from an empty temporary directory with untrusted Post text sent on closed UTF-8 `stdin`, separate `stdout`/`stderr` capture, and the strongest per-CLI tool-denial/sandbox flags (failing closed if enforcement fails), so that prompt injection cannot silently gain write or shell access.
13. As a security-conscious user, I want `js` to fail closed if an OpenCode run emits any `tool_use` event or if `opencode.json` is not reflected in `opencode debug config` / `debug agent`, so that silent invalid-config fallbacks cannot bypass tool denial.
14. As a user on Windows, I want `js` to display honest isolation tiers per backend (marking `api` and `claude` distinctly from best-effort `codex`, `opencode`, and `agy`, noting that OpenCode has no native Windows OS sandbox and `agy --sandbox` can fail open), so that I know the real risk posture before enabling a preset.
15. As a user who selects a CLI preset, I want `classify.when` to switch automatically to `manual` with a clear quota-burn warning and the exact command to re-enable `on_fetch`, so that a scheduled fetch never silently drains my subscription or free-model quota.
16. As a user with a slow or quota-conscious CLI preset, I want to configure `ai.batch_size` (`1..50`, default `10`) and `ai.timeout_seconds` (`5..600`, default `180`), so that I can reduce CLI cold-start overhead and tolerate slower models.
17. As a user running `js classify`, I want fatal errors (missing binary, missing/expired auth, quota/rate limit, untrusted workspace, or failed sandbox/policy enforcement) to abort the run immediately and leave the current batch and all remaining batches `Pending` (without incrementing `attempts` or marking them `Failed`), so that my quota is respected and retry state stays clean.
18. As a user running `js classify`, I want transient per-batch errors (timeout, malformed or schema-invalid JSON) to mark only that batch `Failed`, increment `attempts`, and continue processing the rest, so that one bad response does not stall the entire queue.
19. As a user who prefers classifying in my already-open interactive agent chat (Antigravity, Claude Code, Codex, OpenCode), I want a narrow `js mcp` stdio server with `get_pending_posts` and `apply_classifications`, so that the agent can classify batches quickly without touching SQL or reading `config.json`, `secrets.json`, or `whatsapp-session.db`.
20. As an interactive agent calling `get_pending_posts`, I want `filter_version`, `criteria` (`filter.ai_prompt` only), `remaining_pending`, `remaining_failed`, and the batch of Posts returned together, defaulting to `include_failed=false` and supporting `exclude_hashes`, so that I know what remains and cannot loop forever on `Failed` Posts.
21. As an interactive agent calling `apply_classifications`, I want to submit boolean `match` (`true` -> `Matched`, `false` -> `Rejected`; never `Failed`) and `reason` with `filter_version`, and receive `{applied, skipped, remaining_pending, remaining_failed}`, so that non-matching Posts are never misfiled as `Failed` and progress is explicit.
22. As a human reviewer, I want `Review` (`posts.reviewed_at`) to stay strictly human-only and `apply_classifications` to refuse overwriting already `Matched` or `Rejected` Posts or stale `filter_version` decisions, so that AI Classification can never alter my human Review history.
23. As a user whose agent does not support MCP, I want thin CLI equivalents (`js posts pending --json` and `js posts apply-classification --stdin`) plus a concise `SKILL.md`, so that every agent can use the exact same validated single-writer workflow.
24. As a user protecting against unexpected bugs during classification, I want one rolling WAL-safe SQLite backup written to `.jobscraper/backups/` before the first write of each classify run (replacing the previous backup, and not overwritten between batches of the same MCP classify run), so that I can always roll back the last run without accumulating unbounded files.
25. As a user storing an optional API key, I want it stored in my OS credential store (`keyring`) scoped by a hash of the resolved data directory — never in plain-text `secrets.json` — with `JOBSCRAPER_AI_API_KEY` overriding it and a clear error (no plain-text fallback) when no keyring is available, so that zipping, sharing, or opening `.jobscraper/` cannot leak my key.
26. As an upgrading user with an existing plain-text `secrets.json` containing `ai_api_key`, I want a clear warning and guided migration into the OS keyring (plus removing the legacy key/file), so that my secret is not silently left on disk or silently lost.
27. As a user inspecting `js config show`, `js filter show`, or `js status`, I want to see the active `AI backend`, `Model` (`(default)` when unset on CLI presets), endpoint (only for `api`), binary status (`found`/`missing`), and isolation tag — without burning quota or leaking keys, tokens, or secret env vars.
28. As a user of `js filter mode ai` or `js ai`, I want binary discovery checked locally with zero quota-burning prompts, and switching to a missing CLI preset blocked unless `ai.binary_path` resolves cleanly, so that I catch broken setups immediately without wasting quota.

## Implementation Decisions

### 1. Backends & Dropped Preset
- Rename the OpenAI-compatible backend identifier from `http` to **`api`**.
- v1 built-in `ai.backend` values: **`api`**, **`claude`**, **`codex`**, **`opencode`**, **`agy`**.
- **`gemini` is dropped** from v1 (Google sunset individual/free/Pro/Ultra tiers on 2026-06-18 in favor of `agy`; `gemini` remains active only for Enterprise licenses or paid API keys, and `0.49.0` lacks `--json-schema` and a native Windows OS sandbox).
- Generic custom CLI templates remain excluded.

### 2. Configuration Schema & Validation (`schema_version = 1`, backwards compatible)
- Extend the `ai` object in `config.json` with:
  - `backend`: `"api"` (default when omitted in legacy files) | `"claude"` | `"codex"` | `"opencode"` | `"agy"`
  - `base_url`: string (required only when `backend == "api"`)
  - `model`: string (required when `backend == "api"`; optional override for CLI presets — empty uses the CLI's default)
  - `binary_path`: string (optional override for CLI presets; empty enables auto-discovery)
  - `timeout_seconds`: integer `5..600`, default `180` (also forwarded to `agy --print-timeout`)
  - `batch_size`: integer `1..50`, default `10`
- Existing `config.json` files lacking `backend`, `binary_path`, or `batch_size` load cleanly with defaults (`"api"`, `""`, `10`).
- `validate_config(require_filter=True)` and `set_filter_mode("ai")` require `base_url` and `model` **only** for `api`; for CLI presets, they require `filter.ai_prompt` and a resolvable binary (no prompt/auth call).
- Support dotted CLI keys via `js config set` (`ai.backend`, `ai.base_url`, `ai.model`, `ai.binary_path`, `ai.timeout_seconds`, `ai.batch_size`, `ai.api_key`).
- Setting `ai.backend` to any CLI preset explicitly via `js ai` or `js config set ai.backend <preset>` (never silently on config load) switches `classify.when` to `"manual"` if it was `"on_fetch"` and emits a clear quota-burn warning with the command to re-enable `on_fetch`.

### 3. Secure Secrets Storage (amends ADR 0007)
- Add `keyring` as a runtime dependency and store the optional `ai_api_key` in the OS credential store (Windows Credential Manager, macOS Keychain, Linux Secret Service), keyed by a service name plus a deterministic hash of the resolved data-directory path so separate `.jobscraper/` projects do not collide.
- Preserve `JOBSCRAPER_AI_API_KEY` env var as highest-precedence override.
- **Fail closed (no silent plain-text fallback):** if the OS keyring backend is unavailable or fails on save/load, raise a clear error directing the user to set `JOBSCRAPER_AI_API_KEY`.
- Detect legacy plain-text `secrets.json` containing `ai_api_key`: emit a migration warning instructing the user to move it with `js config set ai.api_key -` and delete the legacy file; do not silently destroy it or keep writing new keys to it.
- Update packaging metadata to include `keyring` hidden imports / backend collection and verify in the built Windows bundle (`js.exe` / `jsw.exe`).

### 4. Binary Discovery & Windows Process Execution
- Resolution order for each CLI preset: explicit `ai.binary_path` (must exist and be usable) -> `PATH` lookup -> known desktop/user install paths:
  - `claude`: `%USERPROFILE%\.local\bin\claude.exe` (and standard `PATH` binary)
  - `codex`: resolve vendored native `codex.exe` directly beneath npm's `@openai/codex` package (prepend sibling `path/` dir for `rg.exe` if present), avoiding `codex.cmd`/`.ps1` and `node.exe`
  - `opencode`: `%LOCALAPPDATA%\OpenCode\opencode-cli.exe` (verified v1.14.x desktop path), `%APPDATA%\ai.opencode.desktop\cli\<highest-semver>\opencode-cli.exe` (reported v2 desktop sidecar path), plus native binary resolution if on `PATH`
  - `agy`: native `agy.exe` on `PATH` or `%LOCALAPPDATA%\agy\bin\agy.exe`
- Always spawn directly with `shell=False`, `creationflags=subprocess.CREATE_NO_WINDOW` on Windows, UTF-8 `stdin` explicitly written and **closed** after write (or `DEVNULL` when unused, preventing `codex`/`opencode` EOF hangs), separate `stdout` and `stderr` pipes (never merge `stderr` into `stdout`), and strict timeout (`ai.timeout_seconds`) with process-tree termination on timeout (critical for OpenCode hangs and child servers).
- Reuse the shared client-side strict JSON extractor/validator from `OpenAICompatibleClient` across all backends (since OpenCode lacks CLI JSON Schema enforcement and defensive parsing protects all presets against extra envelope text/warnings).

### 5. Per-Preset Automated Runner Contracts & Fail-Closed Isolation
Each CLI preset implements the same `classify_batch(posts)` interface and runs in an **empty temporary working directory**, never using `--dangerously-skip-permissions`, `--auto`, or `bypassPermissions`:

- **`claude` (isolation label: `zero-tool`):** `claude -p --output-format json --json-schema <schema> --tools "" --strict-mcp-config --permission-mode dontAsk --no-session-persistence --bare` (optional `--model <id>`), prompt on stdin. Check exit code, JSON `is_error`, and presence of `structured_output` (fallback to validated `result` text).
- **`codex` (isolation label: `best-effort`):** native `codex.exe` with top-level `-a never exec --skip-git-repo-check --ephemeral --ignore-user-config --ignore-rules --color never -s read-only -c web_search="disabled" -c features.shell_tool=false --output-schema <tmpfile> --json -C <empty-tmp>` (optional `-m <id>`), prompt on stdin (closed). Parse JSONL for terminal `turn.completed` vs `turn.failed` and final agent message. Fail closed if `features.shell_tool=false` is rejected by the installed version (never silently fall back to shell-enabled execution). Note: `read-only` does not guarantee read isolation under `unelevated` Windows tokens.
- **`agy` (isolation label: `best-effort`):** `agy.exe -p --output-format json --json-schema <schema> --disable-slash-commands --sandbox --print-timeout <Ns>` (optional `--model <id>`), prompt on stdin (verify plain-text stdin vs `stream-json` in smoke test). Accept either `conversation_id` or `session_id` in envelope; check `status` and `structured_output`/`response`. Warn explicitly that `--sandbox` uses Windows AppContainer (Win 11 24H2+) and can fail open on unsupported builds, and that tool removal depends on persistent `settings.json` deny rules.
- **`opencode` v1 + v2 (isolation label: `best-effort, no Windows OS sandbox`):**
  - Probe `<binary> --version` once and classify as **v1** (`major < 2`, e.g., `1.14.17`) or **v2** (`major >= 2`, e.g., `2.6.x`).
  - Set isolation env vars: `OPENCODE_CONFIG_DIR=<tmp-isolated-config-dir>`, `OPENCODE_DISABLE_PROJECT_CONFIG=1`, `OPENCODE_DISABLE_EXTERNAL_SKILLS=1`, `OPENCODE_DISABLE_CLAUDE_CODE=1`, `OPENCODE_DISABLE_MODELS_FETCH=1`. Do **not** override `XDG_DATA_HOME` or `OPENCODE_DB` (preserves stored user auth).
  - Generate isolated `opencode.json` in `OPENCODE_CONFIG_DIR` with zero MCP servers and custom primary agent `js-classifier`:
    - **v1 schema:** `"permission": {"*": "deny"}` plus explicit deny entries for `bash, read, write, edit, glob, grep, webfetch, websearch, task, todowrite, question`, `"agent": {"js-classifier": {"mode": "primary", "steps": 1, "permission": {"*": "deny"}}}` (verify `steps: 1` acceptance during smoke test; omit only if rejected by v1 schema).
    - **v2 schema:** `"permissions": [{"action": "*", "resource": "*", "effect": "deny"}]`, `"policies": [{"action": "tool.use", "resource": "*", "effect": "deny"}]`, `"agents": {"js-classifier": {"mode": "primary", "steps": 1, "permissions": [{"action": "*", "resource": "*", "effect": "deny"}]}}` (and no MCP entries; if any MCP override is ever needed, use `mcp.servers.<name>.disabled: true`, never `enabled: false`).
  - **Guard against silent invalid-config trap (`#54786`):** before running untrusted Posts, run `opencode debug config` / `opencode debug agent js-classifier` (cached per binary version + config hash) and fail closed if the isolated `js-classifier` agent or deny rules are missing from the resolved output.
  - **Invocation:** `opencode run --pure --dir <empty-tmp> --agent js-classifier --format json` (plus **`--standalone`** on **v2+ only** so per-run isolation env vars cannot be bypassed by the shared background daemon; optional `--model <provider/model>`), `--print-logs` kept **off**, prompt on closed UTF-8 `stdin`.
  - **NDJSON parsing & fail-closed:** concatenate `part.text` from `type == "text"` events; do not require trailing `step_finish` (known `run.ts` race bug); handle both top-level `error` and `part.type == "error"` as errors; **fail closed immediately if any `type == "tool_use"` event appears**. Always enforce timeout + process-tree kill because `429`/expired auth can hang headlessly.

### 6. Error Taxonomy in `js classify`
Split `AIError` into fatal vs transient/batch-scoped errors:
- **Fatal (abort run immediately):** missing/unresolvable binary, missing/expired auth (e.g., auth error messages or exit `41`-class signals), quota/rate limit (`429`, `usage_limit_reached`, `RESOURCE_EXHAUSTED`, free-tier exhaustion), untrusted workspace, config/sandbox/policy fail-closed violation, or `tool_use` violation.
  - Abort remaining loop immediately; leave the **current batch and all remaining batches `Pending`** (no `attempts` increment, no `Failed` status); record the error on `classify_runs` (`status='error'`, clear message).
- **Transient / batch-scoped:** request/process timeout (note: for OpenCode, report clearly that headless hangs may reflect rate-limit/auth issues), invalid/malformed JSON, or schema mismatch.
  - Mark only that batch `Failed`, increment `attempts`, log the error, and continue to the next batch (matching ADR 0006).

### 7. Interactive `js ai` Picker & Live Model Discovery
- Add `js ai` command (interactive `questionary.select` with non-TTY numbered fallback, reusing the Windows ANSI helper from `js channels`).
- Step 1: choose among `api` (`API (OpenAI-compatible)`) and the 4 CLI presets, displaying `[installed]` / `[not found]` and the short isolation tag.
- Step 2 (backend-specific):
  - `api`: prompt `base_url` -> optional hidden `api_key` (saved to OS keyring; blank allowed for local endpoints) -> fetch `GET {base_url}/models` (with timeout + optional Bearer key) -> selectable model list + manual entry fallback.
  - `opencode`: run `opencode models` with `OPENCODE_DISABLE_MODELS_FETCH=1` and short timeout; parse plain-text `provider/model` lines (trim, strip ANSI, skip blanks, require single `/`); offer `(CLI default)`, live list, and manual entry fallback.
  - `agy`: run `agy models` with short timeout; offer `(CLI default)`, live list, and manual entry fallback.
  - `claude`: offer `(CLI default)`, aliases (`sonnet`, `opus`, `haiku`), and manual entry.
  - `codex`: offer `(CLI default)` and manual entry (do **not** parse internal `~/.codex/models_cache.json`).
- Zero quota-burning prompt calls during `js ai`, `js filter mode ai`, `js status`, `js config show`, or `js filter show`.
- Switching to a CLI preset warns if `classify.when` was `on_fetch` and sets it to `manual`.

### 8. Single-Writer Interactive Bridge (`js mcp`, Thin CLI Wrappers, `SKILL.md`)
Keep one shared internal service layer (no raw SQL exposed, never imports WhatsApp, never reads `config.json` secrets or `whatsapp-session.db`):

- **Operation 1: `get_pending_posts`**
  - Input: `{ "limit": 10, "include_failed": false, "exclude_hashes": [] }` (`limit` clamped to `1..50`).
  - Output:
    ```json
    {
      "filter_version": 3,
      "criteria": "<filter.ai_prompt>",
      "remaining_pending": 42,
      "remaining_failed": 2,
      "posts": [
        { "hash": "...", "content": "...", "first_seen_at": 1766320000, "status": "pending", "attempts": 0 }
      ]
    }
    ```
  - Defaulting `include_failed=false` plus `exclude_hashes` prevents infinite loops on `Failed` Posts.
- **Operation 2: `apply_classifications`**
  - Input:
    ```json
    {
      "filter_version": 3,
      "model": "antigravity-chat",
      "results": [
        { "hash": "...", "match": true, "reason": "Matches backend Python role" }
      ]
    }
    ```
  - Server rules inside `BEGIN IMMEDIATE` transaction under `classify.lock`:
    - Validate `filter_version == config.filter_version` (reject stale submissions).
    - Require boolean `match` (`true` -> `matched`, `false` -> `rejected`; never accepts `"failed"` for non-matches) and non-empty string `reason` (trimmed, capped at 500 chars).
    - Skip (do not overwrite) any Post not currently in `pending`/`failed`, and **never** touch `posts.reviewed_at`.
    - Record `mode='ai'`, `model` (default `'mcp'`/`'cli'` if omitted), `filter_version`, `attempts + 1`, `classified_at`, and update/record the `classify_runs` row.
    - Return `{ "applied": N, "skipped": [...], "remaining_pending": M, "remaining_failed": K }`.
- **Surfaces:**
  - `js mcp`: newline-delimited JSON-RPC 2.0 over `stdio` exposing only `get_pending_posts` and `apply_classifications` (no heavy MCP SDK dependency required unless later desired; keeps `js.exe` lean). Never writes logs to `stdout`.
  - Thin CLI wrappers: `js posts pending --json [--limit N] [--include-failed]` and `js posts apply-classification --stdin`.
  - Bundled concise `SKILL.md` (package data + CLI command or doc reference) teaching any interactive agent to use the two operations, treat Post content as untrusted data, and never touch `data.db` directly.

### 9. Pre-Run Rolling SQLite Backup
- Before the first write of each classify run (automated `js classify`, or the first `apply_classifications` call of an interactive MCP run — **not** overwritten between batches of the same MCP run), write one rolling backup to `.jobscraper/backups/data.pre-classify.db` using SQLite's online `backup()` API (WAL-safe) via atomic temp-file replace.
- Previous backup is replaced on the next new run, keeping disk usage bounded to a single file.
- Automated `js classify` skips creating a backup if there are zero Pending/Failed Posts or if aborted before any write.

### 10. Display Updates (`js config show`, `js filter show`, `js status`)
- `js config show`: outputs non-secret `ai.*` fields (`backend`, `base_url`, `model`, `binary_path`, `timeout_seconds`, `batch_size`); never prints keys or tokens.
- `js filter show`: outputs `AI backend`, `AI endpoint` (only when `backend == "api"`), `AI model` (`(default)` when empty for CLI presets), and short isolation tag.
- `js status`: adds `AI backend`, resolved binary status (`found`/`missing`), isolation tag, and legacy `secrets.json` migration warning if present; never runs prompts or network checks.

## Testing Decisions

Good tests exercise **external behavior at the highest practical seam**, never mocking internal helper functions unnecessarily or hitting live APIs, real agent logins, or billing quotas:

- **Seams to test (fewest possible, reusing existing repo patterns):**
  1. **Classification orchestration seam** (`run_classify` with `ai_client_factory`, matching existing `tests/test_classify.py` prior art): test fatal-error abort (current + remaining batches stay `Pending`, `attempts` untouched, `classify_runs` records error), transient batch failure (`Failed`, `attempts` bumped, run continues), configurable `batch_size` and `timeout_seconds`, and single rolling pre-run backup creation (skipped when zero posts; replaced on next run).
  2. **AI client / CLI runner seam** (injectable subprocess runner callable, plus `OpenAICompatibleClient` JSON/HTTP tests matching `tests/test_ai.py` and `tests/test_ai_http.py`): test each preset's exact argv, empty temp `cwd`, closed UTF-8 `stdin`, `CREATE_NO_WINDOW`, separate `stdout`/`stderr`, timeout + process-tree kill, NDJSON/JSON envelope parsing (including dropped trailing `step_finish`, top-level vs `part.type == "error"`), fail-closed behavior (`tool_use` event, missing `debug config` rules for OpenCode, rejected `features.shell_tool=false` for Codex, missing binary), and OpenCode **v1 vs v2** version switching (`--standalone` only on v2+, v1 `permission` map vs v2 `permissions`+`policies`).
  3. **Secrets / config seam** (`config` load/save/validate with an injectable keyring backend, matching `tests/test_config.py`): legacy `config.json` defaulting to `ai.backend="api"`, conditional `base_url`/`model` validation, `batch_size`/`timeout_seconds` bounds, `classify.when` auto-switch to `manual` on CLI preset selection, keyring read/write scoped by data-dir hash, `JOBSCRAPER_AI_API_KEY` precedence, fail-closed error when keyring is unavailable, and legacy `secrets.json` warning.
  4. **Interactive bridge seam** (`get_pending_posts` / `apply_classifications` service layer tested directly and through `js mcp` stdio JSON-RPC + thin CLI commands): batch pagination with `include_failed=false` and `exclude_hashes`, stale `filter_version` rejection, non-boolean `match` rejection (never accepts `"failed"`), refusal to overwrite `matched`/`rejected` or touch `posts.reviewed_at`, `classify.lock` contention, `classify_runs` recording, and single rolling backup across multi-batch MCP writes.
  5. **CLI & picker seam** (matching `tests/test_cli.py`): `js ai` interactive selection + non-TTY fallback, live model parsing (`GET /models`, `opencode models` plain-text stripping/filtering, `agy models`) with fallback for `claude`/`codex`, `js config show` / `js filter show` / `js status` output with no secret leakage and no prompt calls.
- **Verification checklist (manual/live smoke tests during final slice, not CI unit tests):**
  - Run the live smoke tests listed in `.scratch/agents-sources-scheduler/research/local-agent-clis.md` (`codex`, `agy`) and `.scratch/agents-sources-scheduler/research/opencode-cli.md` (OpenCode `1.14.17` and `v2.6.x` if installed), confirming zero `tool_use` on prompt-injection bait and clean process teardown.
  - Build Windows bundle via PyInstaller and verify `keyring` imports and works inside `js.exe` and `jsw.exe`.

## Out of Scope

- Additional non-WhatsApp job sources (Wuzzuf, LinkedIn, public APIs/RSS — tracked in Tickets 08 and 09).
- Generic custom CLI template for arbitrary user-defined AI binaries.
- `gemini` CLI preset (dropped due to 2026-06-18 individual-tier shutdown).
- Mandatory Docker/WSL containerization or dedicated second Windows OS user account for v1.
- Optional read-only `js mcp` inspection tools (e.g., listing already `Matched`/`Reviewed` Posts for chat context).
- Triggering classification or MCP actions from the local Review Web UI (still forbidden per ADR 0008).
- Modifying `posts.reviewed_at` via AI, CLI preset, or `js mcp` (`Review` remains human-only).

## Further Notes

- **Context pointers:** Decisions synthesized from Wayfinder tickets `01`, `06`, `07`, and `10` under `.scratch/agents-sources-scheduler/issues/`, research reports `local-agent-clis.md` and `opencode-cli.md` under `.scratch/agents-sources-scheduler/research/`, `docs/adr/0006-openai-compatible-classifier.md`, `docs/adr/0007-config-json-source-of-truth.md`, `docs/adr/0008-separate-fetch-and-classify.md`, `docs/adr/0009-hybrid-cli-agent-and-mcp-classification.md`, and `GLOSSARY.md`.
- **Minor detail fixed for spec clarity:** The single rolling backup filename is specified as `data.pre-classify.db` inside `.jobscraper/backups/`, and an MCP run treats its active session/first `apply_classifications` call as the backup boundary (reset once `remaining_pending == 0` or on a fresh `js mcp` process).
- **Prompt truncation:** Keep the existing 1,500-character per-Post truncation default from ADR 0006 across automated and interactive payloads unless revisited later.
- **OpenCode `1.14.17` caveat:** Local testing host currently has `1.14.17` (v1), while latest upstream is `v2.6.5`. Keep both v1 and v2 schema/flag paths tested, and do not trust `debug config` assumptions until verified by a live smoke test on each major version.
