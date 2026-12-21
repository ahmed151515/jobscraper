# 04: `claude` and `codex` CLI presets with native binary discovery

**What to build:** Deliver working `claude` (`zero-tool`) and `codex` (`best-effort`) AI backends end-to-end across binary discovery, `js filter mode ai`, `js status`, and `js classify`, using direct native binary invocation on Windows without `.cmd`/`.ps1` wrappers.

**Blocked by:** 03 (Shared CLI runner, fatal-error abort, and pre-run rolling backup)

**Status:** ready-for-agent

- [ ] Binary discovery checks `ai.binary_path` (must exist and be usable) -> `PATH` -> known install paths: `%USERPROFILE%\.local\bin\claude.exe` for `claude`, and the vendored native `codex.exe` directly under npm's `@openai/codex` package (prepending its sibling `path/` dir when present) for `codex`, skipping `.cmd`/`.ps1` and `node.exe`.
- [ ] `claude` preset runs `claude -p --output-format json --json-schema <schema> --tools "" --strict-mcp-config --permission-mode dontAsk --no-session-persistence --bare` (optional `--model <id>`), sends the prompt on closed `stdin`, verifies exit code and `is_error`, extracts `structured_output` (falling back to validated `result` text), and reports isolation tier `zero-tool`.
- [ ] `codex` preset runs native `codex.exe` with top-level `-a never exec --skip-git-repo-check --ephemeral --ignore-user-config --ignore-rules --color never -s read-only -c web_search="disabled" -c features.shell_tool=false --output-schema <tmpfile> --json -C <empty-tmp>` (optional `-m <id>`), parses JSONL for `turn.completed` vs `turn.failed` and the final agent message, fails closed if `features.shell_tool=false` is rejected (never falling back to shell-enabled execution), and reports isolation tier `best-effort` with an honest note that `read-only` does not guarantee read isolation under `unelevated` Windows tokens.
- [ ] Fatal auth, quota/rate-limit (`429`, `usage_limit_reached`), missing binary, and sandbox/flag-rejection errors map to the fatal abort error type so remaining batches stay `Pending`.
- [ ] `js filter mode ai` validates binary resolvability locally (zero prompt/auth calls) and blocks switching to a missing preset; `js status` reports resolved binary status (`found`/`missing`) and isolation tag without leaking tokens or calling the CLI.
- [ ] Tests cover discovery order (including skipping `.cmd`/`.ps1`), exact argv, envelope/JSONL parsing, fail-closed flag rejection, fatal error classification, and `js filter mode ai` / `js status` behavior via injectable subprocess runner.
