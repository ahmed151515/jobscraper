# Job Scraper

A local-first tool that collects Posts from enabled Sources (such as WhatsApp Channels the user already follows and external job boards), classifies them against one Filter, and shows Matched Posts for human Review. Fetching and classification are separate commands.

## Language

**Channel**:
A WhatsApp newsletter that the account already follows and that the user has enabled for collection. The tool never adds or follows Channels.
_Avoid_: group, chat, feed

**Source**:
An enabled origin in which a Post was seen — either a WhatsApp Channel or an external job board (such as Wuzzuf). One Post can have several Sources.
_Avoid_: origin, provider, account

**Post**:
A text or caption collected from a Channel, or a job listing collected from an external Source; the unit that is stored, classified, and reviewed. Media without text or a caption is skipped.
_Avoid_: message, item, job

**First seen**:
The time the tool first fetched a Post. Always present, and used when a Source provides no reliable publication timestamp (such as WhatsApp).
_Avoid_: posted at, published at

**Published at**:
The optional original publication timestamp reported by an external Source. Absent for Sources that do not expose a reliable publication date.
_Avoid_: first seen, fetched at

**External ID**:
The stable identifier assigned to a Post by an external Source (for example, a job board's job ID). Combined with the Source identity, it prevents duplicate collection and re-classification on repeated fetches.
_Avoid_: post hash, row id

**Post hash**:
The SHA-256 of the Post's normalized text. It identifies identical Posts across WhatsApp Channels. The raw text is stored for display.
_Avoid_: ID, checksum

**Filter**:
The single configuration that defines which Posts count as Matched. It is either Keyword mode or AI mode, never both.
_Avoid_: query, criteria, rule, prompt

**Keyword mode**:
A Filter mode with one include list. A Post is Matched when any keyword appears as a whole word or phrase. An empty list means the Filter is not configured.
_Avoid_: include/exclude, all-match, regex

**AI backend**:
The configured engine AI mode uses: either the OpenAI-compatible API (`api`) or a built-in local agent CLI preset (`claude`, `codex`, `opencode`, `agy`).
_Avoid_: provider, runner

**AI mode**:
A Filter mode that uses a separate AI prompt and the configured AI backend. Keywords are retained but ignored while this mode is active.
_Avoid_: hybrid, keyword+AI

**Filter version**:
An integer that increases when the effective Filter changes. It records which Filter produced a Classification; it does not trigger reclassification.
_Avoid_: revision, generation

**Filter fingerprint**:
A SHA-256 hash of the canonical Filter settings. It detects manual edits to `config.json` and lets the tool increment the Filter version.
_Avoid_: checksum, hash

**Classification**:
The decision or attempt to decide whether a Post is Matched or Rejected. A technical failure is recorded as Failed, not Rejected.
_Avoid_: filtering, scoring, tagging

**Classify**:
The command `js classify`, or the automatic phase after `js fetch` when `classify.when` is `on_fetch`. It reads Pending and Failed Posts, applies the current Filter, and records Classifications. It never connects to WhatsApp or external job boards.
_Avoid_: sync, fetch, filter

**Fetch**:
The command `js fetch`. It reads all enabled Sources (or a single Source when filtered), isolates per-source errors, and stores new Posts. It does not require a Filter. It classifies afterward only when `classify.when` is `on_fetch`.
_Avoid_: sync, scrape, crawl, listen

**Classify when**:
The `config.json` setting `classify.when`: `on_fetch` runs classification after every fetch; `manual` leaves Posts Pending until the user runs `js classify`.
_Avoid_: schedule, timer

**Status**:
The Classification state of a Post: Pending, Matched, Rejected, or Failed.
_Avoid_: state, result

**Pending**:
A Post that has not been Classified yet. Pending Posts are not a tab; the UI shows their count and a warning.
_Avoid_: new, unprocessed

**Matched**:
A Post that the Classification says satisfies the Filter.
_Avoid_: relevant, accepted, passed

**Rejected**:
A Post that the Classification says does not satisfy the Filter. Rejected Posts are read-only in the UI.
_Avoid_: irrelevant, skipped, failed

**Failed**:
A Post whose Classification could not be completed because of an API, parsing, or technical error. It is retried on the next classification run and is read-only in the UI.
_Avoid_: rejected, error, broken

**Review**:
The human act of recording an outcome (Applied or Dismissed) on a Matched Post, or undoing it back to Unreviewed. Never performed by Classification or an AI agent.
_Avoid_: triage, approve

**Unreviewed**:
A Matched Post that the user has not yet marked as Applied or Dismissed.
_Avoid_: pending, new

**Applied**:
A Matched Post that the user has marked as applied to during Review. Distinct from Classification status.
_Avoid_: accepted, matched

**Dismissed**:
A Matched Post that the user has skipped during Review (for example, unsuitable, expired, or duplicate). Distinct from Rejected, which is produced by Classification.
_Avoid_: rejected, ignored, deleted

**Reviewed**:
A legacy combined label for Matched Posts with a recorded human Review outcome (Applied or Dismissed). The user can undo the Review.
_Avoid_: seen, read, done, archived

**Channel cursor**:
The highest WhatsApp server ID processed for a Channel. It advances even when a Post is contentless or a duplicate.
_Avoid_: offset, page, last message

**Fetch run**:
One execution of `js fetch`, recorded with its start, finish, status, per-Source counts, and new Post count.
_Avoid_: sync, job

**Classify run**:
One execution of classification, recorded with its start, finish, status, total, Matched, Rejected, and Failed counts.
_Avoid_: sync, batch

**Classifier**:
The component that applies the Filter to Pending and Failed Posts. It is either the keyword matcher or the AI client.
_Avoid_: AI, model, filter

**Model**:
The AI model selected for the AI backend, or the CLI preset's default when unset.
_Avoid_: provider, agent

**Config**:
The file `config.json`, the single source of truth for non-secret runtime settings such as the fetch interval, classification timing, Filter, AI endpoint, and web bind address. SQLite stores data, not settings.
_Avoid_: settings table, database settings

**Secrets**:
The OS credential store entry holding the optional AI API key, scoped to the project's data directory. `JOBSCRAPER_AI_API_KEY` overrides it. It is never stored in `config.json` or shown in `js config show` or `js status`.
_Avoid_: config, credentials

**Schedule**:
The native OS task that runs `js fetch` at `fetch.interval_minutes`. Install, inspect, print, or remove it with `js schedule`.
_Avoid_: listener, daemon, heartbeat

**Pending warning**:
The UI notice that Posts are waiting for classification. It tells the user to run `js classify`; the UI never runs classification.
_Avoid_: Classify button, auto-classify
