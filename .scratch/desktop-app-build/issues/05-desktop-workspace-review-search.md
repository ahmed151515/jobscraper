# 05: Desktop Workspace (review, search, filters, pagination, and busy banner)

**What to build:** Build the Variant A split-pane Workspace wired to real SQLite data so users can browse, search, filter, sort, paginate, and review Posts across `Unreviewed`, `Applied`, `Dismissed (You)`, `Rejected (AI)`, `Failed`, and `Pending`, with keyboard shortcuts, full Wuzzuf metadata, bidi-safe Arabic/English rendering, and a live non-blocking Busy/Lock banner.

**Blocked by:** 02, 03, 04

**Status:** ready-for-agent

- [ ] Sidebar displays live counts for `Unreviewed`, `Applied`, `Dismissed (You)`, `Rejected (AI)`, `Failed`, and `Pending` wired to DB counts.
- [ ] Topbar stays focused on Search (`Ctrl+K`), `Source` filter (`All`, `Wuzzuf`, `WhatsApp`, or individual Channels), `Work mode` filter, `Fetch`, and `Classify` — with zero Theme or Language controls in the topbar.
- [ ] List pane includes `Sort` (`Newest seen` / `Newest published`), real `Newer` / `Older` pagination wired to `list_posts(page=...)`, and word-boundary truncated bidi-safe snippets.
- [ ] Detail pane displays wrapping `FlowLayout` metadata pills (`Source`, `Location`, `Work mode`, `Career level`, `Work type`, `Salary`), `First seen`, `Published at`, `Expires at`, `AI backend` / `Model` / integer `vN` `Filter version`, word-wrapped `reason` or `error` box, bidi-safe full Post body, and **Open Wuzzuf** / **Copy Link** actions.
- [ ] `Matched` Posts offer **Applied** (`A`), **Dismiss** (`X`), and **Undo** (`U`) wired to `review_post()`, updating counts and lists immediately; **no** single-post `Re-classify` appears on `Matched` or `Rejected` Posts.
- [ ] `Failed` Posts display the technical error clearly with a **Retry** action (triggering `Classify` on `Pending`/`Failed`).
- [ ] Keyboard shortcuts (`Ctrl+K`, `J`/`K`, `A`, `X`, `U`) do not fire while typing inside inputs or editors.
- [ ] Empty states display helpful copy and a direct button to setup when no Filter is configured or no Sources are enabled.
- [ ] Non-blocking Busy/Lock banner polls active `fetch.lock`, `classify.lock`, and `whatsapp.lock` files, disabling conflicting triggers while keeping browsing, search, and review active.
- [ ] At compact widths (`< 820px`), the list/detail splitter stacks vertically with zero clipped text or buttons.
- [ ] Offscreen Qt tests verify review transitions + Undo, absence of `Re-classify`, search/filter/sort/pagination, Arabic RTL bidi isolation on salaries/dates/hashes, lock banner activation, and `640×360` layout acceptance.
