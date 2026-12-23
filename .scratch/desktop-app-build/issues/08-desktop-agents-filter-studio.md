# 08: Desktop Agents & Filter Studio

**What to build:** Build the **Agents & Filter Studio** screen supporting mutually exclusive `AI mode` and `Keyword mode` (include-only; no exclude keywords or hybrid pre-filter), global `batch_size` / `timeout_seconds` / `classify.when`, clickable backend cards with honest isolation badges, off-thread `Model` discovery, custom `binary_path` browsing, zero-quota `Test Connection`, OS keyring `Set / Clear Key` dialog, full untruncated prompt editor, and automatic `Filter version` bumps.

**Blocked by:** 01, 04

**Status:** ready-for-agent

- [ ] Mode selector switches dynamically between `AI mode` and `Keyword mode` (include-only list), hiding the inactive mode's editor while preserving its stored value in `config.json`.
- [ ] Exposes global `ai.batch_size` (`1..50`), global `ai.timeout_seconds` (`5..600`), and `classify.when` (`manual` / `on_fetch`). Explicitly selecting a CLI backend while `classify.when` is `on_fetch` applies the existing quota-burn protection (`manual` + clear warning).
- [ ] All five backend cards (`api`, `claude`, `codex`, `opencode`, `agy`) are clickable with a clear active highlight border, discovered availability (`Configured` / `CLI Ready` / `Not Found`), and color-coded honest isolation badges (`zero-tool`, `best-effort`, `best-effort · no Windows OS sandbox`).
- [ ] `Model` dropdown populates asynchronously via existing `ai_picker` discovery helpers with `(default)` and manual entry fallback; `Custom binary_path` includes a `Browse…` file dialog.
- [ ] **Test Connection** verifies `GET {base_url}/models` for `api` or binary discovery/version check for CLI backends on a worker thread with zero quota burn.
- [ ] **Set / Clear Key** dialog writes/deletes the API key in the `instance_id`-scoped OS keyring without echoing the secret; displays whether the key comes from `environment` (`JOBSCRAPER_AI_API_KEY`), `keyring`, or `none`, plus a warning banner if legacy plain-text `secrets.json` is detected.
- [ ] Prompt editor clearly states full Post and full prompt text are sent with zero truncation; saving bumps `Filter version` automatically via `Filter fingerprint` only when effective Filter values changed.
- [ ] Offscreen Qt tests verify mode exclusivity, quota-protection switch warning, active backend switching, async model picker fallback, keyring dialog state (injectable fake keyring), legacy `secrets.json` warning, and automatic `Filter version` bump behavior.
