# 02: Config-level Wuzzuf pre-filters and GUI-ready filter options

**What to build:** Let users configure optional deterministic pre-filters under `sources.wuzzuf` in `config.json` so non-matching Wuzzuf jobs (such as non-Egypt Gulf/US roles or irrelevant categories/levels) are dropped before company lookups, database insertion, and AI Classification — saving quota and keeping `posts` clean. Define the filter dimensions and their allowed/known values as structured option metadata so a future GUI can render dropdowns and multi-select controls directly instead of hardcoding free-text strings.

**Blocked by:** 01 (End-to-end Wuzzuf fetch tracer bullet)

**Status:** ready-for-agent

## Acceptance criteria

- [ ] `sources.wuzzuf` supports optional pre-filter keys: `countries` (ISO codes, e.g. `["EG"]`), `cities` (case-insensitive city names), `work_modes` (`on_site`, `hybrid`, `remote`), `career_levels`, `work_types` (`full_time`, `part_time`, `internship`, `freelance`, etc.), `work_roles` (Wuzzuf fixed `workRoles[].name` categories), and `max_experience_years` (non-negative integer compared against `workExperienceYears.min`).
- [ ] Every pre-filter defaults to empty / `null` (allow all) so the adapter remains domain-agnostic and backwards compatible with existing configs.
- [ ] Pre-filter schema validation rejects invalid types (non-list filter values, negative or non-integer `max_experience_years`, non-string list entries) cleanly without overwriting the last valid `config.json`.
- [ ] Structured option metadata exposes the filter dimensions and known/canonical values for `work_modes`, `work_types`, `career_levels`, and common `countries`, plus supports surfacing distinct observed values (such as `work_roles` and `cities`) from collected data so a future GUI can populate controls dynamically without guessing spelling.
- [ ] Pre-filters evaluate on unseen active listings **before** calling `GET /api/company/{id}`, **before** inserting into `posts`, and **before** Classification — dropped jobs consume zero company API calls, zero DB `posts` rows, and zero AI tokens.
- [ ] On a completed sweep, `sources.cursor` advances past the newest fetched `postedAt` so pre-filtered jobs are not re-evaluated every hour; on an errored or `max_new_per_run`/`MAX_PAGES`-truncated sweep, `sources.cursor` does **not** advance past unprocessed items.
- [ ] Changing pre-filters applies to newly published jobs going forward; documentation notes how to clear the Wuzzuf cursor if a user intentionally wants to re-scan recent listings.
- [ ] Fixture-based unit tests cover every pre-filter field, empty allow-all defaults, case-insensitive city matching, `max_experience_years` boundary handling, zero company lookups for filtered-out jobs, and cursor-advancement safety.
