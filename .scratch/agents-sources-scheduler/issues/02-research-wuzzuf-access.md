# Research Wuzzuf public job access

Type: research
Status: resolved

## Question

How can Job Scraper collect job listings from Wuzzuf (`wuzzuf.net`) reliably without storing user credentials or running heavy browser automation (Playwright/Selenium)?

Investigate against primary sources:

1. Whether Wuzzuf exposes any official API, public RSS/sitemap, JSON/XHR/GraphQL search endpoints, or server-rendered HTML/JSON payloads (e.g., Next.js data or structured LD+JSON) reachable with plain HTTP requests.
2. Query parameters supported for filtering (keywords, location/Egypt/remote, date posted, pagination) and maximum page/result behavior.
3. Exact fields available on listings vs detail pages (stable job ID, canonical URL, title, company, location, salary, posted/published timestamp, summary/full description).
4. Anti-bot protections, rate limits, headers/cookies behavior, and instability risks.
5. Terms of Service / `robots.txt` rules regarding automated fetching of public listings.

Save findings with primary-source citations to `.scratch/agents-sources-scheduler/research/wuzzuf-access.md`.

## Answer

- **No official public API** (confirmed on `apis.io`: BasharSoft publishes no developer API, docs, or OpenAPI spec).
- **Candidate plain-HTTP surfaces (all need a live probe outside this offline sandbox):**
  1. **RSS/XML feed:** `GET https://wuzzuf.net/feeds/all-jobs.xml` (reported by Apify actor docs, with conflicting secondary claims — probe first).
  2. **Undocumented JSON:API-style internal endpoints:** `POST https://wuzzuf.net/api/search/job` (`startIndex`, `pageSize`, `longitude`, `latitude`, `q`) and `GET https://wuzzuf.net/api/job?filter[other][ids]=<ids>` (verified in open-source client `Aly-Reda/Wuzzuf-Jobs-Scraper`; returns `postedAt`, structured `salary` + `hideSalary`, `attributes`, `relationships`). Exact current filter keys, auth/cookies, and `pageSize` clamp need live verification.
  3. **Job detail structured data:** `GET https://wuzzuf.net/jobs/p/<slug>` checking `<script type="application/ld+json">` (`JobPosting`) (reported by Apify docs). Deduplicate on internal UUID or short alphanumeric slug prefix.
- **Avoid `/search/jobs/` HTML scraping:** Uses brittle Emotion CSS-in-JS class hashes (`css-1gatmva`, `css-m604qf`), pagination is ~15 jobs/page (verify `start=` page-vs-offset), and Apify docs report `robots.txt` disallows `/search/jobs/`.
- **Anti-bot & compliance risks:** Multiple Apify actors require residential/unblocker proxies due to Cloudflare challenges/`403` blocks on datacenter IPs; do **not** bypass challenges — surface blocks cleanly. Verbatim `https://wuzzuf.net/robots.txt` and `https://wuzzuf.net/user_agreement` (BasharSoft) were not retrievable offline and must be checked before enabling scheduled fetching.

Full findings, field matrix, source citations, and live probe checklist: [wuzzuf-access.md](../research/wuzzuf-access.md).
