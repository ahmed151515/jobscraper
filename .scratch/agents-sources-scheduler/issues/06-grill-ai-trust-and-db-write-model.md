# Decide AI trust boundary and DB write model for CLI agents

Type: grilling
Status: resolved
Blocked by: 01

## Question

Who writes Classification results to `data.db` when using a local agent CLI preset, and what is the trust boundary around untrusted job Post text (revisiting `docs/adr/0002-tool-denied-classifier-agent.md` and `docs/adr/0006-openai-compatible-classifier.md`)?

Evaluate the three options using the real CLI sandbox/tool-denial capabilities surfaced by [Research local agent CLI presets (claude, codex, agy, gemini)](01-research-local-agent-clis.md):

- **Option A (App orchestrates only)**: `js classify` reads Pending/Failed Posts, invokes the headless agent CLI with tools disabled / empty sandbox, validates strict JSON stdout, and writes `data.db` itself.
- **Option B (Hybrid)**: Option A for automated `js classify` runs, plus safe `js` CLI commands (e.g., `js posts pending --json` and `js posts apply-classification --stdin`) and an optional prompt/skill so interactive agent sessions can classify without raw SQL or direct access to `.jobscraper/whatsapp-session.db` and `secrets.json`.
- **Option C (Direct DB edit)**: Grant the CLI shell/filesystem access to edit `data.db` directly via SQL.

Also decide `classify.when` defaults/warnings for CLI agent presets (e.g., avoiding silent quota burn during scheduled fetches) and whether the result amends or supersedes `ADR-0006`.

## Answer

Resolved with **Option B (Hybrid, `js` as sole DB writer)** — recorded in [ADR 0009](../../../docs/adr/0009-hybrid-cli-agent-and-mcp-classification.md) (partially superseding [ADR 0006](../../../docs/adr/0006-openai-compatible-classifier.md)):

1. **Automated `js classify` (CLI agent presets):** app-orchestrated only (no MCP, no shell write tools). Spawn the headless CLI from an empty temp directory with JSON prompt/Posts on `stdin`, apply the strongest per-CLI tool-denial/sandbox flags (fail-closed if sandbox/policy cannot be enforced), validate strict JSON on `stdout`, and write `data.db` under `classify.lock`. Direct SQL edits and generic SQLite MCP servers are rejected.
2. **Interactive agent sessions (`js mcp` + thin CLI wrappers + `SKILL.md`):**
   - `get_pending_posts(limit=10, include_failed=false, exclude_hashes=[])` returns `{filter_version, criteria, remaining_pending, remaining_failed, posts}` (only `filter.ai_prompt` and `filter.version` — never `config.json`, `secrets.json`, or `whatsapp-session.db`). Defaulting `include_failed=false` plus `exclude_hashes` prevents infinite loops on `Failed` Posts (unlike raw `db.pending_posts()`).
   - `apply_classifications(filter_version, model, results[])` takes `match: bool` (`true` -> `matched`, `false` -> `rejected`; never `failed` for non-matches) + `reason: str`, checks `filter_version`, refuses to overwrite already `matched`/`rejected` Posts, never touches `posts.reviewed_at`, acquires `classify.lock`, records `classify_runs`, and returns `{applied, skipped, remaining_pending, remaining_failed}`.
   - Thin `js` CLI wrappers (`pending --json`, `apply-classification --stdin`) and a concise `SKILL.md` reuse the same internal functions for agents without MCP.
   - *(Terminology lock)* AI screening is **`Classification`** (`classifications.status`); human acknowledgment of `Matched` Posts is **`Review`** (`posts.reviewed_at`). Non-matching Posts are always **`Rejected`**, never **`Failed`**.
3. **Residual Windows sandbox risk (no Docker/second OS user in v1):** accept best-effort per-CLI hardening with fail-closed enforcement, honest per-preset isolation warnings, and live smoke tests before marking a preset verified. HTTP remains the recommended zero-tool baseline. (See [local-agent-clis.md](../research/local-agent-clis.md): only `claude` documents `--tools ""`; `codex`, `agy`, and `gemini` lack verified single-flag tool removal, and `gemini 0.49.0` has no native Windows OS sandbox.)
4. **Pre-run rolling backup:** explicitly requested — write one rolling SQLite backup in `.jobscraper/backups/` (via SQLite online `backup()`, WAL-safe) before the first write of each classify run (replacing the previous backup so a multi-batch MCP run does not overwrite its own clean pre-run snapshot).
5. **`classify.when` quota protection:** explicitly switching to a CLI agent preset automatically changes `classify.when` to `manual` and prints a clear quota-burn warning with the command to opt back into `on_fetch`.
6. **ADR status:** wrote `docs/adr/0009-hybrid-cli-agent-and-mcp-classification.md` and marked `docs/adr/0006-openai-compatible-classifier.md` as partially superseded by ADR 0009 (preserving history). Updated `GLOSSARY.md` to clarify `Review` is human-only.
