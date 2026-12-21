# 02: Multi-backend AI config schema, `api` rename, and `classify.when` guard

**What to build:** Extend `config.json` (`schema_version = 1`, backwards compatible) so AI mode supports `ai.backend` (`api`, `claude`, `codex`, `opencode`, `agy`), optional `ai.binary_path`, `ai.batch_size`, and `ai.timeout_seconds`, rename the OpenAI-compatible backend to `api`, protect users from accidental quota burn by switching `classify.when` to `manual` on explicit CLI preset selection, and reflect the new fields safely in `js config show`, `js filter show`, and `js status`.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Legacy `config.json` files omitting `ai.backend`, `ai.binary_path`, or `ai.batch_size` load cleanly with defaults `backend="api"`, `binary_path=""`, and `batch_size=10`.
- [ ] Validation rejects unsupported `ai.backend` values (including dropped `gemini`), enforces `ai.batch_size` in `1..50` and `ai.timeout_seconds` in `5..600`, and requires `ai.base_url` and `ai.model` only when `ai.backend == "api"` (CLI presets allow empty `ai.model` and ignore `ai.base_url`).
- [ ] `js config set` supports `ai.backend`, `ai.base_url`, `ai.model`, `ai.binary_path`, `ai.timeout_seconds`, and `ai.batch_size`.
- [ ] Explicitly setting `ai.backend` to any CLI preset via `js config set ai.backend <preset>` switches `classify.when` from `on_fetch` to `manual` and prints a quota-burn warning with the command to re-enable `on_fetch`; loading `config.json` never silently rewrites `classify.when`.
- [ ] `js config show` displays non-secret `ai.*` fields; `js filter show` displays `AI backend`, `AI endpoint` (only for `api`), `AI model` (`(default)` when empty on CLI presets), and short isolation tag; `js status` displays `AI backend`, isolation tag, and never leaks keys, tokens, or secret env vars.
- [ ] `run_classify` consumes `config.ai_batch_size` and `config.ai_timeout_seconds` instead of a hardcoded batch size of 10.
- [ ] Tests cover legacy config loading, conditional validation, `classify.when` auto-switch, display output without leaks, and `batch_size` propagation.
