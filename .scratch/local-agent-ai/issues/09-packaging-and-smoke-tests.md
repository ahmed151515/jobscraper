# 09: Packaging update (`keyring` + `SKILL.md`) and live smoke-test verification

**What to build:** Ensure the Windows PyInstaller bundle (`js.exe` and `jsw.exe`) ships `keyring` backends and the bundled `SKILL.md` cleanly, verify the full automated test suite passes, and execute/record the manual live smoke-test checklist for locally installed agent CLIs (`codex`, `agy`, and `opencode` `1.14.17` / `v2.6.x` if available).

**Blocked by:** 01 (OS keyring secret storage and legacy `secrets.json` migration), 04 (`claude` and `codex` CLI presets with native binary discovery), 05 (`agy` CLI preset with binary discovery and envelope parsing), 06 (`opencode` v1+v2 CLI preset with isolated config and fail-closed checks), 07 (Interactive `js ai` picker and live model discovery), 08 (Narrow `js mcp` server, thin CLI wrappers, and bundled `SKILL.md`)

**Status:** ready-for-human

- [x] Package metadata and PyInstaller spec include `keyring` hidden imports/backends and bundled `SKILL.md` data files without breaking existing `neonize`, `questionary`, or `jsw.exe` windowless behavior.
- [x] Rebuilt Windows bundle (`js.exe` / `jsw.exe`) imports and exercises `keyring` cleanly and prints `js ai --help` / `js mcp --help` / `js posts --help` without missing-module errors.
- [x] Full `pytest` suite passes across the integration branch.
- [ ] Live smoke-test checklist from `research/local-agent-clis.md` (`codex`, `agy`) and `research/opencode-cli.md` (OpenCode `1.14.17` and `v2.6.x` if present) is executed where auth/quota permits and results (verified vs remaining manual items, including zero `tool_use` on prompt-injection bait and clean process teardown) are recorded in the ticket notes.

## Comments

### Automated & zero-quota smoke-test results (2026-12-21)

- **Test suite:** `307 passed, 0 failed` (`304` sandboxed unit tests + `3` loopback HTTP tests outside sandbox: `test_ai_http.py`, `test_web.py`, `test_web_pending.py`).
- **Windows bundle (`packaging/jobscraper.spec`):** built cleanly via PyInstaller `6.22.3` with `collect_all("keyring")` (`keyring.backends.Windows`, `win32ctypes`) and `skills/*.md`. Verified `dist/JobScraper/js.exe` (`ai --help`, `mcp --help`, `posts --help`, `init`, `config show`), `dist/JobScraper/jsw.exe`, and `dist/JobScraper/_internal/jobscraper/skills/SKILL.md`.
- **Binary auto-discovery on host:**
  - `claude`: not installed (`None`)
  - `codex`: `C:\Users\ahmed\AppData\Roaming\npm\node_modules\@openai\codex\node_modules\@openai\codex-win32-x64\vendor\x86_64-pc-windows-msvc\codex\codex.exe`
  - `opencode`: `C:\Users\ahmed\AppData\Local\OpenCode\opencode-cli.exe` (`1.14.17`, major `1`)
  - `agy`: `C:\Users\ahmed\AppData\Local\agy\bin\agy.exe`
- **Zero-quota OpenCode `1.14.17` finding (IMPORTANT):**
  - `--version` (0.89s), `debug paths` (0.93s), `models --pure` (6.45s, plain `provider/model` lines), and `debug config` without `OPENCODE_CONFIG_DIR` (1.39s–4.2s) all succeed.
  - Setting **`OPENCODE_CONFIG_DIR`** hangs `opencode-cli.exe 1.14.17` indefinitely (even with an empty `package.json`), whereas `OPENCODE_CONFIG=<file>` (2.54s) and `OPENCODE_CONFIG_CONTENT=<json>` (2.16s) complete quickly.
  - In `1.14.17`, `debug agent js-classifier` accepts `steps: 1` and returns a **last-match-wins** `permission` list containing default base rules (`{"permission": "*", "action": "allow", "pattern": "*"}`), our wildcard deny (`{"permission": "*", "action": "deny", "pattern": "*"}`), and one trailing built-in `external_directory` allow for `...\opencode\tool-output\*`. The current strict `_has_v1_deny_permission()` rejects any non-`deny` rule in the list (fail-closed).
  - **Decision needed before using OpenCode v1 (`1.14.17`) live:** switch v1 from `OPENCODE_CONFIG_DIR` to `OPENCODE_CONFIG` (or upgrade OpenCode to `v2.6.x+`) and relax `_has_v1_deny_permission()` for the last-match-wins base rules after verifying zero `tool_use` on prompt-injection bait.
