# Local Agent CLI Presets Research (`claude`, `codex`, `agy`, `gemini`)

Date: 2026-12-21
Ticket: [01-research-local-agent-clis.md](../issues/01-research-local-agent-clis.md)
Framing: [ADR 0002](../../../docs/adr/0002-tool-denied-classifier-agent.md) (superseded tool-denied agent), [ADR 0006](../../../docs/adr/0006-openai-compatible-classifier.md) (no-tool OpenAI-compatible HTTP classifier)

## Scope & Verification Note

Findings come from:
- Local read-only inspection on this Windows host (`Get-Command`, `where.exe`, `--version`, `--help`, npm shims, `@openai/codex/bin/codex.js`, and installed `@google/gemini-cli@0.49.0` bundle lines).
- Official vendor documentation via web search (`code.claude.com`, `developers.openai.com` / `github.com/openai/codex`, `antigravity.google`, `geminicli.com` / `github.com/google-gemini/gemini-cli`, `learn.microsoft.com`, `docs.python.org`).

No logins, billing calls, config-file reads, or prompt executions were triggered. Anything not directly observed in local `--help`/source or official doc references is explicitly marked **Unverified**.

---

## Cross-CLI Summary Matrix

| Capability | `claude` (Claude Code) | `codex` (OpenAI Codex CLI `0.125.0`) | `agy` (Antigravity CLI `1.1.15`) | `gemini` (Gemini CLI `0.49.0`) |
| --- | --- | --- | --- | --- |
| Local status | **Not installed** | Installed (`codex.cmd`/`.ps1` -> `codex.exe`) | Installed (`agy.exe`) | Installed (`gemini.cmd`/`.ps1` -> `node` + `gemini.js`) |
| Non-interactive invocation | `claude -p "<prompt>"` | `codex exec [OPTIONS] [PROMPT]` | `agy -p "<prompt>"` / `--print` | `gemini -p "<prompt>"` |
| Stdin prompt input | Supported (`cmd \| claude -p`) | Supported (`-` or omitted prompt; piped stdin appended as `<stdin>`) | `--input-format text\|stream-json` (plain-text stdin with `-p` unverified locally) | Supported (`-p` appended to stdin if any) |
| Model flag | `--model <alias\|id>` | `-m, --model <MODEL>` | `--model <id>` (+ `--effort low\|medium\|high`) | `-m, --model <model>` |
| Structured JSON output | `--output-format json\|stream-json` | `--json` (JSONL) or `-o <file>` | `--output-format json\|stream-json` | `-o, --output-format json\|stream-json` |
| JSON Schema enforcement | `--json-schema '<schema>'` | `--output-schema <FILE>` | `--json-schema <str\|path>` | **None** in `0.49.0 --help` |
| Disable all built-in tools | `--tools ""` (+ `--strict-mcp-config`) | No single flag verified; `-s read-only` + `-c 'web_search="disabled"'` | No CLI flag in `1.1.15`; `permissions.deny` in `settings.json` | No CLI flag in `0.49.0`; TOML Policy Engine `decision = "deny"` |
| Native Windows OS sandbox | Unverified (not installed) | Yes (`elevated` / `unelevated` restricted token) | Yes (AppContainer; Win 11 24H2+) | **No** (macOS `sandbox-exec` or containers only) |
| Config / session isolation | `--bare`, `--setting-sources`, `--no-session-persistence` | `--ignore-user-config`, `--ignore-rules`, `--ephemeral`, `-C <dir>` | `--disable-slash-commands` (`--settings` absent in `1.1.15 --help`) | `GEMINI_CLI_HOME` (see caveat), `--policy` / `--admin-policy` |
| Windows invocation | Native `claude.exe` | Call vendored `codex.exe` directly (skip `.cmd`/`.ps1` & `node`) | Call `agy.exe` directly | Call `node.exe bundle/gemini.js` directly (skip `.cmd`/`.ps1`) |

---

## 1. Claude Code (`claude`)

*Not installed locally; all details below come from official `code.claude.com` documentation summaries (CLI reference, headless mode, authentication, setup).*

