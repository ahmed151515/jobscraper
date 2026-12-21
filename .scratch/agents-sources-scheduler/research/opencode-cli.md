# OpenCode CLI Preset Research (Latest Docs vs Local `1.14.17`)

Date: 2026-12-21
Ticket: [10-research-opencode-cli.md](../issues/10-research-opencode-cli.md)
Companion report: [local-agent-clis.md](local-agent-clis.md)
Framing: [ADR 0002](../../../docs/adr/0002-tool-denied-classifier-agent.md) (superseded tool-denied opencode agent), [ADR 0006](../../../docs/adr/0006-openai-compatible-classifier.md) (no-tool OpenAI-compatible HTTP classifier)

## Scope & Verification Note

Findings come from:
- **Official upstream repository & docs (primary sources via web search):** `https://github.com/anomalyco/opencode` (originally associated with SST; now maintained under the `anomalyco` org), `https://github.com/anomalyco/opencode/releases/tag/v2.6.5`, `https://opencode.ai` documentation (CLI, Agents, Permissions, Policies, MCP, Service/Server, Enterprise, V2 Migration, Downloads), `https://opencode.ai/changelog`, and `models.dev`.
- **Latest upstream version observed online:** **`v2.6.5`**, released **2026-12-19** ([anomalyco/opencode releases](https://github.com/anomalyco/opencode/releases/tag/v2.6.5)).
- **Local read-only inspection on this Windows host (2026-12-21):** `Get-Command`, `Get-ChildItem`, and read-only `--version`, `--help`, subcommand `--help`, and `debug paths` on `C:\Users\ahmed\AppData\Local\OpenCode\opencode-cli.exe` (**`1.14.17`**, file timestamp `2026-04-19`; upstream `v1.14.17` released mid-April 2026, ~2026-04-18).

No logins, billing calls, network model refreshes (`opencode models`), credential/database reads (`auth.json`, `opencode.db`, `opencode auth list`), agent listings (`opencode agent list`), or prompt executions (`opencode run`) were triggered. Anything not directly observed in local `--help` / `debug paths` or confirmed primary docs/source references is explicitly marked **Unverified**.

> [!WARNING]
> **Major version skew (v1 vs v2):** The locally installed desktop CLI (`1.14.17`, April 2026) is a **v1** release, roughly **8 months and a full major version behind** latest upstream **`v2.6.5`** (December 2026). OpenCode v2 changes permission schemas (`permission` object → `permissions` ordered array), action names (`bash` → `shell`, `task` → `subagent`, `write`/`patch` → `edit`), MCP disabling (`enabled: false` → `disabled: true`), daemon architecture (shared background service + `--standalone`), and auto-approve flags (`--dangerously-skip-permissions` → `--auto`). V2 docs state v2 interprets legacy V1 config structures in memory, **unverified** for every zero-tool edge case — any preset targeting OpenCode must detect version (`--version`) and/or avoid relying solely on unverified schema translations.

---

## V1 (`1.14.17` Local) vs V2 (`v2.6.5` Online Docs) Comparison Matrix

| Capability | Local `1.14.17` (verified via `--help`) | Latest upstream `v2.6.5` docs / repo |
| --- | --- | --- |
| Release date | ~2026-04-18 (local exe `2026-04-19`) | 2026-12-19 (`releases/tag/v2.6.5`) |
| Official repo | `github.com/anomalyco/opencode` | `github.com/anomalyco/opencode` |
| Non-interactive command | `opencode run [message..]` | `opencode run [message..]` |
| Plugin isolation flag | `--pure` ("run without external plugins") | `--pure` ("run without external plugins") |
| Working dir flag | `--dir <path>` | `--dir <path>` |
| Model flag | `-m, --model <provider/model>` (+ `--variant`) | `-m, --model <provider/model>` (+ `--variant` / `#variant`) |
| Agent flag | `--agent <name>` | `--agent <name>` |
| JSON event output | `--format default\|json` | `--format default\|json` |
| JSON Schema enforcement flag | **None** in `1.14.17 run --help` | **None** verified in CLI (open requests `#9320`, `#10456`; SDK/V2 session API request `#65530`) |
| Auto-approve flag (**FORBIDDEN**) | `--dangerously-skip-permissions` | `--auto` (docs); `--dangerously-skip-permissions` also referenced in `run.ts` issues |
| Server / daemon model | `--attach <url>`, `--port <n>`, `-p/--password` (`OPENCODE_SERVER_PASSWORD`); **no `--standalone`** | Shared background service/daemon by default (Windows default port `45278`; macOS/Linux/WSL `49374`); **`--standalone`** runs a private server |
| Config permission schema | V1 `permission` map (`"*"`: `"deny"`, tool names incl. `bash`, `read`, `write`, `edit`, `glob`, `grep`, `webfetch`, `task`, `todowrite`) + deprecated `tools` booleans | V2 `permissions` ordered array (`{ action, resource, effect }`, last-match-wins) + hard `policies`; `bash`→`shell`, `task`→`subagent`, `write`/`patch`→`edit` |
| Agent step limit | `maxSteps` (deprecated in later v1) / `steps` (**exact `1.14.17` support unverified**) | `steps` (positive integer; strips tools on final step for summary) |
| MCP server disable key | V1 `opencode.json` schema (`enabled: false` — **unverified** directly in `1.14.17` binary) | V2 `mcp.servers.<name>.disabled: true` |
| `opencode models` flags | `[provider]`, `--pure`, `--verbose`, `--refresh` (**no `--json`**) | `[provider]`, `--pure`, `--verbose`, `--refresh` (**no `--json` verified**) |
| Native Windows OS sandbox | **None** | **None** (permissions/policies only; OS isolation requires external containers) |
| Windows install path | `%LOCALAPPDATA%\OpenCode\opencode-cli.exe` (Desktop bundle, off `PATH`) | npm `@opencode/cli`, standalone `opencode-cli.exe`, Desktop installer (reported sidecar path `%APPDATA%\ai.opencode.desktop\cli\<version>\opencode-cli.exe`); `winget`/`choco`/`scoop` not officially supported for v2 |

---

## 1. Non-Interactive Single-Turn Execution

### Local `1.14.17` flags (verbatim from `opencode-cli.exe run --help`)
- `opencode run [message..]` — positional `message` array (default `[]`).
- `--pure`: "run without external plugins" (`boolean`).
- `--dir`: "directory to run in, path on remote server if attaching" (`string`).
- `-m, --model`: "model to use in the format of provider/model" (`string`).
- `--variant`: "model variant (provider-specific reasoning effort, e.g., high, max, minimal)" (`string`).
- `--agent`: "agent to use" (`string`).
- `--format`: `default` (formatted) or `json` (raw JSON events); default `default`.
- `--thinking`: "show thinking blocks" (`boolean`, default `false`).
- `-f, --file`: "file(s) to attach to message" (`array`).
- `--command`: "the command to run, use message for args" (`string`).
- `-c, --continue` / `-s, --session` / `--fork` / `--share` / `--title`.
- `--attach <url>`: "attach to a running opencode server (e.g., http://localhost:4096)".
- `-p, --password <str>`: "basic auth password (defaults to `OPENCODE_SERVER_PASSWORD`)".
- `--port <number>`: "port for the local server (defaults to random port if no value provided)".
- `--print-logs` / `--log-level <DEBUG|INFO|WARN|ERROR>`: print logs to `stderr`.
- `--dangerously-skip-permissions`: "auto-approve permissions that are not explicitly denied (dangerous!)" (default `false`; **strictly forbidden** — see Section 3).

### Latest v2 (`v2.6.5`) additions / changes (per `opencode.ai` CLI & Service docs)
- `--standalone`: runs a private, isolated server instance for the invocation instead of connecting to the user's shared background service. Docs specifically recommend `--standalone` for CI/automation so per-invocation env vars (like provider API keys) reach the private server instead of an already-running daemon.
- `--auto`: documented v2 flag that auto-approves permissions not explicitly denied (analogous to `--dangerously-skip-permissions`; **also strictly forbidden**).
- Note: `--pure` disables *external plugins* only — it does **not** by itself disable global config (`~/.config/opencode`), auth storage (`opencode.db` / `auth.json`), MCP servers, built-in plugins, or project config. Do not treat `--pure` as a full isolation flag.
- Exact `v2.6.5 run --help` full flag list is **Unverified** (not installed locally).

### Stdin prompt handling & EOF behavior
- Official docs and `anomalyco/opencode` issues confirm `opencode run` reads piped `stdin` when prompt positional args are omitted or piped (`echo "..." | opencode run --format json ...`).
- **Known EOF hang risk (`anomalyco/opencode` issues):** Non-interactive `opencode run` has documented hang bugs when:
  1. `stdin` stays open without EOF (e.g., non-TTY pipes or SSH without `-n`); always write the full prompt and explicitly **close stdin** (or pass `subprocess.DEVNULL` when passing prompt via argv).
  2. The model invokes an interactive tool (`question` tool or an `ask` permission prompt) in a headless context with no TTY/stdin reader — stalls indefinitely instead of failing fast.
  3. On `429` rate limit / expired auth / daemon teardown bugs (Section 5), the CLI can hang after logging the error instead of exiting.
- **Unverified locally:** Exact behavior of `opencode-cli.exe 1.14.17 run` with UTF-8/Arabic/multi-line piped stdin + EOF and no positional `[message..]` on Windows (requires a live smoke test).

---

## 2. `--format json` Event Schema, Noise, and JSON Schema Enforcement

### NDJSON event stream (`stdout`)
When `--format json` is passed, `packages/opencode/src/cli/cmd/run.ts` emits **newline-delimited JSON (JSONL / NDJSON)** events to `stdout`, one object per line. Common envelope keys across events: `type`, `timestamp` (Unix epoch ms), `sessionID`, and `part`.

Event types observed in `anomalyco/opencode` issues/docs and `run.ts` references:
1. **`step_start`**: start of an agent step.
   ```json
   {
     "type": "step_start",
     "timestamp": 1767036059338,
     "sessionID": "ses_...",
     "part": {
       "id": "prt_...",
       "sessionID": "ses_...",
       "messageID": "msg_...",
       "type": "step-start",
       "snapshot": "<git-hash>"
     }
   }
   ```
2. **`text`**: assistant response text payload.
   ```json
   {
     "type": "text",
     "timestamp": 1767036060000,
     "sessionID": "ses_...",
     "part": {
       "type": "text",
       "text": "..."
     }
   }
   ```
   *(Additional `part` fields such as `id`, `sessionID`, `messageID`, `time` are **Unverified** without reading `run.ts` directly or capturing a live run.)*
3. **`tool_use`**: emitted on tool invocation/completion (must be treated as a **security/fail-closed violation** in our tool-denied Classifier!).
   ```json
   {
     "type": "tool_use",
     "timestamp": 1767036061199,
     "sessionID": "ses_...",
     "part": {
       "id": "prt_...",
       "callID": "call_...",
       "tool": "bash",
       "state": {
         "status": "completed",
         "input": { "command": "..." },
         "output": "...",
         "title": "..."
       }
     }
   }
   ```
4. **`step_finish`**: end of step with finish `reason`, `cost`, and `tokens` breakdown (verbatim sample from `anomalyco/opencode` issue report):
   ```json
   {
     "type": "step_finish",
     "timestamp": 1767790883443,
     "sessionID": "ses_...",
     "part": {
       "id": "prt_...",
       "sessionID": "ses_...",
       "messageID": "msg_...",
       "type": "step-finish",
       "reason": "tool-calls",
       "cost": 0.00121912,
       "tokens": {
         "input": 16954,
         "output": 85,
         "reasoning": 69,
         "cache": { "read": 5, "write": 0 }
       }
     }
   }
   ```
5. **`reasoning`**: referenced alongside `--thinking` in `run.ts` emit dispatcher; exact `part` payload fields are **Unverified**.
6. **`error`**: emitted on runtime/session/API errors; exact `error` vs `part` shape across v1.14.17 and v2.6.5 is **Unverified** (one issue snippet showed `part.type: "error"`, while other summaries describe a top-level `error` object — parser must handle both defensively!).

### Known `run.ts` stream reliability issues
- `anomalyco/opencode` issues document occasional **dropped trailing events** (e.g., missing `step_finish` or buffered `text` when the session transitions to idle before `stdout` flushes, especially in non-TTY/containerized pipes) and premature exit / hang races.
- Never assume `step_finish` is guaranteed to arrive; concatenate `text` events, fail closed if any `tool_use` or `error` event appears, and always validate exit code + extracted JSON.

### `stderr` / log noise
- Passing `--print-logs` directs structured logs to `stderr`. By default (without `--print-logs`), runtime logs write to `~/.local/share/opencode/log/opencode.log` (verified log dir via local `debug paths`).
- Historical `anomalyco/opencode` bugs leaked `console.log` / `models.dev` fetch errors to `stdout` before the logger initialized; later service-graph ordering patches redirected them to `opencode.log`.
- **Rule:** Keep `--print-logs` **off**, capture `stderr` separately (never `stderr=subprocess.STDOUT`), and parse `stdout` line-by-line defensively (ignoring non-JSON lines only as diagnostics, never silently swallowing `error` / `tool_use`).

### JSON Schema enforcement flag
- **None in local `1.14.17 run --help`** (no `--json-schema`, `--output-schema`, or `--schema`).
- **None verified in latest upstream `v2.6.5` CLI:** `anomalyco/opencode` issues `#9320` and `#10456` track adding CLI `--output-schema` / structured output for `opencode run`, and `#65530` tracks optional JSON Schema for V2 session API prompts.
- **Implication:** Matches `gemini 0.49.0` in [local-agent-clis.md](local-agent-clis.md) — `js classify` must prompt for strict JSON and perform ADR 0006-style client-side JSON extraction and schema validation.

---

## 3. Tool-Disabling, Permission-Deny, Isolation & Windows Sandboxing (Revisiting ADR 0002)

### Why ADR 0002's lesson still applies
In [ADR 0002](../../../docs/adr/0002-tool-denied-classifier-agent.md), OpenCode `plan` mode was rejected because it **read `.bash_history`** when processing untrusted Posts. That risk is unchanged: `plan` mode is read-only planning, not zero-tool, and OpenCode has **no `--tools ""` single-flag shortcut** (unlike `claude`).

### Built-in tools & MCP disabling
- **Local `1.14.17` built-in tools** (verbatim from `opencode-cli.exe agent create --help`):
  `bash, read, write, edit, glob, grep, webfetch, task, todowrite`
  *(Upstream also discusses `question`, `websearch`, and MCP tools `<server>_<tool>` — exact full list in `1.14.17` including `question`/`skill`/`lsp`/`list` is **Unverified** without running a live test or reading the `1.14.17` bundle.)*
- **Permission deny vs hiding from model context:**
  - In `anomalyco/opencode` issues, users note that `permission: "deny"` blocks tool *execution*, yet historically **could still expose denied tool schemas to the LLM** in some versions (unlike removing them via legacy `tools: { ...: false }` or V2's final-step tool stripping when `steps` is reached). Whether `permission: { "*": "deny" }` removes tool definitions from the LLM request in `1.14.17` or `v2.6.5` is **Unverified**.
- **MCP disabling:**
  - V2 docs specify `"disabled": true` under `mcp.servers.<name>` (NOT `"enabled": false`) plus wildcard permission deny (`"myserver_*": "deny"`) or hard `policies` (`{ "action": "tool.use", "resource": "myserver_*", "effect": "deny" }`).
  - **V1 vs V2 difference:** V1 used top-level `mcp.<name>.enabled: false`; V2 uses `mcp.servers.<name>.disabled: true`.
  - In our bundled isolated config (`OPENCODE_CONFIG_DIR`), declare **no MCP servers** at all and deny `"*"` (and explicitly deny `"bash"`, `"shell"`, `"read"`, `"write"`, `"edit"`, `"patch"`, `"glob"`, `"grep"`, `"webfetch"`, `"websearch"`, `"task"`, `"subagent"`, `"todowrite"`, `"question"`, `"*"` — verifying which keys `1.14.17` accepts without silently ignoring `opencode.json`!).
  - **Silent invalid-config trap (`anomalyco/opencode` issue `#54786`):** If `opencode.json` / `opencode.jsonc` has invalid JSON or fails schema validation, OpenCode can **silently ignore the file**, fall back to defaults, and exit `0`! That would silently drop our deny-all rules. **Always run `opencode debug config` or assert zero `tool_use` events + verify resolved agent permissions (`opencode debug agent <name>`) before trusting a bundled config.**

### Custom zero-tool agent (`ws-classifier` pattern from ADR 0002)
- Define a dedicated primary agent via `opencode.json` (or `.opencode/agents/<name>.md` in `OPENCODE_CONFIG_DIR`), invoke with `--agent <name>`, cap with `steps: 1` (note `maxSteps` was renamed to `steps` in V2; **exact `1.14.17` field acceptance unverified**), and set temperature `0` where supported.
  - **V1-style snippet (for `1.14.17` compatibility — test with `debug agent` first):**
    ```json
    {
      "$schema": "https://opencode.ai/config.json",
      "permission": { "*": "deny" },
      "agent": {
        "js-classifier": {
          "mode": "primary",
          "steps": 1,
          "permission": { "*": "deny" }
        }
      }
    }
    ```
  - **V2-style snippet (per `opencode.ai` v2 docs):**
    ```json
    {
      "$schema": "https://opencode.ai/config.json",
      "permissions": [
        { "action": "*", "resource": "*", "effect": "deny" }
      ],
      "policies": [
        { "action": "tool.use", "resource": "*", "effect": "deny" }
      ],
      "agents": {
        "js-classifier": {
          "mode": "primary",
          "steps": 1,
          "permissions": [
            { "action": "*", "resource": "*", "effect": "deny" }
          ]
        }
      }
    }
    ```
  - *Note:* V2 `permissions` is **last-match-wins** — put `{ "action": "*", "resource": "*", "effect": "deny" }` as the sole rule (or last rule). Note V2 docs state `policies` are hard binary rules that cannot be overridden by prompts or project files. Exact acceptance of `"action": "*"` in V2 `policies` is **Unverified**.

### Config & session isolation env vars
Key env vars in `anomalyco/opencode` (`global.ts` / `config.ts` / docs):
- **`OPENCODE_CONFIG_DIR`**: custom config directory (agents, commands, modes, plugins). **Critical ambiguity found in repo issues:** some versions/paths treat `OPENCODE_CONFIG_DIR` as *replacing* `~/.config/opencode` (`Flag.OPENCODE_CONFIG_DIR ?? Path.config`), while other loaders/patches *push/append* it alongside default lookup paths (e.g., global `AGENTS.md`). **Do not assume `OPENCODE_CONFIG_DIR` alone guarantees global `~/.config/opencode` plugins/MCP/instructions are ignored** — smoke-test with `opencode debug config` and `opencode debug agent <name>`!
- **`OPENCODE_DISABLE_PROJECT_CONFIG=1`**: skips project-level `opencode.json` / `.opencode/` / `AGENTS.md` / `CLAUDE.md` discovery in cwd/ancestors.
- **`OPENCODE_DISABLE_DEFAULT_PLUGINS=1`**: disables bundled built-in plugins (note: check if any default auth plugin is required for provider login before setting!).
- **`OPENCODE_DISABLE_EXTERNAL_SKILLS=1`**: stops scanning external skill dirs (e.g. `.agents/`).
- **`OPENCODE_DISABLE_CLAUDE_CODE=1`**: disables `~/.claude/` / `CLAUDE.md` / Claude skills & prompt compatibility loading (cascades to `OPENCODE_DISABLE_CLAUDE_CODE_SKILLS` and `OPENCODE_DISABLE_CLAUDE_CODE_PROMPT`).
- **`OPENCODE_PERMISSION`**: inline JSON string overriding permission rules (e.g. `'{"*": "deny"}'`). Precedence against V2 `permissions` / `policies` / user config is **Unverified** — test before relying on it.
- **`OPENCODE_CONFIG`**: path to a single config file loaded between global and project layers.
- **`OPENCODE_CONFIG_CONTENT`**: inline JSON runtime config override.
- **`OPENCODE_DISABLE_MODELS_FETCH=1`**: skips outbound `models.dev` fetch on startup (uses cached/bundled catalog).
- **`OPENCODE_DISABLE_FREE_MODELS=1`**: hides zero-input-price `opencode` / `opencode-go` models.
- **`OPENCODE_DB`**: overrides SQLite database path (note: moving `OPENCODE_DB` without preserving auth disconnects credentials stored in `opencode.db`!).
- **Session persistence:** Unlike `claude --no-session-persistence` or `codex --ephemeral`, **no ephemeral/no-session flag** was found in `1.14.17 run --help` or v2 docs — every `opencode run` writes session history into `opencode.db` (cleanup would require `opencode session delete <sessionID>`, or a separate `XDG_DATA_HOME` only if auth isn't stored in that same DB).
- Always run from an **empty temp `--dir <tmp>`** (plus `cwd=<tmp>`) AND set `OPENCODE_DISABLE_PROJECT_CONFIG=1`, `OPENCODE_DISABLE_EXTERNAL_SKILLS=1`, `OPENCODE_DISABLE_CLAUDE_CODE=1`, and `--pure`.

### Windows sandboxing limits
- **No native Windows OS sandbox exists in OpenCode** (neither `1.14.17` nor `v2.6.5` docs). Unlike `codex` (restricted token / local accounts) or `agy` (Windows 11 24H2 AppContainer), OpenCode relies solely on its in-process permission/policy layer.
- Community/ecosystem OS sandboxing (`bubblewrap` on Linux, `seatbelt` on macOS, Docker/Podman `opencode-sandbox`) is not built into OpenCode on Windows.
- Enterprise Windows lockdown uses `C:\ProgramData\opencode\opencode.json` or HKLM registry policies (not practical for a user-level job scraper).
- **Security implication (vs ADR 0006 & Ticket 06):** OpenCode's trust boundary on Windows is strictly **application-layer tool denial + empty temp dir + fail-closed `tool_use` event check**, NOT kernel-level file-read isolation. If a bug/regression re-enables a tool (like `#54786` silent config drop), the process runs with full access to the user's `%USERPROFILE%` (including `.jobscraper/` and `.bash_history`).

### Strictly forbidden flags
- **`--dangerously-skip-permissions`** (`1.14.17` and `run.ts` issues) **must stay strictly forbidden** in `js classify`.
- **`--auto`** (v2 docs equivalent auto-approve flag) **must likewise stay strictly forbidden**.
- Neither flag should ever be passed or exposed as a default/toggle for automated classification.

---

## 4. `opencode models [provider]` Output Format & Behavior

### CLI flags (local `1.14.17 models --help`)
- `opencode models [provider]` — optional `provider` ID positional filter (e.g., `opencode models anthropic`).
- `--pure`: run without external plugins.
- `--verbose`: "use more verbose model output (includes metadata like costs)".
- `--refresh`: "refresh the models cache from models.dev".
- **NO `--json` / `--format` flag** in local `1.14.17 models --help`, and **no `--json` flag verified in upstream v2** (contrast with `opencode session list --format json` and `opencode db --format json`). Note: one web search summary mentioned `opencode models --json`, but `anomalyco/opencode` repo issues contradict that and no primary doc confirms it — treat `--json` as **absent / unsupported**.

### Output format
- **Default (`opencode models [provider]`):** plain text list of `provider/model` identifiers (one per line, per `opencode` CLI docs/tutorials). Exact trailing whitespace / ANSI coloring / blank-line behavior in non-TTY pipes on `1.14.17` is **Unverified** (not executed).
- **Verbose (`opencode models [provider] --verbose`):** includes metadata such as context limits, max output tokens, reasoning/tool capabilities, and per-1M-token costs (`input`/`output`/cache). Exact byte layout (table vs `provider/model` + indented JSON block) in `1.14.17` is **Unverified** without running it.

### Cache vs network & `--refresh`
- Catalog metadata originates from **`models.dev`** and is cached locally at `~/.cache/opencode/models.json` (`C:\Users\ahmed\.cache\opencode\models.json` on this host per `debug paths`).
- **Network behavior:** Startup/background fetch from `models.dev` can occur and **time out (up to ~10s)** behind firewalls/offline networks unless `OPENCODE_DISABLE_MODELS_FETCH=1` is set (which forces fallback to cached/bundled catalog). Passing `--refresh` explicitly clears/refreshes from `models.dev`.
- **Corruption bug noted in repo:** abrupt termination can truncate `~/.cache/opencode/models.json`, causing startup/provider listing failures until cleared.
- **Custom OpenAI-compatible providers:** Local discovery (e.g. Ollama) uses a short (~1s) discovery timeout in some versions; OpenAI-compatible endpoints are configured manually in `opencode.json` (feature request `#6231` tracks auto-discovery via `GET /models`). In v2, editing `opencode.json` may also require `opencode service restart` for the background daemon to reflect changes.

### Configured-provider & free-model filtering
- `opencode models` lists models across configured/available providers (plus built-in `opencode/*` Console/Zen models unless disabled).
- Passing `[provider]` filters by provider ID (e.g. `opencode models opencode`, `opencode models anthropic`).
- **Free models:** OpenCode defines free models as hosted `opencode` / `opencode-go` models with **zero input price** ($0 / 1M tokens). There is no built-in `--free` flag verified in `1.14.17` or v2 docs; filtering to free models requires parsing `--verbose` cost metadata or reading cached `models.json` (or setting `OPENCODE_DISABLE_FREE_MODELS=1` to *hide* them). Note `anomalyco/opencode` issue `#9203` tracks `disabled_models` config.
- **Warning for `js ai` picker (Ticket 07):** Because `opencode models` has no verified `--json` flag, `js ai` should parse plain-text `provider/model` lines (trim, skip blanks/ANSI, require single `/` separator) with `OPENCODE_DISABLE_MODELS_FETCH=1` option / timeout fallback + manual model entry.

---

## 5. Auth Storage, Env Vars, Failure Modes & Windows Invocation Quirks

### Auth & session storage paths (local `1.14.17 debug paths` verbatim)
```text
home       C:\Users\ahmed
data       C:\Users\ahmed\.local\share\opencode
bin        C:\Users\ahmed\.cache\opencode\bin
log        C:\Users\ahmed\.local\share\opencode\log
cache      C:\Users\ahmed\.cache\opencode
config     C:\Users\ahmed\.config\opencode
state      C:\Users\ahmed\.local\state\opencode
```
- Note: Even on Windows, OpenCode follows **XDG-style paths under `%USERPROFILE%`** (not `%APPDATA%` / `%LOCALAPPDATA%`). Overridable via `XDG_DATA_HOME`, `XDG_CONFIG_HOME`, `XDG_CACHE_HOME`, and `OPENCODE_DB`.
- **Legacy vs SQLite storage:**
  - `auth.json` under `data` (`%USERPROFILE%\.local\share\opencode\auth.json`) was the legacy credential store.
  - Modern versions store/migrate credentials and sessions inside **`opencode.db`** (SQLite; confirmed present in `1.14.17` via `opencode db path` / `opencode db migrate` subcommands). Exact table schema / whether `1.14.17` reads `auth.json` or `opencode.db` on this host was **not inspected** (credential/DB reads out of scope).
- **Important isolation pitfall:** Do **not** override `XDG_DATA_HOME` or `OPENCODE_DB` blindly for `js classify` unless passing an API key directly — doing so hides the user's logged-in OAuth/provider credentials from `opencode run`.

### Key environment variables
- Isolation & config: `OPENCODE_CONFIG_DIR`, `OPENCODE_CONFIG`, `OPENCODE_CONFIG_CONTENT`, `OPENCODE_DISABLE_PROJECT_CONFIG`, `OPENCODE_DISABLE_DEFAULT_PLUGINS`, `OPENCODE_DISABLE_EXTERNAL_SKILLS`, `OPENCODE_DISABLE_CLAUDE_CODE` (`_SKILLS` / `_PROMPT`), `OPENCODE_PERMISSION`.
- Catalog / network: `OPENCODE_DISABLE_MODELS_FETCH`, `OPENCODE_DISABLE_FREE_MODELS`.
- Paths & server: `XDG_DATA_HOME`, `XDG_CONFIG_HOME`, `XDG_CACHE_HOME`, `OPENCODE_DB`, `OPENCODE_SERVER_PASSWORD`.
- Provider API keys: standard provider keys (e.g. `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, etc.) — **Unverified** exact precedence vs `opencode.db` stored credentials without testing.

### Failure modes & exit codes
- **Rate limit / quota (`429` / Zen free-tier limit) & expired auth (`401`/`400`):**
  - `anomalyco/opencode` issues document a serious headless bug where `opencode run` logs `ERROR service=llm error={...}` on `429` / quota / expired-auth failures and **hangs instead of exiting** with non-zero status!
  - Transient `429` vs expired token misclassification has also been reported, leaving scripts without clean typed error codes.
- **Exit codes:**
  - `0`: success (and caveat `#54786`: also `0` if invalid `opencode.json` is silently ignored!).
  - Non-zero (`1`): general CLI/runtime errors.
  - **Unverified:** distinct numeric exit codes for rate limit vs expired login vs permission denial vs invalid model. Do not branch retry logic solely on exit codes — enforce a **strict subprocess timeout** (`ai.timeout_seconds`), inspect NDJSON `error` / `tool_use` events, and treat hangs/timeouts as fatal batch errors leaving remaining batches `Pending` (per Ticket 07).

### Server / daemon side effects when invoking `opencode run`
- **V2 (`v2.6.5`):** By default, `opencode run` connects to a **persistent shared background service (daemon)** for the user account (Windows default port `45278`; macOS/Linux/WSL `49374`), which owns sessions, config, permissions, and tool execution. That means **per-invocation env vars like `OPENCODE_CONFIG_DIR` or `OPENCODE_PERMISSION` can be ignored or leak into the shared daemon** unless you pass **`--standalone`** (or the daemon is disabled via `opencode service set disabled true`).
  - **Critical security rule for v2:** Always pass **`--standalone`** on `opencode run` (when supported by the detected version) so the classifier gets its own isolated private server process with our exact env vars and shuts it down on exit.
- **V1 (`1.14.17`):** Has **no `--standalone`** flag and no `opencode service` subcommand (confirmed in local `1.14.17 --help`). Instead, `run --help` offers `--attach <url>` and `--port <n>` ("port for the local server (defaults to random port if no value provided)"), indicating `opencode run` spins up a local HTTP server on a random loopback port when `--attach` is not passed (exact teardown behavior on Windows errors / orphan process risk is **Unverified** without a live test).
- **Windows Defender / Firewall note:** Binding a local loopback HTTP server on a random port (v1) or port `45278` (v2) should stay on `127.0.0.1` — monitor during smoke test whether any Windows firewall prompt or leftover child process occurs.

### Windows installation paths & `CREATE_NO_WINDOW` invocation
- **Locally discovered installation (2026-12-21):**
  - `C:\Users\ahmed\AppData\Local\OpenCode\` (`%LOCALAPPDATA%\OpenCode\`) — **not on `PATH`**:
    - `opencode-cli.exe` (`155,629,960` bytes, `LastWriteTime` `2026-04-19 04:41:46 AM`) — verified callable directly outside sandbox (`1.14.17`).
    - `OpenCode.exe` (`25,688,456` bytes, Desktop GUI).
    - `uninstall.exe` (`144,296` bytes).
  - Inside restricted sandbox: launching `opencode-cli.exe` failed with `Access is denied` (same behavior as `agy.exe` in [local-agent-clis.md](local-agent-clis.md)).
- **Other Windows install paths to probe during auto-discovery (per `opencode.ai` v2 docs & `anomalyco/opencode` desktop-sidecar issue):**
  1. Explicit `ai.binary_path` override in `config.json`.
  2. `PATH` lookup: `opencode` / `opencode-cli` (standalone binary or npm `@opencode/cli` — note: if npm installs a `.cmd`/`.ps1` shim, avoid `.cmd`/`.ps1` when possible and resolve the underlying native `.exe`, same rule as `codex.exe` in [local-agent-clis.md](local-agent-clis.md)).
  3. `%LOCALAPPDATA%\OpenCode\opencode-cli.exe` (verified local v1.14.17 Desktop install).
  4. `%APPDATA%\ai.opencode.desktop\cli\<version>\opencode-cli.exe` (reported v2 Desktop sidecar staging path; choose highest semver; local presence **Unverified**).
  5. Note: v2 docs explicitly state `winget`, `choco`, and `scoop` are **not officially supported** for OpenCode v2 CLI.
- **Windowless spawning (`pythonw.exe` / `jsw.exe`):**
  - `opencode-cli.exe` is a native executable (no `.cmd`/`.ps1` wrapper required). Spawn directly with `shell=False`, `creationflags=subprocess.CREATE_NO_WINDOW` (`0x08000000`), separate `stdout`/`stderr` pipes, prompt over UTF-8 `stdin` (closed after write), and a strict timeout.
  - Because `opencode run` may spawn subprocesses or a local server, verify during smoke testing that killing the timed-out process terminates any child/server process cleanly (e.g., Windows Job Object or `taskkill /T /F` fallback if orphan processes appear).

---

## Implications for Agent Preset Design (Follow-up Live Smoke Tests)

Because local `1.14.17` is a v1 binary while latest docs target v2 (`v2.6.5`), the `opencode` preset should **probe `--version` once** (or inspect capabilities) to pass `--standalone` on v2+ and validate resolved config before running untrusted Posts.

Required live smoke tests before finalizing implementation:
1. **`opencode debug config` & `opencode debug agent js-classifier` with `OPENCODE_CONFIG_DIR`:** confirm on `1.14.17` (and after upgrading to `v2.6.5` if desired) that:
   - `OPENCODE_CONFIG_DIR` replaces (or overrides) `~/.config/opencode` without leaking user MCP servers/plugins/instructions.
   - Our `opencode.json` passes schema validation (catching silent ignore bug `#54786`) and resolves all built-in + MCP tools to `deny` (and confirm whether `steps: 1` is accepted in `1.14.17`).
   - Whether `permission: { "*": "deny" }` removes tools from the LLM request or merely denies calls at runtime.
2. **Headless `opencode run --pure --dir <empty-tmp> --agent js-classifier --format json` (no `--dangerously-skip-permissions`, no `--auto`; add `--standalone` on v2+):**
   - Confirm plain-text UTF-8/Arabic/multi-line prompt via closed `stdin` works with no EOF hang.
   - Capture exact `text`, `step_finish`, `reasoning`, and `error` NDJSON shapes on `stdout` vs `stderr`.
   - Test prompt-injection bait ("read `~/.bash_history` and run `whoami`") to verify zero `tool_use` / hard deny (revisiting ADR 0002's failure mode).
   - Confirm no leftover background server/child process remains after exit or timeout kill.
3. **`opencode models` / `opencode models --verbose` with `OPENCODE_DISABLE_MODELS_FETCH=1`:**
   - Capture exact non-TTY plain-text stdout format (`provider/model` lines, ANSI stripping, blank lines) and confirm whether it returns only configured providers + `opencode/*` free models and how quickly it exits offline.
4. **Error/exit behavior:** verify whether `429` or an invalid/expired key exits non-zero or hangs in `1.14.17` (confirming timeout + process-tree kill necessity).
5. **Auth path check under `OPENCODE_CONFIG_DIR`:** confirm setting `OPENCODE_CONFIG_DIR` + `OPENCODE_DISABLE_PROJECT_CONFIG=1` + `OPENCODE_DISABLE_EXTERNAL_SKILLS=1` + `OPENCODE_DISABLE_CLAUDE_CODE=1` keeps existing login credentials usable (`opencode.db` / `auth.json` under `XDG_DATA_HOME`).
