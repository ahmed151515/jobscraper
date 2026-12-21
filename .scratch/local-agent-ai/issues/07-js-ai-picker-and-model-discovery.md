# 07: Interactive `js ai` picker and live model discovery

**What to build:** Add the `js ai` interactive configuration command modeled after `js channels`, letting users choose between `API (OpenAI-compatible)` and the four local CLI agent presets (showing install status and isolation tier), pick models live where supported with graceful fallback where not, store optional API keys securely in the OS keyring, and apply the `classify.when = manual` quota guard when switching to a CLI preset.

**Blocked by:** 01 (OS keyring secret storage and legacy `secrets.json` migration), 02 (Multi-backend AI config schema, `api` rename, and `classify.when` guard), 04 (`claude` and `codex` CLI presets with native binary discovery), 05 (`agy` CLI preset with binary discovery and envelope parsing), 06 (`opencode` v1+v2 CLI preset with isolated config and fail-closed checks)

**Status:** ready-for-agent

- [ ] `js ai` shows an interactive `questionary.select` picker (reusing the Windows ANSI helper from `js channels`) with a numbered text fallback when stdin/stdout is not a TTY; lists `API (OpenAI-compatible)` plus `claude`, `codex`, `opencode`, and `agy` with `[installed]` / `[not found]` and isolation tags.
- [ ] Selecting `api` prompts for `base_url`, optional hidden `api_key` (blank allowed for local LM Studio/Ollama, saved to OS keyring), and fetches `GET {base_url}/models` (with short timeout and optional Bearer header) to offer a model picker with manual entry fallback on error/empty response.
- [ ] Selecting `opencode` runs `opencode models` with `OPENCODE_DISABLE_MODELS_FETCH=1` and short timeout, parses plain-text `provider/model` lines (trim, strip ANSI, skip blanks, require single `/`), and offers `(CLI default)`, live list, and manual entry fallback.
- [ ] Selecting `agy` runs `agy models` with short timeout and offers `(CLI default)`, live list, and manual entry fallback.
- [ ] Selecting `claude` offers `(CLI default)`, known aliases (`sonnet`, `opus`, `haiku`), and manual entry; selecting `codex` offers `(CLI default)` and manual entry without reading internal `~/.codex/models_cache.json`.
- [ ] Selecting a missing CLI preset is blocked unless `ai.binary_path` resolves cleanly; selecting a CLI preset triggers the `classify.when = manual` auto-switch and quota-burn warning.
- [ ] Zero quota-burning prompt calls happen during `js ai`, and Ctrl+C cancels cleanly without writing partial config or keyring changes.
- [ ] Tests cover interactive and non-TTY flows, `GET /models` parsing and fallback, `opencode models` ANSI/blank/malformed line filtering, `agy models`, `claude`/`codex` fallback, missing-binary rejection, `classify.when` switch, and cancellation leaving config untouched.
