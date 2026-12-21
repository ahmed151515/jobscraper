# Specify HTTP + Presets AI backend contract and config UX

Type: grilling
Status: resolved
Blocked by: 01, 06

## Question

What is the exact contract, configuration schema, CLI UX, batching, timeout, and error/retry behavior for `HTTP + Presets` AI mode (keeping the OpenAI-compatible HTTP client and adding built-in presets, with no generic custom CLI template)?

Resolve:

1. Which built-in presets ship in v1 (`claude`, `codex`, `agy`, `gemini` — or a subset based on [Research local agent CLI presets (claude, codex, agy, gemini)](01-research-local-agent-clis.md) and [Decide AI trust boundary and DB write model for CLI agents](06-grill-ai-trust-and-db-write-model.md)).
2. How `config.json` selects between HTTP and each CLI preset (e.g., `ai.backend`, optional `ai.model` override, optional binary path override, `ai.timeout_seconds`, and backwards compatibility with existing `config.json`).
3. Whether preset availability/auth checks happen in `js filter mode ai`, `js status`, or `js classify`, and how quota/auth/timeout/malformed-output errors map to `Failed` Posts and `attempts`.
4. What `js config`, `js filter`, and `js status` display (never leaking secrets or session tokens).

## Answer

Resolved with **`api` + Presets** (note: renamed from `http` to **`api`** per user preference):

1. **v1 built-in backends (`ai.backend`):**
   - `api` (OpenAI-compatible API — default for backwards compatibility when `ai.backend` is absent in legacy `config.json`).
   - `claude` (Claude Code — not installed locally; only preset with documented `--tools ""`).
   - `codex` (OpenAI Codex CLI `0.125.0`).
   - `opencode` (OpenCode CLI `1.14.17` — discovered locally at `%LOCALAPPDATA%\OpenCode\opencode-cli.exe`, off `PATH`; requires [Research OpenCode CLI preset](10-research-opencode-cli.md) before implementation to verify `--format json`, stdin, and zero-tool `OPENCODE_CONFIG_DIR`/permission-deny isolation).
   - `agy` (Antigravity CLI `1.1.15`).
   - **Dropped `gemini` from v1:** Google officially ended standalone Gemini CLI access for individual/free/Pro/Ultra tiers on June 18, 2026 (replacing it with `agy`); `gemini` remains active only for Code Assist Standard/Enterprise licenses or paid Gemini API keys, and `0.49.0` also lacks `--json-schema` and a native Windows OS sandbox.

2. **`config.json` schema (`schema_version = 1`, backwards compatible):**
   - `ai.backend`: `"api"` (default if omitted) | `"claude"` | `"codex"` | `"opencode"` | `"agy"`.
   - `ai.base_url`: required only when `ai.backend == "api"`.
   - `ai.model`: required for `api`; optional override for CLI presets (empty = use CLI default).
   - `ai.binary_path`: optional override for CLI presets (empty = auto-discover from `PATH` and known desktop/user install paths such as `%LOCALAPPDATA%\OpenCode\opencode-cli.exe` and `%USERPROFILE%\.local\bin\claude.exe`; Windows spawns native `.exe` / `node.exe <script>` directly, skipping `.cmd`/`.ps1` wrappers).
   - `ai.timeout_seconds`: integer `5..600`, default `180` (forwarded to `agy --print-timeout`).
   - `ai.batch_size`: integer `1..50`, default `10` (lets CLI preset users reduce cold-start overhead).

3. **Interactive `js ai` picker UX & model listing:**
   - `js ai` opens a `js channels`-style picker (`questionary.select` with non-TTY numbered fallback) showing local agent presets (`[installed]` / `[not found]` + isolation status tag) and `API (OpenAI-compatible)`.
   - **`api` flow:** prompt `base_url` -> optional hidden `api_key` (blank allowed for local LM Studio/Ollama) stored in OS keyring -> live model picker via `GET {base_url}/models` (with manual entry fallback).
   - **CLI preset flow:** live model list where supported (`opencode models`, `agy models`), plus `(CLI default)` and manual entry; for `claude` and `codex` (verified no CLI list-models subcommand exists — GitHub issues `anthropics/claude-code#12612`, `openai/codex#23279`/`#47059`), offer `(CLI default)`, known aliases (`sonnet`/`opus`/`haiku` for `claude`), and manual entry (do not depend on fragile `~/.codex/models_cache.json`). Selecting a CLI preset auto-switches `classify.when = manual` with quota warning (per Ticket 06 / [ADR 0009](../../../docs/adr/0009-hybrid-cli-agent-and-mcp-classification.md)).

4. **Secure API key storage (amends [ADR 0007](../../../docs/adr/0007-config-json-source-of-truth.md)):**
   - Store `ai_api_key` in the **OS credential store** via `keyring` (Windows Credential Manager, macOS Keychain, Linux Secret Service), scoped by a hash of the resolved `.jobscraper/` path.
   - Keep `JOBSCRAPER_AI_API_KEY` env var override (highest precedence).
   - **No silent plain-text fallback** to `secrets.json`: if OS keyring is unavailable (e.g., headless Linux), fail clearly and direct the user to set `JOBSCRAPER_AI_API_KEY`.
   - Warn and guide migration/deletion if an existing plain-text `secrets.json` is detected.
   - Honest note: OS keyring protects keys at rest and prevents accidental plain-text/zip leaks (fixing Windows skipping `chmod 0o600`), but same-user processes can still query the credential manager; verify PyInstaller hidden imports for `keyring` during implementation.

5. **Checks, display, and `js classify` error mapping:**
   - Zero quota-burning calls in `js ai`, `js filter mode ai`, `js status`, `js config show`, or `js filter show`. Binary presence check only in `js ai` / `js filter mode ai` / `js status` (block switching to a missing CLI preset unless `ai.binary_path` resolves cleanly).
   - `js config show` prints non-secret `ai.*` fields only; `js filter show` prints `AI backend`, `AI endpoint` (only for `api`), `AI model` (`(default)` when empty on CLI presets), and isolation tag; `js status` adds binary status (`found`/`missing`) and isolation tag. Never print keys, tokens, or secret env vars.
   - **Fatal `js classify` errors (abort run immediately):** missing binary, missing/expired auth, quota/rate limit (`429`, `usage_limit_reached`, `RESOURCE_EXHAUSTED`), untrusted workspace, or failed sandbox/policy enforcement — abort immediately, leave the current batch **and** all remaining batches **`Pending`** (no `attempts` bump, no `Failed` status), and record the error on `classify_runs`.
   - **Transient / per-batch errors (timeout, malformed/schema-invalid JSON):** mark only that batch `Failed`, increment `attempts`, and continue.

6. **Glossary & ADR updates:** Updated `GLOSSARY.md` (`AI backend`, `AI mode`, `Model`, `Secrets`), amended `docs/adr/0007-config-json-source-of-truth.md` (`keyring` replacing `secrets.json`), updated `docs/adr/0009-hybrid-cli-agent-and-mcp-classification.md` note on `api` naming / `gemini` drop, and added [Research OpenCode CLI preset](10-research-opencode-cli.md).
