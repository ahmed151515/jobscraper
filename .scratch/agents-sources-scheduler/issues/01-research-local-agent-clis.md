# Research local agent CLI presets (claude, codex, agy, gemini)

Type: research
Status: resolved

## Question

What are the verified headless/non-interactive execution interfaces for the four planned AI CLI presets — `claude` (Claude Code), `codex` (OpenAI Codex CLI), `agy` (Antigravity CLI), and `gemini` (Gemini CLI) — from primary sources (official documentation and local `--help` / `--version` inspection where installed)?

Specifically capture, per CLI:

1. Exact command and flags for non-interactive single-turn execution (stdin vs prompt argument, model selection flag if any).
2. Structured JSON / schema output support and exact stdout envelope format (vs progress/log noise on stdout or stderr).
3. Tool-disabling, read-only, approval, and sandbox/empty-directory options to restrict untrusted input from accessing files, shell commands, or `.jobscraper/`.
4. Authentication/session model, environment variables, and failure modes (rate limit/quota, expired login, exit codes).
5. Windows invocation quirks (`.ps1` / `.cmd` shims vs native `.exe`, quoting limits, avoiding flashing console windows via `CREATE_NO_WINDOW` when invoked from `pythonw.exe` or a windowless launcher).
6. Local installation findings on this machine (`codex.ps1`, `agy.exe`, `gemini.ps1`, and confirming `claude` status).

Save findings with primary-source citations to `.scratch/agents-sources-scheduler/research/local-agent-clis.md`.

## Answer

See full verified findings and primary-source citations in [local-agent-clis.md](../research/local-agent-clis.md).

Key takeaways:
- **Local install status (Windows 11 build `26300`, Node `v24.14.1`):** `codex-cli 0.125.0` (npm shim wrapping vendored native `codex.exe`), `agy 1.1.15` (native `C:\Users\ahmed\AppData\Local\agy\bin\agy.exe`), and `gemini 0.49.0` (npm shim -> `node` + `bundle/gemini.js`) are installed; `claude` is **not installed**.
- **Headless + JSON / schema:**
  - `claude`: `-p`, `--output-format json|stream-json`, `--json-schema` (`structured_output`).
  - `codex`: `exec` (stdin supported), `--json` (JSONL), `--output-schema <file>`, `-o <file>`. Note `-a` lives on top-level `codex`, not `codex exec --help`.
  - `agy`: `-p`/`--print`, `--output-format json|stream-json`, `--json-schema <str|path>`, `--print-timeout` (local default `5m0s`). Note `--settings` is absent in local `1.1.15 --help`.
  - `gemini`: `-p`, `-o/--output-format json|stream-json` (`{ session_id?, response?, stats?, error?, warnings? }` verified in `bundle/chunk-VLV2BYPM.js`), **no `--json-schema`** (keep client-side JSON validation).
- **Tool-disabling / isolation (vs ADR 0002 & ADR 0006):** Only `claude` documents single-flag full built-in tool removal (`--tools ""` + `--strict-mcp-config` + `--permission-mode dontAsk`). `codex`, `agy`, and `gemini` lack a verified single flag to strip all tools: `codex` relies on `-s read-only` + Windows restricted-token sandbox (`elevated`/`unelevated`) + `-c` overrides (`features.shell_tool` unverified locally); `agy` relies on `--sandbox` (Windows AppContainer, fails open if unavailable per docs) + persistent `settings.json` `permissions.deny`; `gemini` has **no native Windows OS sandbox** in `0.49.0` and relies on TOML `--policy` deny rules (`toolName = "*"` unverified) + `GEMINI_CLI_HOME` (note early-startup `bundle/gemini.js:42` path mismatch).
- **Exit codes / auth:** `gemini` exit codes verified in `0.49.0` bundle (`0`, `1`, `41` auth, `42` input, `44` sandbox, `52` config, `53` turn-limit, `54` tool-exec, `55` untrusted-workspace, `130` cancelled). Others use `0`/non-zero (`1`, plus `codex` `2` cited unverified); all require inspecting JSON error/terminal fields and handling rate limits (`429`) and `codex` non-TTY stdin EOF hangs.
- **Windows invocation:** Skip `.cmd`/`.ps1` shims (avoids `cmd.exe` 8,191-char limit & batch escaping bugs) by spawning `claude.exe`, `agy.exe`, vendored `codex.exe`, or `node.exe <gemini.js>` directly with `shell=False`, `creationflags=subprocess.CREATE_NO_WINDOW` (`0x08000000`), stdin prompts, closed stdin when unused, and separate `stdout`/`stderr` pipes.
