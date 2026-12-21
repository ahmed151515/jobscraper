# 09: Packaging update (`keyring` + `SKILL.md`) and live smoke-test verification

**What to build:** Ensure the Windows PyInstaller bundle (`js.exe` and `jsw.exe`) ships `keyring` backends and the bundled `SKILL.md` cleanly, verify the full automated test suite passes, and execute/record the manual live smoke-test checklist for locally installed agent CLIs (`codex`, `agy`, and `opencode` `1.14.17` / `v2.6.x` if available).

**Blocked by:** 01 (OS keyring secret storage and legacy `secrets.json` migration), 04 (`claude` and `codex` CLI presets with native binary discovery), 05 (`agy` CLI preset with binary discovery and envelope parsing), 06 (`opencode` v1+v2 CLI preset with isolated config and fail-closed checks), 07 (Interactive `js ai` picker and live model discovery), 08 (Narrow `js mcp` server, thin CLI wrappers, and bundled `SKILL.md`)

**Status:** ready-for-agent

- [ ] Package metadata and PyInstaller spec include `keyring` hidden imports/backends and bundled `SKILL.md` data files without breaking existing `neonize`, `questionary`, or `jsw.exe` windowless behavior.
- [ ] Rebuilt Windows bundle (`js.exe` / `jsw.exe`) imports and exercises `keyring` cleanly and prints `js ai --help` / `js mcp --help` / `js posts --help` without missing-module errors.
- [ ] Full `pytest` suite passes across the integration branch.
- [ ] Live smoke-test checklist from `research/local-agent-clis.md` (`codex`, `agy`) and `research/opencode-cli.md` (OpenCode `1.14.17` and `v2.6.x` if present) is executed where auth/quota permits and results (verified vs remaining manual items, including zero `tool_use` on prompt-injection bait and clean process teardown) are recorded in the ticket notes.