### Non-interactive single-turn execution
- Flag: `-p` / `--print` (prints response to `stdout` and exits immediately).
- Stdin: accepts piped input (`cat file.txt | claude -p "Summarize"` or piped input with `-p`).
- Model: `--model <alias-or-id>` (aliases e.g. `sonnet`, `opus`, `haiku`, or full model IDs; overrides `ANTHROPIC_MODEL`).
- Turn / prompt / session controls:
  - `--max-turns <n>`: caps agentic turns in print mode (unlimited by default).
  - `--system-prompt <text>` / `--append-system-prompt <text>`: replaces or appends system prompt.
  - `--no-session-persistence`: skips writing transcripts to disk (print mode).
  - `--bare`: skips auto-discovery of hooks, skills, custom commands, subagents, auto-memory, and `CLAUDE.md` (directories explicitly passed via `--add-dir` still load).

### Structured JSON / schema output
- `--output-format text|json|stream-json`.
- `--json-schema '<schema>'`: constrains final output; populates `structured_output` in the JSON result object (omitted if valid structured output could not be generated — callers must check presence).
- Single-object `json` envelope fields (per official docs summary):
  - `result` (string)
  - `structured_output` (object, only when `--json-schema` succeeds)
  - `is_error` (boolean)
  - `subtype` (e.g. `"success"`)
  - `num_turns` (number)
  - `session_id` (string)
  - `total_cost_usd` (number, client-side estimate)
  - `permission_denials` (array)
- `stream-json`: newline-delimited JSON events.

### Tool-disabling, read-only, approval, and isolation
- **Strongest zero-tool option among the 4 CLIs:** `--tools ""` disables all built-in tools (docs also accept `"default"` or a comma-separated list).
- `--disallowedTools <list>` (also `--disallowed-tools`): removes named tools from context; deny rules override allow rules.
- `--allowedTools <list>` (also `--allowed-tools`): pre-approves specific tools.
- `--permission-mode <mode>`: `default`, `acceptEdits`, `plan` (read-only exploration), `auto`, `dontAsk` (auto-denies anything not explicitly pre-approved — suited for headless), `bypassPermissions`.
- `--strict-mcp-config`: ignores MCP servers from `.mcp.json`, `~/.claude.json`, and plugins; only loads servers passed via `--mcp-config` (so omitting `--mcp-config` blocks external MCP servers).
- `--setting-sources <list>`: comma-separated subset of `user`, `project`, `local`. **Unverified:** whether `--setting-sources ""` cleanly loads zero sources, and whether `--bare` + `--tools ""` fully removes Bash/Read/Edit (`--bare` docs mention basic Bash/read/edit defaults on its own).
- Recommend running with an empty `cwd` to avoid accidental repo context.

### Auth, environment variables, failure modes & exit codes
- Methods & precedence: env vars outrank interactive browser login (`claude auth login`).
  - `ANTHROPIC_API_KEY`: direct per-token API billing (takes precedence over subscription quota).
  - `CLAUDE_CODE_OAUTH_TOKEN`: long-lived headless/CI token generated via `claude setup-token`.
  - `ANTHROPIC_MODEL`: default model override.
- Exit codes: `0` on success, non-zero (typically `1`) on errors (including failed prompt-build for commands/skills in print mode). Always inspect both process exit code and JSON `is_error` / presence of `structured_output`.
- **Unverified:** distinct numeric exit codes for rate limit/quota vs expired login, and Windows native sandbox options (not installed locally to inspect `--help`).

### Windows installation & invocation
- Official native installer (`irm https://claude.ai/install.ps1 | iex` or CMD `install.cmd`) places a native binary at `%USERPROFILE%\.local\bin\claude.exe` (no `.cmd`/`.ps1` shim layer).

---

## 2. OpenAI Codex CLI (`codex`)

*Verified locally via `codex --version`, `codex --help`, `codex exec --help`, `codex exec resume --help`, `codex sandbox --help`, `codex.ps1`, `codex.cmd`, `codex.js`, and official docs (`developers.openai.com`, `github.com/openai/codex`).*

