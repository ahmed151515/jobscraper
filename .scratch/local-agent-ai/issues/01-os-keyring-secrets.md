# 01: OS keyring secret storage and legacy `secrets.json` migration

**What to build:** Replace plain-text `secrets.json` API key storage with the OS credential store (`keyring`) scoped per resolved project data directory, keeping `JOBSCRAPER_AI_API_KEY` as the highest-precedence environment override and warning users who still have a legacy plain-text `secrets.json`.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] `keyring` is declared as a runtime dependency and stores/reads/deletes `ai_api_key` under a service name plus a deterministic hash of the resolved data-directory path, so separate project folders do not overwrite each other.
- [ ] `JOBSCRAPER_AI_API_KEY` overrides the OS keyring value when set.
- [ ] If the OS keyring backend is unavailable or fails on read/write, the command fails closed with a clear error directing the user to set `JOBSCRAPER_AI_API_KEY`; it never silently writes plain-text `secrets.json`.
- [ ] `js config set ai.api_key -` saves to the OS keyring without echoing the key, and `js config help` / `js config show` / `js status` never display secret values (only whether a key is set via environment or keyring).
- [ ] When an existing plain-text `secrets.json` contains `ai_api_key`, `js` emits a migration warning telling the user to move it with `js config set ai.api_key -` and delete the legacy file, without silently deleting or rewriting it.
- [ ] Tests exercise keyring read/write/delete scoping, env precedence, unavailable-keyring fail-closed behavior, and legacy `secrets.json` warning through an injectable keyring backend.
