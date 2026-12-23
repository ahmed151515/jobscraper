# 01: Portable paths, `instance_id` keyring, and untruncated AI classification

**What to build:** Make frozen portable bundles store `.jobscraper/` beside the executable regardless of launch working directory, bind OS keyring `Secrets` to a non-secret `instance_id` so moving or copy-pasting the folder on the same PC preserves the saved API key, remove the 1,500-character Post truncation in AI classification, and normalize Wuzzuf observed `work_type` values.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Data directory resolution follows exact precedence: explicit `--data-dir` / `JOBSCRAPER_DATA_DIR` override → `<executable_dir>/.jobscraper` when running as a frozen bundle → `<cwd>/.jobscraper` when running from source.
- [ ] Launching a frozen binary from a different working directory (simulating a Desktop shortcut, Start Menu launch, or another terminal folder) still resolves `.jobscraper/` beside the executable.
- [ ] A helper reports cleanly whether a target data directory is writable (so Desktop can warn on read-only folders like `Program Files` or `/usr/bin`).
- [ ] Each initialized `.jobscraper/` stores a non-secret random `instance_id` UUID, and the OS keyring service name becomes `jobscraper:<instance_id>` instead of hashing the absolute folder path.
- [ ] Existing users with a legacy path-hashed keyring entry keep working via a one-time read fallback/migration to `jobscraper:<instance_id>`; `JOBSCRAPER_AI_API_KEY` remains the highest-precedence override, and unavailable keyring backends still fail closed with no plain-text fallback.
- [ ] AI prompt construction transmits the **full** Post text (`content`) exceeding 1,500 characters and the **full** `criteria` prompt without truncation; system prompt wording reads `"job posts"` instead of `"Channel posts"`.
- [ ] Observed Wuzzuf `work_type` values returned for GUI dropdown metadata are normalized tokens consistent with Wuzzuf pre-filter validation, and `max_experience_years = None` stays distinct from `0`.
- [ ] `ADR-0007` documents the `instance_id` keyring amendment, and automated tests cover frozen path precedence, read-only detection, `instance_id` move survival + legacy fallback, env override, fail-closed keyring, untruncated AI prompt, and normalized observed `work_type` values.
