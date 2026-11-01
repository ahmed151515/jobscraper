# Pin Baileys to the stable 6.7.24 release

**Status:** Superseded by ADR 0005 (2026-10-28). The Node/Baileys sidecar was removed from v1.

The npm `latest` tag points at the `7.0.0-rc14` prerelease, but the project uses the stable `6.7.24` release. If Phase 0 fails specifically because 6.x lacks a required newsletter feature, stop and revisit the library choice rather than silently adopting the RC.

**Consequences:** the plan may need to be revised before Phase 1 if the stable release cannot see or receive channel Posts; upgrades require re-running the Phase 0 channel checks.
