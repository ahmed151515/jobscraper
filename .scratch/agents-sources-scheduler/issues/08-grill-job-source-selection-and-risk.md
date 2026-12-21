# Select v1 job sources and risk boundaries

Type: grilling
Status: resolved
Blocked by: 02, 03, 04

## Question

Based on [Research Wuzzuf public job access](02-research-wuzzuf-access.md), [Research LinkedIn job access and free API options](03-research-linkedin-access.md), and [Research clean public job APIs and RSS feeds](04-research-public-job-apis.md), which specific job sources belong in v1, which are deferred, and which are explicitly rejected?

For each candidate, weigh:

- Login-free / credential-free viability (respecting the no-LinkedIn-cookies / no-browser-automation default unless explicitly overridden).
- Anti-bot and breakage fragility.
- Terms of Service / legal / account-ban risk.
- Signal quality for Egypt/MENA and Remote roles (generalized beyond tech/backend).
- Whether third-party API keys (stored in `secrets.json`) are acceptable for any chosen aggregator source.

## Answer

*Resolved 2026-12-21 via grilling grounded in (1) a live read-only HTTP probe of `wuzzuf.net`, (2) a read-only overlap analysis of a real JobScraper instance (`2,850` posts across `13` WhatsApp channels), and (3) a live probe of 4 public Egypt Telegram channels (`t.me/s/...`). Note: `secrets.json` in the original question was superseded by OS `keyring` (`Secrets`) in Ticket 07 / amended `ADR-0007`.*

### Priority & Evidence Summary

- **Market focus for v1:** **Egypt first** (both tech and non-tech roles). Global remote boards are deferred until global remote hiring is prioritized.
- **Real WhatsApp DB evidence (`2,850` posts / `13` channels):**
  - `wuzzuf.net`: only `14` posts (`0.5%`) — **~99.5% net-new job inventory**.
  - `linkedin.com` / `lnkd.in`: `311` posts (`~11%`).
  - Direct HR emails: `975` posts (`~34%`); Google Forms: `59` posts.
  - `t.me/` links: `343` total, of which `292` (`85%`) point to `t.me/bkk9a` (mirror of already-followed WhatsApp channel `Bkka | بَـكّـه`). Live probe of `t.me/s/...` confirmed: `@bkk9a` (`75%` prefix overlap with WhatsApp DB) and `@banking_jops_internships` (`85%` overlap), while `@tawzeefy` (`56.3K` subs, general jobs) had only `10%` overlap (`18/20` unique) and `@opportunitysniper202` (`52.6K` subs, mostly scholarships/training) had `15%` overlap.
  - ATS links: `workable.com` appeared `30` times (`24` `apply.workable.com` links), `bamboohr.com`: `3`, `smartrecruiters.com`: `2`, `recruitee.com`: `2`; `greenhouse.io`, `lever.co`, and `ashbyhq.com` all appeared **`0`** times.

### Decisions

| Source | Decision | Rationale & Risk Boundary |
| --- | --- | --- |
| **WhatsApp Channels** (existing) | **Keep (v1)** | Existing baseline source (`ADR-0005`). |
| **Wuzzuf (`wuzzuf.net`)** | **Include (v1, primary new source)** | Live probe confirmed plain-HTTP access with zero Cloudflare challenge, no login, and no browser. `robots.txt` does **not** disallow `/api/`, `/sitemap-job-1.xml`, or `/jobs/p/` and explicitly sets `Content-Signal: search=yes,ai-input=yes,ai-train=no,use=reference`. `user_agreement` permits *"personal, non-commercial, and informational purposes"*. **Exclude** stale `/feeds/all-jobs.xml` (frozen at `2026-12-03`, `14.9 MB`) and Emotion CSS HTML scraping. Use incremental ID deduplication over live `sitemap-job-1.xml` (`127.1 KB` gzip, `4,677` Egypt jobs updated daily at `02:00`) and/or `GET /api/job` (`application/vnd.api+json`, exact newest/Egypt filter/sort params to be finalized before coding). Never bypass anti-bot/403 blocks. |
| **Telegram public channels (`t.me/s/...`)** | **Deferred (post-v1, opt-in)** | High duplication on channels mirroring already-followed WhatsApp communities (`@bkk9a` `75%`, `@banking_jops_internships` `85%`), though curated non-mirrored channels (e.g., `@tawzeefy`, `90%` unique) work cleanly over plain HTTP if reopened later. Also note cross-platform formatting footers broke exact SHA-256 matching (`in_wa_exact=0` vs `in_wa_prefix60=15–17`) — tracked for Ticket 09 deduplication. |
| **ATS Watchlists (`Workable`, `Greenhouse`, `Lever`, `Ashby`, `SmartRecruiters`)** | **Deferred (post-v1)** | Keep v1 focused on `WhatsApp + Wuzzuf`. When reopened, **prioritize `Workable` first** based on real Egypt DB evidence (`30` mentions vs `0` for Greenhouse/Lever/Ashby). |
| **Global Remote Boards (`Himalayas`, `Jobicy`, `WWR RSS`, `Arbeitnow`, `RemoteOK`, `Remotive`, `HN Who is hiring`)** | **Deferred (post-v1)** | Out of v1 priority while focus is Egypt-only. Also note ~60–70%+ of Himalayas/Jobicy/WWR listings are US/region-locked, and `Arbeitnow` is Germany-relocation focused. |
| **Third-party aggregators (`JSearch`, `SerpApi`, `Fantastic.jobs`, `Monid`, `Jooble Egypt`)** | **Deferred (post-v1, opt-in)** | Require external API keys/quotas/prepaid credits (e.g., `Monid`'s free daily tier covers people/profiles, while jobs are metered) and carry upstream/shutdown risk (*Proxycurl* precedent). `Jooble Egypt` returns truncated snippets with conflicting quota docs. |
| **Direct LinkedIn scraping (`jobs-guest`/`JobSpy`, Voyager/cookies, headless browsers)** | **Rejected** | Violates `robots.txt` (`Disallow: /jobs-guest/`) and User Agreement Section 8.2; `429`/`999`/`/authwall` instability and account-ban risk. |
| **`Working Nomads`** | **Rejected** | Undocumented endpoint with unverified redistribution/ToS posture. |
| **`Adzuna`** | **Rejected** | Egypt (`eg`) is not supported. |
| **`Bayt`, `Forasna`, `Naukrigulf`, `Tanqeeb`** | **Rejected** | No official public API or RSS feed. |
| **`Careerjet` (for background cron)** | **Rejected** | v4 API requires real end-user `user_ip`, `user_agent`, and HTTP `Referer` per request. |

### Cross-Cutting Rules

- **Domain-agnostic adapters:** No hardcoded tech/programming filters inside the Wuzzuf adapter (or any future adapter). Every role category is collected; the user's `Filter` decides what is `Matched`.
- **No Wuzzuf secrets; `keyring` for future keyed sources:** Wuzzuf requires **no API key or credentials**. If any future post-v1 source requires an API key, it must be stored in the OS `keyring` (`Secrets` in `GLOSSARY.md` / amended `ADR-0007`) with env-var override — never in `secrets.json` or `config.json`.
- **Incremental fetching (no wasted classification):** Only newly seen external job IDs are fetched in detail and inserted as `Pending` for classification. Existing seen IDs are skipped in memory before detail calls or AI classification.

### Live References Updated

- [research/wuzzuf-access.md](../research/wuzzuf-access.md) (live HTTP probe results added)
- [research/linkedin-access.md](../research/linkedin-access.md) (`Monid` note added)
