# Use an OpenAI-compatible HTTP classifier

**Status:** Partially superseded by [ADR 0009](0009-hybrid-cli-agent-and-mcp-classification.md) (2026-12-21; HTTP remains the zero-tool baseline, while local CLI agent presets and narrow `js mcp` are now permitted under the single-writer boundary). Previously: Accepted (updated 2026-11-01).

Keyword mode is built into the application. AI mode uses one OpenAI-compatible HTTP endpoint (`POST {base_url}/chat/completions`). It does not use `opencode`, a shell agent, or any tool-using agent. Classification runs in `js classify`, or automatically after `js fetch` when `classify.when = on_fetch`.

## Context

Channel Posts are untrusted text. The earlier design ran a tool-denied `opencode` agent, but that added a large dependency, an agent definition, and a sandbox. The same OpenAI-compatible protocol covers hosted providers and Ollama, so one client is enough.

## Decision

- Keyword mode and AI mode are exclusive. AI mode uses a separate `filter.ai_prompt`; keywords are retained but ignored.
- AI mode sends batches of up to 10 Posts, truncated to 1,500 characters each, at temperature 0.
- The response must be strict JSON with one result per Post: `{ "results": [{"index": 1, "match": true, "reason": "..."}] }`.
- A malformed response, HTTP error, timeout, or authentication error marks the whole batch Failed and retries it on the next classification run.
- The API key comes from `JOBSCRAPER_AI_API_KEY` or an optional `secrets.json` with mode 600. It is never logged.
- Model output is data only. No tools are exposed, so a Post cannot cause file access or command execution.
- `js filter mode ai` warns when `classify.when = on_fetch`, so a local model or paid API is not called on every fetch without the user's knowledge.
- The UI never invokes classification.

## Consequences

- An AI failure is visible as Failed and is retried automatically; it is never silently treated as Rejected.
- Old Matched and Rejected Posts are not reclassified when the Filter changes.
- Users pay the provider directly and are responsible for the data they send to it.
- Keyword false positives and AI false classifications remain possible; the review UI is the final check.
- A provider that does not support `response_format` still works because the prompt requests JSON and the parser validates it.
- `classify.when = manual` lets the user fetch cheaply and run a local model only when desired.