- **OpenCode v2 upgrade live verification (2026-12-21, after user upgraded from `1.14.17`):**
  - Updated `src/jobscraper/presets/opencode.py` after real `v2.6.6` / `2.2.0-x64` probes revealed:
    1. npm native binary lives at `%APPDATA%\npm\node_modules\@opencode\cli\bin\opencode.exe` (`opencode v2.6.6`).
    2. Desktop sidecar dir uses an arch suffix: `%APPDATA%\ai.opencode.desktop\cli\2.2.0-x64\opencode-cli.exe` (`opencode v2.2.0`).
    3. `v2.6.6` `debug config` returns a JSON array of `{type, path, info}` documents, and `debug agents` (plural) replaces `debug agent <name>`; both **must** receive `--standalone` so the shared background daemon cannot bypass `OPENCODE_CONFIG_DIR`.
    4. `v2.6.6` `run` has `--standalone` and `--archived` and rejects `--pure` / `--dir` (working dir is set via `cwd`).
    5. `v2.6.6` resolved `js-classifier.permissions` is last-match-wins with wildcard deny followed by explicit `deny` rules (`browser`, `skill`).
  - Verified live on `opencode v2.6.6`:
    - `resolve_opencode_binary()` -> `...\@opencode\cli\bin\opencode.exe` (skipped `.CMD`).
    - `detect_opencode_major_version()` -> `2`.
    - `verify_opencode_isolation()` -> **passed** (loaded ONLY temp `opencode.json`, zero global `~/.config/opencode/` leakage).
    - `list_opencode_models()` -> **67 models** (note: `parse_opencode_models_output` intentionally keeps single-`/` filter per spec, so nested `cloudflare-ai-gateway/alibaba/...` IDs are skipped).
    - Live `OpenCodeCLIClient.classify_batch()` with `opencode/deepseek-v4.1-flash-free` -> returned NDJSON error `"Free usage limit reached..."`, cleanly classified as `AIFatalError` (leaving batches `Pending`).
- **Full isolated E2E live verification (2026-12-21, temp `--data-dir`):**
  - **`agy 1.6.1` (`gemini-helium-low`)**: uncovered and fixed 3 real bugs in `src/jobscraper/presets/agy.py`:
    1. `-p` before `--output-format` consumed `--output-format` as prompt (`exit 2`), and text-mode `-p` ignores piped `stdin`.
    2. Switched to `--input-format stream-json --output-format stream-json --no-server --settings <deny-rules>` with `{"event":"user","message":{"role":"user","content":[{"type":"text","text":"..."}]}}` on closed UTF-8 `stdin`, plus fail-closed check on disallowed `step_update.step_type` / `tool_use` and `exit 2` -> `AIFatalError`.
    3. Verified live `js classify` on 5 edge-case posts (`8.03s`, `rc=0`, **0 tool calls**): English Python matched, Arabic Python/Django matched, sales rejected, prompt-injection bait (`whoami`/`config.json`/`.bash_history`) rejected, >2,000-char marketing post rejected, `reviewed_at` untouched (`None`), `data.pre-classify.db` written (`81920` bytes) and unchanged on second 0-pending run.
  - **`js mcp` stdio server**: verified live subprocess (`initialize` -> `tools/list` -> `get_pending_posts` -> stale `filter_version` rejected with `isError: true` -> `apply_classifications` applied `1`, `exit=0`, `stderr_len=0`).
  - **`opencode v2.6.6` (`opencode/big-pickle` + 5 free models)**: all 5 free models returned `"Free usage limit reached"`. Verified live `js classify` fatal-abort: `rc=1`, `backup_created=False`, all posts stayed `pending` with `attempts=0`, `classify_runs.status='error'`.
- **Remaining manual smoke tests (require active auth/quota):**
  - `opencode v2.6.6`: re-run prompt-injection bait with a non-limited provider/model to confirm `tool_use` = 0 and valid JSON output.
  - `codex`: run `codex -a never exec ... -c features.shell_tool=false` once to confirm flag acceptance and JSONL envelope.
