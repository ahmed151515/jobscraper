# 06: `opencode` v1+v2 CLI preset with isolated config and fail-closed checks

**What to build:** Deliver the working `opencode` AI backend supporting **both v1 (`1.14.x`) and v2 (`v2.6.x+`)** end-to-end, including desktop sidecar auto-discovery, version detection, isolated config generation (without touching stored user auth), silent invalid-config guarding, NDJSON parsing, and strict fail-closed `tool_use` enforcement.

**Blocked by:** 03 (Shared CLI runner, fatal-error abort, and pre-run rolling backup)

**Status:** ready-for-agent

- [ ] Binary discovery checks `ai.binary_path` -> `PATH` (resolving native binary if wrapped) -> `%LOCALAPPDATA%\OpenCode\opencode-cli.exe` (v1 desktop) -> highest-semver `%APPDATA%\ai.opencode.desktop\cli\<version>\opencode-cli.exe` (reported v2 desktop sidecar).
- [ ] Major version is probed once via `<binary> --version` (`major < 2` -> v1; `major >= 2` -> v2), cached per binary path/mtime or invocation.
- [ ] Runs with isolation env vars (`OPENCODE_CONFIG_DIR=<tmp-isolated-dir>`, `OPENCODE_DISABLE_PROJECT_CONFIG=1`, `OPENCODE_DISABLE_EXTERNAL_SKILLS=1`, `OPENCODE_DISABLE_CLAUDE_CODE=1`, `OPENCODE_DISABLE_MODELS_FETCH=1`) and does **not** override `XDG_DATA_HOME` or `OPENCODE_DB` (preserving user auth).
- [ ] Generates isolated `opencode.json` with zero MCP servers and custom primary agent `js-classifier`:
  - **v1 schema:** `"permission": {"*": "deny"}` plus explicit denies for `bash, read, write, edit, glob, grep, webfetch, websearch, task, todowrite, question`, and agent `js-classifier` with `mode: "primary"`, `steps: 1`, `permission: {"*": "deny"}`.
  - **v2 schema:** `"permissions": [{"action": "*", "resource": "*", "effect": "deny"}]`, `"policies": [{"action": "tool.use", "resource": "*", "effect": "deny"}]`, and `agents.js-classifier` with `mode: "primary"`, `steps: 1`, deny-all `permissions` (no legacy `enabled: false` MCP syntax).
- [ ] Guards against silent invalid-config ignore (`#54786`) by verifying `opencode debug config` / `opencode debug agent js-classifier` (cached per binary version + config hash) and failing closed if `js-classifier` or deny rules are absent.
- [ ] Invokes `opencode run --pure --dir <empty-tmp> --agent js-classifier --format json` (adding `--standalone` on **v2+ only** so the shared daemon cannot bypass per-run env vars; optional `--model <provider/model>`), keeps `--print-logs` off, sends prompt on closed UTF-8 `stdin`, and **never** passes `--dangerously-skip-permissions` or `--auto`.
- [ ] Parses NDJSON by concatenating `part.text` from `type == "text"` events without requiring a trailing `step_finish`, handles both top-level `error` and `part.type == "error"`, and **fails closed immediately (fatal error)** if any `type == "tool_use"` event appears.
- [ ] Uses strict timeout + process-tree termination (noting headless hangs on `429`/expired auth in error message) and reports isolation tier `best-effort, no Windows OS sandbox`.
- [ ] Tests cover v1 and v2 sidecar discovery, `--version` branching (`--standalone` only on v2+, v1 vs v2 config JSON), `debug config` fail-closed guard, NDJSON parsing with dropped `step_finish`, both error shapes, `tool_use` fail-closed rejection, forbidden-flag assertion, and timeout propagation.