### Non-interactive single-turn execution
- Subcommand: `codex exec [OPTIONS] [PROMPT]` (alias: `codex e`).
- Stdin (verbatim from local `codex exec --help`):
  > "Initial instructions for the agent. If not provided as an argument (or if `-` is used), instructions are read from stdin. If stdin is piped and a prompt is also provided, stdin is appended as a `<stdin>` block"
- Model & config:
  - `-m, --model <MODEL>`
  - `-c, --config <key=value>` (dotted TOML override, repeatable)
  - `--enable <FEATURE>` / `--disable <FEATURE>` (equivalent to `-c features.<name>=true|false`)
  - `-p, --profile <CONFIG_PROFILE>`
  - `--oss` / `--local-provider lmstudio|ollama`
- Headless hygiene flags (local `0.125.0 --help`):
  - `--skip-git-repo-check`: required outside a Git repo (e.g. empty temp dir).
  - `--ephemeral`: do not persist session rollout files to disk.
  - `--ignore-user-config`: skip `$CODEX_HOME/config.toml`; **auth still uses `CODEX_HOME`**.
  - `--ignore-rules`: skip user/project execpolicy `.rules` files.
  - `--color never|always|auto`.
  - `-C, --cd <DIR>`: sets working root.
- **Flag placement quirk:** `-a, --ask-for-approval <untrusted|on-failure|on-request|never>` is defined on top-level `codex`, **not** listed in `codex exec --help`. Locally, `codex -a never exec --help` parsed without error. Runtime acceptance of `codex -a never exec ...` vs `-c approval_policy="never"` is **unverified** (no API call run). Also note upstream config docs deprecate/remove `untrusted` in newer config versions even though local `0.125.0 --help` still prints it.

### Structured JSON / schema output
- `--output-schema <FILE>`: path to JSON Schema file describing the final response shape (must be a file path, not inline string).
- `-o, --output-last-message <FILE>`: writes final agent message directly to a file.
- `--json`: prints JSONL event stream to `stdout`. Docs report lifecycle events:
  - `{"type": "thread.started", "thread_id": "..."}`
  - `{"type": "turn.started"}`
  - `{"type": "item.completed", "item": {...}}` (e.g. `agent_message`, tool calls)
  - `{"type": "turn.completed", "usage": {...}}` **or** `{"type": "turn.failed", "error": {...}}`
- Progress/diagnostics go to `stderr` per official docs.
- **Local noise observed:** Under this restricted sandbox, `codex` printed `WARNING: failed to clean up stale arg0 temp dirs: Access is denied. (os error 5)` and `WARNING: proceeding, even though we could not update PATH: ...` before help/version output. Stream separation (stdout vs stderr) for these warnings was **unverified** separately.

### Tool-disabling, read-only, approval, and isolation
- **No single verified `--tools ""` flag** in local `codex exec --help`.
- `-s, --sandbox <read-only|workspace-write|danger-full-access>`: `codex exec` defaults to `read-only` (docs); pass `-s read-only` explicitly to lock it.
- Disabling web search: `-c 'web_search="disabled"'` (from upstream docs/issues; **unverified** locally).
- Disabling shell tool: `features.shell_tool` exists in upstream issues/source references, **unverified** in local `0.125.0` because `codex features list` failed with `Failed to read config file C:\Users\ahmed\.codex\config.toml: Access is denied. (os error 5)`.
- Windows sandbox architecture (local `codex sandbox --help` + binaries + official docs):
  - Ships `codex-windows-sandbox-setup.exe` and `codex-command-runner.exe`.
  - `[windows] sandbox = "elevated" | "unelevated"` in `config.toml`:
    - `elevated`: lower-privilege local accounts (`CodexSandboxOffline`, `CodexSandboxOnline`), filesystem ACLs, firewall rules, restricted tokens.
    - `unelevated`: legacy fallback using write-restricted tokens under the caller's user account; docs/issues note deny-read overlays are limited under unelevated tokens.
  - Known Windows failure mode from upstream issues: `os error 32` / `helper_unknown_error` file locks on ACL targets / `node_repl.exe` during sandbox setup.
