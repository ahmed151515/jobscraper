# 05: `agy` CLI preset with binary discovery and envelope parsing

**What to build:** Deliver the working `agy` (Antigravity CLI) AI backend end-to-end across binary discovery, `js filter mode ai`, `js status`, and `js classify`, enforcing headless sandbox/slash-command controls and clearly surfacing its AppContainer fail-open caveat on Windows.

**Blocked by:** 03 (Shared CLI runner, fatal-error abort, and pre-run rolling backup)

**Status:** ready-for-agent

- [ ] Binary discovery checks `ai.binary_path` -> `PATH` -> `%LOCALAPPDATA%\agy\bin\agy.exe`.
- [ ] `agy` preset runs `agy.exe -p --output-format json --json-schema <schema> --disable-slash-commands --sandbox --print-timeout <Ns>` (matching `ai.timeout_seconds`, optional `--model <id>`), passes the prompt on closed UTF-8 `stdin`, and never passes `--dangerously-skip-permissions`.
- [ ] Envelope parser accepts either `conversation_id` or `session_id`, checks `status` and `error`, and validates `structured_output` (falling back to validated `response` text).
- [ ] Fatal auth errors, `429` / `RESOURCE_EXHAUSTED` quota errors, missing binary, and sandbox/interrupted errors map cleanly to the fatal abort error type so remaining batches stay `Pending`.
- [ ] Isolation tag and warning state `best-effort` honestly, noting that Windows `--sandbox` uses AppContainer (Win 11 24H2+) and can fail open on unsupported builds, and that tool denial depends on persistent `settings.json` deny rules.
- [ ] `js filter mode ai` checks local binary presence without quota calls; `js status` displays `found`/`missing` and isolation tag.
- [ ] Tests cover discovery, exact argv (including `--print-timeout`), both `conversation_id`/`session_id` envelopes, `structured_output` and `response` fallback, fatal auth/quota mapping, and `js filter mode ai` / `js status`.
