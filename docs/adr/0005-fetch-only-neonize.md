# Use neonize 0.13.0 in fetch-only mode

**Status:** Accepted (updated 2026-12-23)

The v1 WhatsApp client is Python `neonize==0.13.0`, used only by the WhatsApp Source in `js auth`, `js channels`, and `js fetch`. There is no live listener, no `MessageEv` handler, no `newsletter_subscribe_live_updates` subscription, no subscription renewal, no heartbeat, and no Node/Baileys sidecar.

## Context

Phase 0 passed against a real WhatsApp Channel on Windows:

- `get_subscribed_newletters()` returned the followed Channel.
- `get_newsletter_messages()` returned plain text, extended text, and an image caption.
- `before` paging returned older Posts, and a repeated page produced only duplicates.
- A deleted/contentless Post with `Message=False` did not crash.
- `stop()` returned cleanly after a real session.

`newsletter_subscribe_live_updates` provides metadata such as views and reactions, not new Post content. Live delivery of new Channel Posts through `MessageEv` is possible but unproven. The 0.5.2 source introduced an optional `NewsletterMessage.Message` field and an encoder guard for the deleted-Post panic. In December 2026, WhatsApp began rejecting `neonize==0.5.2` (client version `2.3000.1047769893`) with `405 Client outdated`. `neonize==0.13.0` (released 2026-12-21) updates `whatsmeow` and retains optional `NewsletterMessage.Message`.

## Decision

Pin `neonize==0.13.0` exactly. Fetch only. For the WhatsApp Source, `js fetch` reads enabled Channels and stores new Posts; non-WhatsApp Sources (such as Wuzzuf) do not import or initialize `neonize` (for example, when WhatsApp is disabled or `js fetch --source wuzzuf` is run). `js classify` applies the Filter separately and never imports `neonize`.

Use a separate WhatsApp session database and a single-instance lock. Advance a per-Channel server-ID cursor, including for contentless and duplicate Posts. The native scheduler runs `js fetch`, not classification, at `fetch.interval_minutes`.

## Consequences

- New Posts appear within one schedule interval, not in real time.
- There is no long-running WhatsApp process and no session concurrency.
- Fetching does not require a Filter; a missing Filter leaves Posts Pending.
- Classification can run on demand and does not hold a WhatsApp session.
- Live metadata is not stored.
- The tool is read-only and never sends WhatsApp messages.
- The WhatsApp adapter handles `ClientOutdatedEv` and reports `405 Client outdated` directly instead of suggesting re-authentication.
- Live delivery can be added later if `MessageEv` proves reliable, without changing the database, classifier, or UI.
- Older `neonize` versions may panic on deleted/contentless Posts; do not loosen the pin.
