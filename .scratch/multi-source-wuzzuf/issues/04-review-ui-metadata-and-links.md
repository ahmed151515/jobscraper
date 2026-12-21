# 04: Review UI metadata and safe Wuzzuf apply links

**What to build:** Extend the local Review web API and UI so Wuzzuf Posts show their structured metadata and a clickable link straight to the Wuzzuf listing (so users can open the job and apply directly on Wuzzuf), while WhatsApp Posts keep rendering cleanly and identically to today. Every untrusted field renders safely without raw HTML injection, and links allow only `http`/`https` schemes.

**Blocked by:** 01 (End-to-end Wuzzuf fetch tracer bullet)

**Status:** resolved

## Acceptance criteria

- [x] The Review web API Posts payload includes optional nullable metadata fields (`title`, `company`, `url`, `location`, `work_mode`, `career_level`, `work_type`, `categories`, `published_at`, `expires_at`, `salary`) and a unified `sources` list joining both WhatsApp Channels (`post_channels`) and external Sources (`post_sources`).
- [x] Posts with structured metadata render a compact header above `content` showing only non-null fields (title, company, location, work mode, career level, work type, categories, salary, Published at date).
- [x] When `url` is present and uses strictly `http://` or `https://`, the card renders a clickable external link (e.g., `Open listing`, `target="_blank"`, `rel="noopener noreferrer"`) so the user can apply directly on Wuzzuf; non-`http(s)` schemes (such as `javascript:` or `data:`) are never rendered as links.
- [x] All external text renders via safe DOM text nodes (`textContent`), never `innerHTML`, preventing markup or script injection from untrusted job listings.
- [x] WhatsApp Posts (where all optional metadata fields are `NULL`) continue rendering identically to today with text, Source Channel names, and First seen timestamp.
- [x] Existing `Pending warning`, human-only `Review`/undo, read-only `Rejected` and `Failed` tabs, and zero UI-triggered Classification remain unchanged.
- [x] Web API and rendering tests verify unified `sources` (WhatsApp, Wuzzuf, and an exact-hash shared Post), optional metadata fields, safe rejection of dangerous URL schemes, escaping of HTML-like text in listing fields, and unchanged WhatsApp rendering.

## Answer

Implemented on branch `feat/multi-source-wuzzuf` (`f9b9611`): extended `Database.list_posts()` with the 11 nullable metadata columns and deduplicated unified `sources` list (keeping `channels` backwards-compatible), updated `src/jobscraper/web/app.py` with `.listing-meta` header + `safeExternalUrl()` (`http://`/`https://` only, `target="_blank"`, `rel="noopener noreferrer"`) + strict `textContent` rendering, and verified with `tests/test_db.py` and a Node.js fake-DOM harness in `tests/test_web.py`.