- **Security implication vs ADR 0002/0006:** `read-only` + empty `-C <dir>` blocks writes, **not necessarily reads** of `.jobscraper/` or personal files if the agent has a shell/read tool and runs under the user's account (`unelevated` or readable ACLs). Do not assume zero-tool parity with ADR 0006 without verifying `features.shell_tool=false` (or OS ACLs/container isolation).

### Auth, environment variables, failure modes & exit codes
- Stored auth: `$CODEX_HOME/auth.json` (default `%USERPROFILE%\.codex\auth.json`), managed by `codex login` / `codex logout`.
- Env vars (official docs):
  - `CODEX_API_KEY`: API key scoped to a non-interactive `codex exec` run (preferred inline).
  - `OPENAI_API_KEY`: used for OpenAI/custom `env_key` providers.
  - `CODEX_ACCESS_TOKEN`: ChatGPT/Codex access token.
  - `CODEX_HOME`: overrides config/auth/state root.
  - `CODEX_NON_INTERACTIVE`: set to `1`/`true`/`yes` to suppress install/update prompts.
- Failure modes:
  - **Stdin EOF hang** in non-TTY contexts (reported in `openai/codex` issues): explicitly close stdin (`subprocess.DEVNULL` / `< NUL`) when passing prompt as argv.
  - Rate limits / quota: HTTP `429`, `turn_rate_limit_exceeded`, `usage_limit_reached`, capacity errors. Avoid blind tight retries.
- Exit codes:
  - `0`: success.
  - `1`: startup/validation/runtime errors (e.g. `std::process::exit(1)` in `codex-rs/exec` on unreadable/invalid `--output-schema`).
  - `2`: cited by one search summary for `--output-schema` validation failure (**unverified** directly against local binary/source).
  - In `--json` mode, inspect terminal event (`turn.completed` vs `turn.failed`) in addition to exit code.

