# Use an OpenAI-compatible HTTP classifier

**Status:** Partially superseded by [ADR 0009](0009-hybrid-cli-agent-and-mcp-classification.md) (2026-12-21; HTTP remains the zero-tool baseline, while local CLI agent presets and narrow `js mcp` are now permitted under the single-writer boundary) and amended 2026-12-23 (no Post or prompt truncation in AI classification; per-source deduplication with a unified classification pipeline; Desktop app may invoke classification under shared locks per [ADR 0010](0010-desktop-pyside6-architecture.md)). Previously: Accepted (updated 2026-11-01).

Keyword mode is built into the application. AI mode uses one OpenAI-compatible HTTP endpoint (`POST {base_url}/chat/completions`). It does not use `opencode`, a shell agent, or any tool-using agent. Classification runs in `js classify`, or automatically after `js fetch` when `classify.when = on_fetch`.

## Context

Channel Posts are untrusted text. The earlier design ran a tool-denied `opencode` agent, but that added a large dependency, an agent definition, and a sandbox. The same OpenAI-compatible protocol covers hosted providers and Ollama, so one client is enough.

## Decision

- Keyword mode and AI mode are exclusive. AI mode uses a separate `filter.ai_prompt`; keywords are retained but ignored.
- AI mode sends batches of up to `ai.batch_size` Posts (default 10) at temperature 0, transmitting the **full untruncated Post text** (`content`) and the **full untruncated `criteria` prompt** (amended 2026-12-23: removed the 1,500-character truncation so critical sections like Wuzzuf `Requirements:` and full CV criteria are never clipped).
- Classification uses one unified pipeline across all enabled Sources, while deduplication remains scoped per Source (WhatsApp deduplicates across Channels; Wuzzuf deduplicates within Wuzzuf; cross-source overlap is accepted).
- The response must be strict JSON with one result per Post: `{ "results": [{"index": 1, "match": true, "reason": "..."}] }`.
- A malformed response, HTTP error, timeout, or authentication error marks the whole batch Failed and retries it on the next classification run.
- The API key comes from `JOBSCRAPER_AI_API_KEY` or an optional `secrets.json` with mode 600. It is never logged.
- Model output is data only. No tools are exposed, so a Post cannot cause file access or command execution.
- `js filter mode ai` warns when `classify.when = on_fetch`, so a local model or paid API is not called on every fetch without the user's knowledge.
- The browser UI (`js ui`) never invokes classification. *(Amended 2026-12-23: the optional Desktop app in [ADR 0010](0010-desktop-pyside6-architecture.md) may trigger `run_classify()` over the shared `classify.lock`.)*

## Consequences

- An AI failure is visible as Failed and is retried automatically; it is never silently treated as Rejected.
- Old Matched and Rejected Posts are not reclassified when the Filter changes.
- Users pay the provider directly and are responsible for the data they send to it.
- Keyword false positives and AI false classifications remain possible; the review UI is the final check.
- A provider that does not support `response_format` still works because the prompt requests JSON and the parser validates it.
- `classify.when = manual` lets the user fetch cheaply and run a local model only when desired.
