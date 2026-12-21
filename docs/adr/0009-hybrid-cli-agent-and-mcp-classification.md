# Allow local CLI agent presets and narrow `js mcp` under a single-writer boundary

**Status:** Accepted (2026-12-21). Partially supersedes [ADR 0006](0006-openai-compatible-classifier.md) (keeps the OpenAI-compatible HTTP client as the zero-tool baseline and reopens local CLI agents under stricter boundaries).

Many users do not have a paid API key, but already have an installed, authenticated coding agent (`claude`, `codex`, `opencode`, `agy`, etc. — note `gemini` was dropped from v1 in Ticket 07 after Google sunset individual tiers on 2026-06-18, and the OpenAI-compatible backend was named `api`) with subscription or free-model quota. Rather than forcing every user onto an HTTP API key — or granting agents raw SQL access to `data.db` — **`js` remains the sole writer to `data.db`** across two paths:

1. **Automated `js classify` (CLI presets):** spawns the headless agent CLI from an empty temporary directory with the prompt and Posts passed as JSON on `stdin`, applies the strongest per-CLI tool-denial/sandbox flags (failing closed if a sandbox/policy cannot be enforced), validates strict JSON on `stdout`, and writes `data.db` under `classify.lock`. No MCP or shell write tools are attached.
2. **Interactive agent sessions (`js mcp` + thin CLI wrappers + `SKILL.md`):** exposes only two typed, domain-scoped operations (`get_pending_posts` and `apply_classifications`) over the same internal validation/write path. Direct SQL edits on `data.db` and generic SQLite MCP servers are rejected.

## Considered Options

- **Option A (App orchestrates only, no interactive bridge):** safest headless path, but leaves users who want fast classification in their already-open interactive agent chat with no supported workflow (tempting them to hand raw `data.db` to chat).
- **Option C (Direct SQL edit on `data.db` or generic SQLite MCP):** rejected. Even in a separate staging folder or with prompt instructions, editing SQLite directly requires enabling shell/write tools (exposing `.jobscraper/secrets.json` and `whatsapp-session.db` on prompt injection, repeating [ADR 0002](0002-tool-denied-classifier-agent.md)), bypasses `classify.lock` / `classify_runs` / `filter_version`, and invites silent schema drift (such as marking non-matching Posts `failed` instead of `rejected`).
- **Mandatory Docker / second Windows OS user:** rejected for v1 as too heavy for desktop users without API keys; kept as a possible future hardening layer.

## Decision

- `js` is the **sole writer** to `data.db`. Neither automated nor interactive agents edit `data.db` directly or read `secrets.json` / `whatsapp-session.db` / `config.json`.
- **Automated `js classify`:** OpenAI-compatible HTTP remains the recommended zero-tool baseline. Local CLI agent presets run with best-effort per-CLI hardening, empty temp `cwd`, `stdin` prompts, closed unused `stdin`, separate `stdout`/`stderr`, strict client-side JSON validation, and fail-closed enforcement. Only `claude` documents single-flag full built-in tool removal (`--tools ""`); `codex`, `agy`, and `gemini` (which has no native Windows OS sandbox in `0.49.0`) must surface honest isolation-status warnings and pass live smoke tests before being treated as verified.
- **Interactive `js mcp` + CLI equivalents + `SKILL.md`:**
  - `get_pending_posts(limit=10, include_failed=false, exclude_hashes=[])` returns `filter_version`, `criteria` (`filter.ai_prompt` only), `remaining_pending`, `remaining_failed`, and the batch of Posts. Defaulting `include_failed=false` (plus `exclude_hashes`) prevents infinite retry loops on `Failed` Posts.
  - `apply_classifications(filter_version, model, results[])` accepts `match: bool` (`true` → `matched`, `false` → `rejected`; never accepts `failed` for non-matches) and `reason: str`, verifies `filter_version`, refuses to overwrite already `matched`/`rejected` Posts, never modifies `posts.reviewed_at`, acquires `classify.lock`, records `classify_runs`, and returns `{applied, skipped, remaining_pending, remaining_failed}`.
  - Thin `js` CLI wrappers (`pending --json` / `apply-classification --stdin`) and a concise `SKILL.md` call the same internal functions for agents without MCP.
- **Human Review vs AI Classification:** AI/agent filtering is strictly `Classification` (`classifications.status`); human acknowledgment of `Matched` Posts is strictly `Review` (`posts.reviewed_at`).
- **Rolling backup:** create one rolling SQLite backup in `.jobscraper/backups/` (via SQLite online `backup()`, safe with WAL) before the first write of each classify run, replacing the previous backup.
- **`classify.when` quota protection:** explicitly switching to a CLI agent preset automatically sets `classify.when = manual` and prints a clear quota-burn warning with the command to opt back into `on_fetch`.

## Consequences

- Users can classify with existing agent subscriptions/free models (both headlessly and interactively) without API keys, raw SQL, or corrupting `data.db`.
- Automated `js classify` avoids exposing write/shell tools unnecessarily and avoids MCP round-trip overhead.
- Residual read-exfiltration risk remains for CLI presets without OS-verified zero-tool isolation (and inside full-tool interactive sessions); the tool documents this explicitly rather than claiming parity with HTTP zero-tool isolation.
- A pre-run rolling backup lets users recover from unexpected application bugs without accumulating unbounded backup files.
- `ADR 0006`'s "no CLI agents" ban is lifted, while all of its other invariants (`filter.ai_prompt`, strict JSON validation, `Failed` vs `Rejected`, no UI-triggered classification, never logging secrets) remain in force.
