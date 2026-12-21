# Research OpenCode CLI preset (latest docs vs local `1.14.17`)

Type: research
Status: resolved

## Question

What is the verified headless/non-interactive execution interface for **OpenCode CLI** (`opencode`, locally discovered at `C:\Users\ahmed\AppData\Local\OpenCode\opencode-cli.exe`, version `1.14.17`, **not on `PATH`**) from primary sources — prioritizing the **latest official documentation online** (`opencode.ai` / official GitHub repo) and explicitly comparing/flagging any differences against the locally installed `1.14.17` (which may be outdated)?

Specifically capture:

1. Exact command and flags for non-interactive single-turn execution (`opencode run`, `--pure`, `--dir`, `--model provider/model`, `--agent`, stdin prompt handling and EOF behavior).
2. Exact `--format json` stdout event schema (vs stderr/log noise) and whether any JSON Schema enforcement flag exists.
3. Tool-disabling, permission-deny, and config/session isolation (`OPENCODE_CONFIG_DIR`, `opencode.json` permissions, custom zero-tool agent, `--pure`, and Windows sandboxing limits — revisiting [ADR 0002](../../../docs/adr/0002-tool-denied-classifier-agent.md) where plan mode read `.bash_history`). Confirm whether `--dangerously-skip-permissions` stays strictly forbidden.
4. `opencode models [provider]` output format (plain text vs JSON, `--refresh`, whether it hits the network or reads local cache, and free/configured provider filtering).
5. Auth/session storage, env vars, failure modes (rate limit/quota, expired login, exit codes), and Windows invocation quirks (`CREATE_NO_WINDOW`, desktop vs standalone install paths).

Save findings with primary-source citations to `.scratch/agents-sources-scheduler/research/opencode-cli.md`.

## Answer

See [../research/opencode-cli.md](../research/opencode-cli.md).

Summary:
- **Version skew:** Locally installed `C:\Users\ahmed\AppData\Local\OpenCode\opencode-cli.exe` (off `PATH`) is **`1.14.17`** (Apr 2026, v1), a full major version behind latest upstream **`v2.6.5`** (released 2026-12-19 under `github.com/anomalyco/opencode`).
- **Execution & JSON output:** `opencode run --pure --dir <empty-tmp> --agent <name> --model <provider/model> --format json` (plus `--standalone` on v2+ to bypass the shared daemon on Windows port `45278`). Emits NDJSON (`step_start`, `text`, `tool_use`, `step_finish`, `reasoning`, `error`) on `stdout` with no CLI JSON Schema enforcement flag in either `1.14.17` or verified `v2.6.5` docs. Keep `--print-logs` off and capture `stderr` separately; always close `stdin` to avoid EOF hangs.
- **Isolation & tool denial:** OpenCode has no `--tools ""` flag and **no native Windows OS sandbox**; `plan` mode remains unsafe (ADR 0002 `.bash_history` lesson). `--dangerously-skip-permissions` (v1) and `--auto` (v2) stay strictly forbidden. Use a custom zero-tool primary agent + `OPENCODE_CONFIG_DIR` + `OPENCODE_DISABLE_PROJECT_CONFIG=1` + `OPENCODE_DISABLE_EXTERNAL_SKILLS=1` + `OPENCODE_DISABLE_CLAUDE_CODE=1`, verify resolved config via `debug config`/`debug agent` (invalid `opencode.json` can silently fall back and exit `0`, `#54786`), and note V1 (`permission` map, `mcp.<name>.enabled: false`) vs V2 (`permissions` last-match-wins array, `policies`, `mcp.servers.<name>.disabled: true`, `bash`→`shell`, `task`→`subagent`, `write`/`patch`→`edit`).
- **`opencode models [provider]`:** Plain-text `provider/model` list (`--verbose` adds metadata/costs, `--refresh` pulls `models.dev` cache at `%USERPROFILE%\.cache\opencode\models.json`); **no `--json` flag** in `1.14.17` or verified v2 docs. Set `OPENCODE_DISABLE_MODELS_FETCH=1` to avoid offline timeouts.
- **Storage, failures & Windows:** XDG-style paths under `%USERPROFILE%` (`.local\share\opencode` holds `opencode.db` / legacy `auth.json`). `429` / expired auth can hang instead of exiting non-zero in headless runs — enforce strict subprocess timeout + process-tree kill and spawn `opencode-cli.exe` directly with `CREATE_NO_WINDOW` (probe `PATH`, `%LOCALAPPDATA%\OpenCode\opencode-cli.exe`, and reported v2 desktop sidecar `%APPDATA%\ai.opencode.desktop\cli\<version>\opencode-cli.exe`).