### Windows invocation
- npm installs `codex` (POSIX shell), `codex.cmd`, and `codex.ps1` in `C:\Users\ahmed\AppData\Roaming\npm\`.
- `codex.cmd` runs `"%_prog%" "%dp0%\node_modules\@openai\codex\bin\codex.js" %*`.
- `codex.js` (read directly, lines 117–178) resolves the platform native binary and calls `child_process.spawn(binaryPath, ...)` while prepending the vendor `path/` directory (`rg.exe`) to `PATH` and setting `CODEX_MANAGED_BY_NPM=1`.
- **Recommendation:** Spawn the vendored native `codex.exe` directly (skip `.cmd`, `.ps1`, and `node.exe`), prepend its sibling `path\` dir if needed, and pass prompts over stdin. Verified `codex.exe --version` returned `codex-cli 0.125.0`.

---

## 3. Antigravity CLI (`agy`)

*Verified locally via `agy --version` and `agy --help` (outside sandbox; see Section 6), plus `antigravity-guide` skill (`references/cli.md`) and official `antigravity.google` docs via search.*

### Non-interactive single-turn execution
- Flags (verbatim from local `agy 1.1.15 --help`):
  - `-p`, `--print`, `--prompt`: "Run a single prompt non-interactively and print the response"
  - `--model`: model for the current CLI session
  - `--effort`: `low|medium|high`
  - `--print-timeout`: timeout for print mode wait (local default: `5m0s`; note web docs also show `0` in newer/other docs — trust local `1.1.15` default `5m0s`)
  - `--disable-slash-commands`: disable slash command and skill expansion in print mode
  - `--input-format`: `text` (default) or `stream-json` ("reads one NDJSON message per line from stdin and runs a turn for each; it requires `--output-format stream-json`")
  - `--agent`: agent for the current CLI session (`agy agents` lists available agents)
  - `--add-dir`: add a directory to the workspace (repeatable)
  - `--project` / `--new-project`
- **Version mismatch caught:** Web search referenced a `--settings <json-or-file>` flag on `antigravity.google` docs, but **`--settings` is NOT present in local `agy 1.1.15 --help`**.
- Plain-text stdin with `-p` (vs `--input-format stream-json`): **unverified** locally without invoking a prompt/billing call.

### Structured JSON / schema output
- `--output-format`: `text` (default), `json`, `stream-json`.
- `--json-schema`: JSON schema string or path to a schema file (for `stream-json`, applies only to the final result).
- `stdout` holds response/JSON; diagnostics go to `stderr` (per `antigravity.google` headless docs).
- Official `json` envelope fields (per `antigravity.google` search results; **exact field names in `1.1.15` unverified locally** without running a billed prompt):
  - `conversation_id` (string; search snippets also mention `session_id` in some docs — verify with one real smoke test when integrating)
  - `status` (string, e.g. `"SUCCESS"`, `"ERROR"`)
  - `response` (string)
  - `error` (string, present only on failure)
  - `duration_seconds` (number)
  - `num_turns` (number)
  - `structured_output` (object, only when `--json-schema` is provided)
  - `json_schema` (object, only when `--json-schema` is provided)
  - `usage`: `{ input_tokens, output_tokens, thinking_tokens, cache_read_tokens, total_tokens }`
- `stream-json`: NDJSON events (`init`, incremental `step_update`, final `result`).

### Tool-disabling, read-only, approval, and isolation
- **No `--tools ""` or `--disallowedTools` CLI flag** in local `agy 1.1.15 --help`.
- `--mode <accept-edits|plan>`: `plan` is read-only planning (like ADR 0002's warning, planning modes can still read files).
- `--sandbox`: enables terminal sandbox restrictions. On Windows (`antigravity.google/docs/sandbox.md`), uses **AppContainer** (requires Windows 11 24H2+; this machine is `10.0.26300.0`). Docs note folders outside the user profile are readable (not writable) and other user profiles are hidden. If the OS sandbox is unavailable, docs state `--sandbox` gracefully bypasses without crashing — **fail-open risk** on unsupported Windows builds.
- Permissions engine (`Deny > Ask > Allow`) configured persistently in `~/.gemini/antigravity-cli/settings.json` (`permissions.deny`, e.g. `command(...)`, `fs(...)`). In headless mode without `--dangerously-skip-permissions`, actions requiring interactive approval soft-deny/reject instead of hanging.
- **Security implication vs ADR 0002/0006:** Because `1.1.15` has no per-invocation `--settings` or `--tools ""` flag, disabling all file/shell tools relies on persistent `settings.json` deny rules or a dedicated `--agent` definition (`agy agents`), not an isolated command-line invocation alone. Read access to `.jobscraper/` inside the user profile under `--sandbox` is **unverified**.

### Auth, environment variables, failure modes & exit codes
- Cached credentials from an initial interactive `agy` login (Google personal/Workspace, enterprise SSO, or GCP project).
- Unauthenticated headless run exits immediately with an authentication-required error rather than hanging or opening a browser (`antigravity.google` headless docs).
- `AGY_ADC_AUTH=true` enables Application Default Credentials for enterprise/GCP headless setups.
- Failure modes: HTTP `429` / `RESOURCE_EXHAUSTED` (quota/rate limit; text vs image quotas are separate), timeout (`--print-timeout`), interrupted turn (`finished_reason: "interrupted"`).
- Exit codes: `0` success, `1` / non-zero on error, timeout, interruption, or missing auth. Detailed distinct exit codes: **unverified** in public docs.

### Windows invocation
- Native executable (`agy.exe`) — no `.cmd`/`.ps1` shim layer. Can be spawned directly via `subprocess` with `CREATE_NO_WINDOW`.

---

## 4. Gemini CLI (`gemini`)

*Verified locally via `gemini --version`, `gemini --help`, `gemini.ps1`, `gemini.cmd`, installed `@google/gemini-cli@0.49.0` bundle (`bundle/gemini.js`, `bundle/chunk-VLV2BYPM.js`), and official docs (`geminicli.com`, `github.com/google-gemini/gemini-cli`).*

### Non-interactive single-turn execution
- `-p, --prompt <text>`: "Run in non-interactive (headless) mode with the given prompt. Appended to input on stdin (if any)."
- `-m, --model <model>`
- `-e, --extensions <list>`: extensions to use ("If not provided, all extensions are used").
- `--skip-trust`: trust current workspace for this session (otherwise untrusted workspace exits `55`).
- `--session-id <uuid>` / `-r, --resume` / `--session-file`
- `--include-directories <list>`: additional workspace directories.
- `--raw-output` / `--accept-raw-output-risk`: leave off (default sanitizes ANSI escape sequences).

### Structured JSON / schema output
- `-o, --output-format text|json|stream-json`.
- **No `--json-schema` flag** in local `0.49.0 --help` (must request strict JSON in prompt and validate client-side, matching ADR 0006's parser strategy).
- **Exact `json` envelope verified in installed `bundle/chunk-VLV2BYPM.js:368994-369022` (`JsonFormatter`):**
  ```json
  {
    "session_id": "<optional string>",
    "response": "<optional string, ANSI-stripped>",
    "stats": { "...": "optional object" },
    "error": { "type": "<string>", "message": "<ANSI-stripped>", "code": "<optional>" },
    "warnings": ["<optional ANSI-stripped strings>"]
  }
  ```
- `stream-json` emits JSONL events (`init`, `message`, `tool_use`, `tool_result`, `error`, `result`; `StreamJsonFormatter` in `bundle/chunk-VLV2BYPM.js:369025`).
- **Local noise observed:** Inside this restricted sandbox, `gemini --version` and `gemini --help` printed `Critical failure reading project registry: Error: EPERM: operation not permitted, open 'C:\Users\ahmed\.gemini\projects.json'` stack traces (still exited `0`). Whether those go strictly to `stderr` was **unverified** (stdout/stderr were merged in tool output).

### Tool-disabling, read-only, approval, and isolation
- **No `--tools ""` CLI flag** in local `0.49.0 --help`.
- `--approval-mode <default|auto_edit|yolo|plan>`: `plan` is read-only planning (still allows reading files). In headless mode, any `ask_user` decision automatically becomes `deny` per Policy Engine docs.
- `--policy <path>` / `--admin-policy <path>` (repeatable/comma-separated): loads TOML Policy Engine rules. Docs state a global `deny` decision removes the tool from the model's context.
  ```toml
  [[rule]]
  toolName = "run_shell_command"
  decision = "deny"
  priority = 1000
  deny_message = "Disabled in headless mode."
  ```
  - **Note on wildcards:** `bundle/chunk-VLV2BYPM.js:273694` checks `parsed.toolName === "*"` gated on `options.allowWildcards === true`, and `265071` handles MCP wildcards (`serverName_*`). Whether a single `toolName = "*"` policy denies all built-in tools (including file reads) in `0.49.0` is **unverified** without running a headless test — explicitly enumerate or test before trusting it.
- Legacy `--allowed-tools` and `tools.exclude` are deprecated in favor of the Policy Engine (local `--help` explicitly marks `--allowed-tools` deprecated).
- **`GEMINI_CLI_HOME` isolation nuance (verified in installed bundle):**
  - `bundle/chunk-VLV2BYPM.js:243247-243250`: `homedir()` returns `process.env["GEMINI_CLI_HOME"] || os.homedir()`, so `getGlobalGeminiDir()` resolves to `<GEMINI_CLI_HOME>/.gemini` (redirecting `settings.json`, `projects.json`, OAuth tokens, history, etc.).
  - Inconsistency in `bundle/gemini.js:42-43`: early startup reads `path.join(process.env["GEMINI_CLI_HOME"] || join(os.homedir(), ".gemini"), "settings.json")` directly (without appending `.gemini`) to check `advanced.autoConfigureMemory`.
- **Windows sandbox limitation (verified in `bundle/chunk-VLV2BYPM.js:247717, 366550`):** `-s, --sandbox` / `GEMINI_SANDBOX` only supports macOS `/usr/bin/sandbox-exec` or container runtimes (`docker`, `podman`, `runsc`, `lxc`). There is **no native Windows OS sandbox** built into `gemini-cli 0.49.0`.

### Auth, environment variables, failure modes & exit codes
- Methods (verified in `bundle/chunk-VLV2BYPM.js:269720` error message + docs): cached interactive OAuth login, `GEMINI_API_KEY`, or Application Default Credentials (ADC). Non-interactive sessions without auth throw `FatalAuthenticationError` immediately.
- Env vars: `GEMINI_API_KEY`, `GEMINI_CLI_HOME`, `GEMINI_SANDBOX`, `NO_BROWSER=true`.
- **Exact exit codes verified in installed `bundle/chunk-VLV2BYPM.js:243756-243811`:**
  - `0`: success
  - `1`: general error / API failure (docs)
  - `41`: `FatalAuthenticationError`
  - `42`: `FatalInputError`
  - `44`: `FatalSandboxError`
  - `52`: `FatalConfigError`
  - `53`: `FatalTurnLimitedError`
  - `54`: `FatalToolExecutionError`
  - `55`: `FatalUntrustedWorkspaceError`
  - `130`: `FatalCancellationError`

### Windows invocation
- npm installs `gemini` (POSIX shell), `gemini.cmd`, and `gemini.ps1` in `C:\Users\ahmed\AppData\Roaming\npm\`.
- `gemini.cmd` runs `"%_prog%" "%dp0%\node_modules\@google\gemini-cli\bundle\gemini.js" %*`.
- **No native `.exe`.** **Recommendation:** Invoke `node.exe` directly with the resolved `bundle\gemini.js` path (skipping `.cmd`/`.ps1` shims) and pass prompts over stdin.

---

## 5. Windows Invocation Quirks (All Presets)

Sources: `learn.microsoft.com` (`CreateProcessW` docs, `cmd.exe` limits), `docs.python.org` (`subprocess` Windows constants), and direct inspection of local shims.

1. **Avoid `.cmd` / `.ps1` shims:**
   - Running a `.cmd` shim routes through `cmd.exe`, capping command lines at **8,191 characters** and introducing `cmd.exe` metacharacter escaping/injection hazards (`&`, `|`, `^`, `%`, `!`, quotes).
   - Running a `.ps1` shim incurs PowerShell startup latency and execution-policy friction.
   - Instead, spawn native executables directly: `claude.exe`, `agy.exe`, vendored `codex.exe`, and `node.exe <path-to-gemini.js>`.
2. **Command-line length limits & stdin:**
   - `CreateProcessW` `lpCommandLine` cap: **32,767 characters** (including null terminator).
   - Always pass untrusted posts/prompts on **stdin** rather than argv — avoids both length caps, escaping bugs, and leaking content in process lists.
   - Always close stdin (`subprocess.DEVNULL` or close pipe after write) so `codex exec` does not block waiting for EOF.
3. **Suppressing flashing console windows from `pythonw.exe` / windowless launchers:**
   - In Python `subprocess`, pass `creationflags=subprocess.CREATE_NO_WINDOW` (`0x08000000` — note: distinct from `DETACHED_PROCESS = 0x00000008`), `shell=False`, and explicit `stdin`/`stdout`/`stderr` pipes or `DEVNULL`.
   - Applies to console subsystems (`codex.exe`, `agy.exe`, `claude.exe`, `node.exe`) spawned from a GUI/windowless launcher like `pythonw.exe`.
4. **Always parse `stdout` defensively and capture `stderr` separately:**
   - Even with JSON output enabled, sandbox/runtime warnings or `EPERM` stack traces can occur in restricted environments. Never merge `stderr=subprocess.STDOUT` when parsing JSON/JSONL.

---

## 6. Local Machine Findings

Inspected 2026-12-21:
- **OS:** `Microsoft Windows NT 10.0.26300.0` (Windows 11 build 26300; meets AppContainer requirement for `agy --sandbox`).
- **Node.js:** `v24.14.1` (satisfies `gemini-cli` `>=20` and `codex` `>=16`).
- **`python` on PATH:** Resolved to Windows Store alias `C:\Users\ahmed\AppData\Local\Microsoft\WindowsApps\python.exe` (failed with "cannot be accessed by the system" inside sandbox; note only for context — real launcher venv/executable not probed).
- **`claude`:** **Not installed.** Missing from `PATH` (`Get-Command` and `where.exe`) and absent from `%USERPROFILE%\.local\bin\claude.exe`, `%LOCALAPPDATA%\Programs\claude\claude.exe`, `%APPDATA%\npm\claude.{cmd,ps1}`, and `%USERPROFILE%\.claude\local\claude.exe`.
- **`codex`:** Installed globally via npm (`@openai/codex@0.125.0`), shims at `C:\Users\ahmed\AppData\Roaming\npm\codex`, `codex.cmd`, `codex.ps1`.
  - Vendored native binaries under `C:\Users\ahmed\AppData\Roaming\npm\node_modules\@openai\codex\node_modules\@openai\codex-win32-x64\vendor\x86_64-pc-windows-msvc\`:
    - `codex\codex.exe` (220,304,176 bytes) — verified callable directly (`codex-cli 0.125.0`).
    - `codex\codex-command-runner.exe` (766,768 bytes)
    - `codex\codex-windows-sandbox-setup.exe` (687,920 bytes)
    - `path\rg.exe` (4,266,496 bytes)
  - Inside restricted sandbox: emitted `WARNING` lines on `C:\Users\ahmed\.codex\tmp\arg0\...`; `codex features list` and `codex login status` exited with `Failed to read config file C:\Users\ahmed\.codex\config.toml: Access is denied. (os error 5)`.
- **`agy`:** Installed at `C:\Users\ahmed\AppData\Local\agy\bin\agy.exe` (184,010,392 bytes; plus leftover `agy.exe.1787147754769721900.old`, 183,233,176 bytes). Version `1.1.15`.
  - Inside restricted sandbox: failed to launch (`Access is denied`). Ran cleanly outside sandbox (`BypassSandbox: true`).
- **`gemini`:** Installed globally via npm (`@google/gemini-cli@0.49.0`), shims at `C:\Users\ahmed\AppData\Roaming\npm\gemini`, `gemini.cmd`, `gemini.ps1`, entry script `C:\Users\ahmed\AppData\Roaming\npm\node_modules\@google\gemini-cli\bundle\gemini.js`.
  - Inside restricted sandbox: printed `EPERM` stack traces trying to open `C:\Users\ahmed\.gemini\projects.json`, but exited `0` for `--version` and `--help`.

---

## Implications for Agent Preset Design (Unresolved / Needs Follow-up Verification)

- **Zero-tool parity with ADR 0002 / ADR 0006:** Only `claude` advertises a single-flag complete built-in tool removal (`--tools ""`). `codex`, `agy`, and `gemini` remain full coding agents unless additional isolation/policy checks are proven:
  - Test `codex -a never exec -s read-only -c 'web_search="disabled"' -c 'features.shell_tool=false'` (or inspect `codex features list` outside sandbox) to confirm whether shell/file tools can actually be removed.
  - Test `gemini --policy <deny-all.toml>` to confirm whether `toolName = "*"` (or explicit built-in tool list) removes all tools from context in `0.49.0`, and verify `--skip-trust` + empty cwd behavior with `GEMINI_CLI_HOME`.
  - Test `agy -p --output-format json --json-schema ... --sandbox` once with an explicit prompt to verify: (a) exact JSON envelope field (`conversation_id` vs `session_id`), (b) plain-text stdin vs `--input-format stream-json`, and (c) whether `.jobscraper/` inside `%USERPROFILE%` is readable under Windows AppContainer.
- **Schema validation:** Because `gemini 0.49.0` lacks `--json-schema`, the runner must keep ADR 0006-style client-side JSON extraction/validation regardless of preset.
