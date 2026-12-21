# Wuzzuf Pre-Filters

Optional deterministic pre-filters live under `sources.wuzzuf` in `config.json`.
All pre-filters default to `[]` or `null` (allow all) and are evaluated on unseen
active listings **before** `GET /api/company/{id}`, database insertion, and
Classification.

| Key | Type | Matching |
| --- | --- | --- |
| `countries` | `string[]` | ISO country code, case-insensitive (e.g. `["EG"]`) |
| `cities` | `string[]` | City name, case-insensitive (e.g. `["Cairo", "Giza"]`) |
| `work_modes` | `string[]` | `on_site`, `hybrid`, or `remote` |
| `career_levels` | `string[]` | Wuzzuf career level name, case-insensitive |
| `work_types` | `string[]` | Normalized work type (e.g. `full_time`, `part_time`, `internship`, `freelance`) |
| `work_roles` | `string[]` | Wuzzuf fixed `workRoles[].name` category, case-insensitive |
| `max_experience_years` | `int \| null` | Non-negative integer; drops jobs where `workExperienceYears.min` exceeds this value |

Configured dimensions combine with AND; entries within a list combine with OR.

## Re-scanning recent listings after editing pre-filters

Editing pre-filters applies to newly published jobs going forward because a
completed sweep advances `sources.cursor` past the newest fetched `postedAt`
(including pre-filtered listings). To intentionally re-scan recent listings
within the fetch cap, clear the Wuzzuf cursor in `data.db`:

```sql
UPDATE sources SET cursor = NULL WHERE source_key = 'wuzzuf';
```

Then run `js fetch --source wuzzuf`. Already-stored listings are still skipped
by `(source_key, external_id)`.
