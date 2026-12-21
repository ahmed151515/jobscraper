# Clean Public Job APIs & RSS Feeds (Egypt/MENA & Remote)

Research date: 2026-12-21  
Ticket: [04-research-public-job-apis.md](../issues/04-research-public-job-apis.md)  
Method: Primary-source documentation, API specs, GitHub repos, and official Terms of Service verified via web search (no live HTTP probes were executed in this research step; items requiring live payload confirmation are flagged under [Unverified Claims & Gaps](#unverified-claims--gaps)).

---

## Executive Summary

1. **Remote-focused, login-free APIs/RSS are strong and plentiful.** Best immediate candidates for 30–60 min polling are **Jobicy** (`/api/jobs` — hourly staggered), **Himalayas** (`/jobs/api` — keyless for light use or free API key for 60 req/min & 10,000 req/day), **We Work Remotely RSS** (category feeds, free with attribution), **HN "Who is hiring?" via Algolia** (10,000 req/hr/IP, unstructured comments), and **Arbeitnow** (EU/Germany/UK + `remote` flag, up to 300/page).
2. **Watch polling limits & delays on RemoteOK and Remotive.** **Remotive** is **delayed 24 hours**, advises **max 4 requests/day**, and blocks >2 req/min — unsuitable for 15–60 min polling. **RemoteOK** has no published hard rate limit, returns a legal object at index `[0]`, and requires crediting + direct follow links; poll conservatively (e.g., every 1–6 h).
3. **Public ATS JSON APIs are the highest-signal low-risk source for targeted companies (including Egypt/MENA engineering hubs and remote-first firms).** **Greenhouse**, **Lever**, **Ashby**, and **SmartRecruiters** expose official unauthenticated public job-board JSON endpoints with direct employer postings, full descriptions, and minimal lag. **Workable** also has a public widget endpoint, but lacks documented limits and aggressively throttles by IP.
4. **Egypt/MENA job boards have no open public APIs or RSS feeds.** **Bayt**, **Forasna**, **Naukrigulf**, and **Tanqeeb** do not publish open developer APIs or public RSS feeds.
5. **Global aggregators have limited Egypt fit for headless polling:**
   - **Adzuna:** **Does NOT support Egypt (`eg`)** (19 supported markets only).
   - **Jooble:** Has an Egypt domain (`eg.jooble.org`), manual per-country API key request, truncated `snippet` only, and low free-tier quota (docs cite **100 req/day/key**; see discrepancy note below).
   - **Careerjet:** Supports Egypt (`careerjet.com.eg`, v4 API, `ar_EG`/`en_EG` locales), **but requires end-user `user_ip`, `user_agent`, and HTTP `Referer` on every call** — poor fit for headless background cron polling.

---

## Comparison Matrix

| Source | Category | Region / Focus | Auth | Polling Suitability (15–60 min) | Full Description? | Key Constraint / Risk |
|---|---|---|---|---|---|---|
| **Jobicy** | Public JSON API + RSS | Global Remote | None (public) | **Good at 60 min** (staggered off `:00`) | Yes (HTML) | Recommended sync ≤ 1/hr; credit + keep Jobicy URL |
| **Himalayas** | Public JSON API | Global Remote | None (light) or Free API Key | **Good (15–60 min)** | Yes (HTML) + `excerpt` | Must use exact `applicationLink`; no syndication to aggregators/Google/LinkedIn |
| **We Work Remotely** | Public RSS | Global Remote | None | **Good (30–60 min)** | Yes (HTML) | Attribute links back to WWR; no published rate limit |
| **HN "Who is hiring?" (Algolia)** | Public Search API | Tech / Global / Remote | None | **Good (15–60 min)** | Unstructured HTML comment | 1,000-hit hard cap per query; needs parsing for title/company/location/remote |
| **Arbeitnow** | Public JSON API | EU (DE/UK) + Remote | None | **Good (30–60 min)** | Yes (HTML) | Mostly Germany/UK/EU; link back to Arbeitnow.com |
| **RemoteOK** | Public JSON API | Global Remote | None | **Marginal (prefer 1–6 h)** | Yes | `[0]` element is legal notice; credit + direct follow link; no published rate limit |
| **Remotive** | Public JSON API | Global Remote | None | **Poor (max 4x/day)** | Yes (HTML) | **24 h delay**; >2 req/min blocked; no syndication to Google/LinkedIn/Jooble |
| **Working Nomads** | Exposed JSON Endpoint | Global Remote | None | **Avoid / Caution** | Unverified | Undocumented endpoint; check ToS before relying on it |
| **Greenhouse** | Public ATS API | Targeted companies | None (`GET`) | **Good (15–60 min, staggered)** | Yes (`?content=true`) | Requires curated list of `board_token` slugs |
| **Lever** | Public ATS API | Targeted companies | None (`GET`) | **Good (15–60 min, staggered)** | Yes (split HTML/plain blocks) | Separate US (`api.lever.co`) vs EU (`api.eu.lever.co`) hosts |
| **Ashby** | Public ATS API | Targeted companies | None (`GET`) | **Good (15–60 min, staggered)** | Yes (`descriptionHtml`) | Confirm `id` presence in live payload vs `jobUrl` |
| **SmartRecruiters** | Public ATS API | Targeted companies | None (public boards) | **Good (15–60 min, staggered)** | Unverified on list vs detail | 10 req/s & 8 concurrent limit (`X-RateLimit-*` headers) |
| **Workable** | Public ATS Widget | Targeted companies | None (widget) | **Low (≥60 min, gentle)** | Unverified | Undocumented limits; strict IP throttling/lockout |
| **Adzuna** | Aggregator API | 19 markets (**No Egypt**) | Free key (`app_id`/`app_key`) | **N/A for Egypt** | Truncated (not relevant) | Egypt (`eg`) unsupported; commercial use needs paid license after 14-day trial |
| **Jooble** | Aggregator API | Country-specific (`eg.jooble.org`?) | Manual free key per country | **Poor (few sweeps/day)** | No (`snippet` only) | Quota conflict: **100 req/day** vs older 500 lifetime claims |
| **Careerjet v4** | Aggregator API | Egypt (`ar_EG` / `en_EG`) | Publisher key (Basic Auth) | **Not suited for cron** | No (fragment/excerpt) | Requires end-user `user_ip`, `user_agent`, `Referer`; tracking redirect URLs |
| **Bayt / Forasna / Naukrigulf / Tanqeeb** | Regional Job Boards | Egypt / MENA | N/A | **N/A (no public API/RSS)** | N/A | No open developer API or public RSS feeds |

---

## 1. Remote-Focused Public APIs & RSS Feeds

### 1.1 RemoteOK
- **Endpoint:** `GET https://remoteok.com/api`
- **Auth:** None (login-free, no key).
- **Rate Limits:** **No published hard numeric rate limit** found in primary sources. Polite caching/polling required to avoid blocks.
- **Attribution / ToS:** RemoteOK Legal (`https://remoteok.com/legal`) requires linking back via a web or in-app hyperlink wherever API data is displayed. The JSON feed's **first array element (`[0]`)** is a metadata/legal object (not a job) containing `legal` attribution rules (credit RemoteOK, direct follow link back to the RemoteOK job URL). Data is provided "as is."
- **Response Structure & Fields:** Root JSON array (`data[0]` = legal metadata, `data[1:]` = job objects). Verified field names:
  - ID: `id`, `slug`
  - URL: `url`, `apply_url` (note: check live payload for whether `apply_url` is always present or redirect-wrapped)
  - Title: `position`
  - Company: `company`, `company_logo`
  - Location: `location` (often empty string for worldwide roles)
  - Remote flag: Implicit (remote-only board; no separate boolean verified)
  - Published timestamp: `epoch` (Unix seconds), `date` (ISO/date string)
  - Description: `description`
  - Extras: `tags`, `salary_min`, `salary_max`, `logo`
- **15–60 min Polling Suitability:** **Conservative / Marginal.** Full unpaginated feed with no published limit; polling every **1–6 hours** (sending a descriptive `User-Agent`) is safer than 15 min.
- **Primary Sources:** `https://remoteok.com/api`, `https://remoteok.com/legal`

### 1.2 Remotive
- **Endpoint:** `GET https://remotive.com/api/remote-jobs`
- **Docs:** `https://remotive.com/api-documentation` and `https://github.com/remotive-com/remote-jobs-api`
- **Auth:** None for public API (paid private API exists for higher volume / real-time needs).
- **Rate Limits (verified from official repo):**
  - Recommended max: **4 requests per day** (every ~6 hours).
  - Hard block: Requests exceeding **2 requests per minute** are blocked.
- **Attribution / ToS:**
  - **24-hour delay:** Public API jobs are intentionally delayed by 24 hours so Remotive gets attribution first.
  - Must **mention Remotive as the source** and **link back to the original Remotive URL**.
  - Must **not** submit Remotive jobs to third-party aggregators (explicitly naming Google Jobs, LinkedIn Jobs, Jooble).
  - Must **not** display jobs purely to harvest signups/emails.
  - Non-compliance results in access termination.
- **Exposed Fields** (`jobs[]` array inside `{ "job-count": ..., "jobs": [...] }`):
  - ID: `id`
  - URL: `url`
  - Title: `title`
  - Company: `company_name`, `company_logo`
  - Location: `candidate_required_location` (free-text, e.g., `"Worldwide"`, `"USA Only"`, `"Europe"`)
  - Remote flag: Implicit (remote-only board)
  - Published timestamp: `publication_date` (ISO-8601 string)
  - Description: `description` (HTML/text)
  - Extras: `category`, `job_type`, `tags`, `salary`
- **15–60 min Polling Suitability:** **Unsuitable.** Violates recommended max of 4x/day and gains nothing due to the 24 h delay. Poll at **6-hour intervals** max.
- **Primary Sources:** `https://remotive.com/api-documentation`, `https://github.com/remotive-com/remote-jobs-api`

### 1.3 Arbeitnow
- **Endpoints:** `GET https://www.arbeitnow.com/api/job-board-api` (separate regional UK endpoint also noted in docs; unverified exact path).
- **Docs:** `https://www.arbeitnow.com/blog/job-board-api`
- **Auth:** None (login-free, no key).
- **Rate Limits:** **No published programmatic rate-limit header or hard cap**; provided "as is." Heavy/abusive request patterns may be blocked.
- **Pagination (verified on `arbeitnow.com`):** Page-based via `?page=X` (up to **`per_page: 300`**). Response includes `links` (`first`, `last`, `prev`, `next` — `null` on final page) and `meta` (`current_page`, `from`, `path`, `per_page`, `to`).
- **Attribution / ToS:** Terms require linking back to `Arbeitnow.com` when publicly displaying API data.
- **Exposed Fields** (`data[]` array):
  - ID: `slug` (URL-friendly unique identifier; no numeric `id` field documented)
  - URL: `url`
  - Title: `title`
  - Company: `company_name`
  - Location: `location`
  - Remote flag: `remote` (boolean — important because Arbeitnow also includes onsite/hybrid EU roles)
  - Published timestamp: `created_at` (Unix integer timestamp)
  - Description: `description` (HTML)
  - Extras: `tags` (string array), `job_types` (array)
- **Regional Relevance Note:** Jobs are sourced directly from ATSs (Greenhouse, Lever, Ashby) and skew heavily toward **Germany / UK / Europe** — useful for Egypt-based devs targeting remote EU roles or relocation/visa sponsorship, less so for domestic Egypt roles.
- **15–60 min Polling Suitability:** **Good at 30–60 min** (typically page 1 alone covers fresh postings).
- **Primary Sources:** `https://www.arbeitnow.com/api/job-board-api`, `https://www.arbeitnow.com/blog/job-board-api`

### 1.4 Jobicy
- **Endpoints:**
  - Primary REST API: `GET https://jobicy.com/api/jobs` (supports query params including `count` up to 100, `geo`, `industry`, `tag`, `level`, `type`)
  - Legacy REST API (still supported): `GET https://jobicy.com/api/v2/remote-jobs`
  - RSS & Docs Hub: `https://jobicy.com/jobs-rss-feed`
- **Auth:** None for public read endpoints (commercial API keys exist separately for direct employer URLs).
- **Rate Limits:**
  - **Hard limit:** **30 requests per second per IP** (limited burst, shared across Jobs API endpoints). Exceeding returns **HTTP 429** with `Retry-After` header.
  - **Recommended best practice:** Cache responses, spread requests, run automated syncs **no more than once per hour**, and avoid exact top-of-hour (`:00`).
- **Attribution / ToS:** For public/free endpoints and RSS feeds, must keep **Jobicy as original source** and preserve the returned **Jobicy listing `url`**. (Commercial keyed tier waives source attribution for paid listings.)
- **Exposed Fields** (`jobs[]` array; verified for v2 payload — confirm exact parity on `/api/jobs` during implementation):
  - ID: `id`
  - URL: `url`
  - Title: `jobTitle`
  - Company: `companyName`
  - Location: `jobGeo` (e.g., `"USA"`, `"Europe"`, `"Anywhere"`)
  - Remote flag: Implicit (remote-only board)
  - Published timestamp: `pubDate` (date-time string, e.g., `"YYYY-MM-DD HH:MM:SS"` or ISO UTC)
  - Description: `jobDescription` (HTML)
- **15–60 min Polling Suitability:** **Good at 60 min (staggered off `:00`).** Avoid 15 min polling to respect documented sync guidance.
- **Primary Sources:** `https://jobicy.com/jobs-rss-feed`, `https://jobicy.com/api/jobs`, `https://jobicy.com/api/v2/remote-jobs`

### 1.5 We Work Remotely (WWR) RSS
- **Endpoints (official RSS feeds):**
  - All jobs: `https://weworkremotely.com/remote-jobs.rss`
  - Programming (all): `https://weworkremotely.com/categories/remote-programming-jobs.rss`
  - Full-Stack: `https://weworkremotely.com/categories/remote-full-stack-programming-jobs.rss`
  - Back-End: `https://weworkremotely.com/categories/remote-back-end-programming-jobs.rss`
  - Front-End: `https://weworkremotely.com/categories/remote-front-end-programming-jobs.rss`
  - DevOps & SysAdmin: `https://weworkremotely.com/categories/remote-devops-sysadmin-jobs.rss`
  - Product: `https://weworkremotely.com/categories/remote-product-jobs.rss`
  - Design: `https://weworkremotely.com/categories/remote-design-jobs.rss`
  - Customer Support: `https://weworkremotely.com/categories/remote-customer-support-jobs.rss`
  - Sales & Marketing: `https://weworkremotely.com/categories/remote-sales-and-marketing-jobs.rss`
  - Management & Finance: `https://weworkremotely.com/categories/remote-management-and-finance-jobs.rss`
  - All Other: `https://weworkremotely.com/categories/all-other-remote-jobs.rss`
- **Auth:** None.
- **Rate Limits:** No published numeric rate limit found; standard polite RSS polling (with `ETag` / `If-Modified-Since` if supported).
- **Attribution / ToS:** Official RSS page states anyone may use the feeds for free **provided links are attributed back to We Work Remotely**.
- **Exposed Fields** (XML `<item>` elements):
  - ID: `<guid>` (set to absolute job URL)
  - URL: `<link>` (matches `<guid>`)
  - Title & Company: `<title>` — combined as `"Company Name: Job Title"` (needs splitting)
  - Location: `<region>` (custom tag, e.g., `"Anywhere in the World"`, `"USA Only"`, `"Europe Only"`)
  - Remote flag: Implicit (remote-only board)
  - Published timestamp: `<pubDate>` (RFC-822)
  - Description: `<description>` (HTML-escaped)
  - Extras: `<type>` (custom tag, e.g., `"Full-Time"`, `"Contract"`)
- **15–60 min Polling Suitability:** **Good (30–60 min)** using category feeds (e.g., programming + devops) to reduce payload size.
- **Primary Sources:** `https://weworkremotely.com/remote-jobs.rss` (category listing linked on WWR RSS page)

### 1.6 Hacker News "Who is hiring?" via Algolia HN Search API
- **Endpoints:**
  - Find monthly "Who is hiring?" threads: `GET https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring`
  - Fetch comments inside a thread: `GET https://hn.algolia.com/api/v1/search_by_date?tags=comment,story_{STORY_ID}&hitsPerPage=100`
  - (Use `numericFilters=created_at_i>...` for incremental polling and to work around the 1,000-hit cap.)
- **Docs:** `https://hn.algolia.com/api`
- **Auth:** None.
- **Rate Limits:** **10,000 requests per hour per IP**.
- **Pagination Limit:** Hard cap of **1,000 hits per query** regardless of `page`. Must advance using `numericFilters=created_at_i>{last_seen}` to read large threads completely.
- **Attribution / ToS:** Official public HN search API; link back to `https://news.ycombinator.com/item?id={objectID}`.
- **Exposed Fields** (`hits[]`):
  - ID: `objectID` (HN item ID)
  - URL: Construct as `https://news.ycombinator.com/item?id={objectID}` (comments have no `url`)
  - Title / Company / Location / Remote flag: **Not structured** — embedded inside free-form `comment_text` (usually pipe-separated header line like `Company | Role | Location | Remote | ...`, requiring parsing or LLM extraction)
  - Published timestamp: `created_at_i` (Unix integer), `created_at` (ISO string)
  - Description: `comment_text` (HTML)
  - Extras: `parent_id`, `story_id`, `author` (filter `parent_id == story_id` to isolate top-level job posts from reply threads!)
- **15–60 min Polling Suitability:** **Excellent** for incremental polling (`created_at_i > watermark`), especially during the first week of each month when new threads surge.
- **Primary Sources:** `https://hn.algolia.com/api`

### 1.7 Additional Strong Login-Free Option: Himalayas
- **Endpoints:** `GET https://himalayas.app/jobs/api` and `GET https://himalayas.app/jobs/api/search` (cursor pagination via `?cursor=...`, `nextCursor`).
- **Docs:** `https://himalayas.app/api`
- **Auth:**
  - **None required** for quick tests / light usage (lower unauthenticated limits).
  - **Free API key** (`Authorization: Bearer YOUR_API_KEY`) for production/higher volume.
- **Rate Limits:**
  - Keyed (free tier): **60 requests/minute** and **10,000 requests/UTC day** (shared across keys). Cache hits do **not** count against quota.
  - Unauthenticated: Lower limit (exact figure not published in search excerpts).
- **Attribution / ToS:** Commercial use permitted without prior permission **if you follow all four rules**:
  1. Every Apply action must use the exact API-supplied **`applicationLink` unchanged** (do not replace with direct employer/ATS link).
  2. Show a **visible attribution link/text** identifying Himalayas (`himalayas.app`).
  3. Display **only on sites/apps you operate** — do **not** redistribute to other job boards, aggregators, Google Jobs, or LinkedIn Jobs (including via public feeds or `JobPosting` schema).
  4. Promptly remove/update **expired** listings (`expiryDate`).
- **Exposed Fields** (`jobs[]` inside `{ limit, offset, nextCursor, totalCount, updatedAt, jobs }`):
  - ID: `guid`
  - URL: `applicationLink` (mandatory apply target)
  - Title: `title`
  - Company: `companyName`, `companySlug`, `companyLogo`
  - Location: `locationRestrictions` (array of country names; **`[]` = worldwide!**), `timezoneRestrictions` (numeric array)
  - Remote flag: Implicit (remote-only board)
  - Published timestamp: `pubDate` (Unix seconds); also `expiryDate`
  - Description: `description` (sanitized HTML) and `excerpt` (plain-text summary)
  - Extras: `employmentType`, `minSalary`, `maxSalary`, `salaryPeriod`, `currency`, `seniority`, `categories`, `parentCategories`
- **15–60 min Polling Suitability:** **Excellent (15–60 min)** — strongly recommend registering a free API key for reliable headroom and checking `updatedAt` / `expiryDate`.
- **Primary Sources:** `https://himalayas.app/api`

### 1.8 Not Recommended Without Review: Working Nomads
- **Endpoint seen in ecosystem:** `https://www.workingnomads.com/api/exposed_jobs/` (also `.co`).
- **Status:** Widely referenced in community scrapers/blogs as a keyless JSON feed, **but no official public developer API documentation or third-party redistribution terms were verified** on `workingnomads.com`. Governed by general Working Nomads Terms of Service (Career Portal s.r.o.).
- **Recommendation:** Treat as **unverified/unofficial** — do not build a core dependency on it without checking ToS directly.

---

## 2. Public ATS Job Board JSON APIs (Targeted Company Watchlists)

For Egypt/MENA engineering hubs and remote-friendly companies, polling their public ATS JSON endpoint directly is often **higher signal, faster (zero aggregator lag), cleaner, and lower legal risk** than scraping job boards. You maintain a list of known company board slugs.

### 2.1 Greenhouse Job Board API
- **Endpoint:** `GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true`
- **Docs:** `https://developers.greenhouse.io/job-board.html`
- **Auth:** None for `GET` requests (only `POST` application submission needs Basic Auth).
- **Rate Limits:** No strict public `GET` rate limit documented (heavily cached; Harvest API's 50 req/10 s limit applies to private authenticated endpoints, not the public board). Dynamic throttling/blocks may still trigger on spikes.
- **Attribution / ToS:** Official public API built for displaying job boards; links go directly to the employer's Greenhouse posting (`absolute_url`).
- **Exposed Fields** (`jobs[]` + `meta`):
  - ID: `id` (job post ID), `internal_job_id`, `requisition_id`
  - URL: `absolute_url`
  - Title: `title`
  - Company: Implicit from `board_token` (store display name in watchlist config)
  - Location: `location.name` (+ `offices[]` array with `?content=true`)
  - Remote flag: No dedicated boolean verified — parse `location.name` / `content` / `metadata`
  - Published timestamp: `updated_at` (ISO-8601 — note: last-modified, not guaranteed first-published!)
  - Description: `content` (HTML-entity-encoded; only present with `?content=true`)
  - Extras: `departments[]`, `language`, `metadata`
- **15–60 min Polling Suitability:** **Excellent** for curated watchlists (stagger requests across boards).
- **Primary Sources:** `https://developers.greenhouse.io/job-board.html`

### 2.2 Lever Postings API
- **Endpoints:**
  - Global/US: `GET https://api.lever.co/v0/postings/{site}?mode=json`
  - EU: `GET https://api.eu.lever.co/v0/postings/{site}?mode=json`
  - Supports `limit`, `skip`, `location`, `team`, `department`, `commitment`, `group`.
- **Docs:** `https://github.com/lever/postings-api`
- **Auth:** None (keyless public endpoint).
- **Rate Limits:** No published strict limit for public `v0` Postings API (note: authenticated `v1` Data API is 10 req/s steady, 20 req/s burst — do not assume identical for `v0`, treat politely).
- **Attribution / ToS:** Official public API for career pages; links directly to `hostedUrl` / `applyUrl`.
- **Exposed Fields** (JSON array of posting objects):
  - ID: `id`
  - URL: `hostedUrl`, `applyUrl`
  - Title: `text`
  - Company: Implicit from `{site}` slug
  - Location: `categories.location` (plus `team`, `department`, `commitment`)
  - Remote flag: `workplaceType` (`remote`, `hybrid`, `onsite`)
  - Published timestamp: `createdAt` *(commonly cited as Unix ms, **not verbatim in retrieved GitHub snippet** — verify live)*
  - Description: Split across `descriptionPlain`, `lists[]` (`{ text, content }`), and `additional` (HTML) — assemble in order
  - Extras: `salary` (when published)
- **15–60 min Polling Suitability:** **Excellent** for curated watchlists (remember to try `api.eu.lever.co` for EU-hosted tenants).
- **Primary Sources:** `https://github.com/lever/postings-api`

### 2.3 Ashby Public Job Posting API
- **Endpoint:** `GET https://api.ashbyhq.com/posting-api/job-board/{JOB_BOARD_NAME}?includeCompensation=true`
- **Docs:** `https://developers.ashbyhq.com/docs/public-job-posting-api`
- **Auth:** None (unauthenticated, edge-cached public endpoint).
- **Rate Limits:** No published numeric cap for the public posting surface. Edge-throttling applies per IP if polled aggressively.
- **Attribution / ToS:** Official public endpoint for hosted/custom career pages.
- **Exposed Fields:**
  - ID: **Verify live** — authenticated `jobPosting.list` exposes UUID `id`; public posting docs emphasize `jobUrl` / `applyUrl` (check whether `id` is included in the public response)
  - URL: `jobUrl`, `applyUrl`
  - Title: `title`
  - Company: Implicit from `{JOB_BOARD_NAME}`
  - Location: `location` (verify `secondaryLocations` live)
  - Remote flag: `isRemote` (boolean; may be `true` for Hybrid too!) + `workplaceType` (`"Remote"`, `"Hybrid"`, `"OnSite"`)
  - Published timestamp: `publishedAt` (ISO-8601 UTC)
  - Description: `descriptionHtml` (verify `descriptionPlain` live)
  - Extras: `compensation` (only when `includeCompensation=true`: `compensationTierSummary`, `scrapeableCompensationSalarySummary`, `compensationTiers`)
- **15–60 min Polling Suitability:** **Excellent** for curated watchlists (stagger requests).
- **Primary Sources:** `https://developers.ashbyhq.com/docs/public-job-posting-api`

### 2.4 Bonus Public ATS Options
- **SmartRecruiters Posting API** (`GET https://api.smartrecruiters.com/v1/companies/{companyIdentifier}/postings`):
  - **Auth:** None for public job boards (API key/OAuth only for internal postings).
  - **Rate Limits (documented):** **10 req/s** and **8 concurrent requests**; returns HTTP 429 and `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Concurrent-Limit`, `X-RateLimit-Concurrent-Remaining`.
  - **Filters:** `q`, `limit`, `offset`, `country`, `region`, `city`, `department`, `language`. Useful for large multinational employers hiring in Egypt!
  - **Note:** Confirm whether full description requires a second per-posting detail call during implementation.
- **Workable Public Widget** (`GET https://apply.workable.com/api/v1/widget/accounts/{clientname}`):
  - **Auth:** None (public widget endpoint; official v3 developer API requires Bearer token).
  - **Rate Limits:** Undocumented for public widget; enforced strictly per IP with aggressive temporary lockouts on rapid scraping (v3 API is 10 req/10 s).
  - **Recommendation:** Use only sparingly (≥60 min, low concurrency) if a target company exclusively uses Workable.

---

## 3. Egypt / MENA Job Boards & Global Aggregators

### 3.1 Regional Egypt / MENA Boards (No Public API / RSS)
| Board | Public API? | Public RSS? | Notes |
|---|---|---|---|
| **Bayt** (`bayt.com`) | **No** | **No** | Standard Terms & Conditions govern web/employer use; no developer API docs or public RSS feeds found. |
| **Forasna** (`forasna.com`) | **No** | **No** | Integrations handled via private B2B partnerships (e.g., enterprise recruitment/Forasna Workforce Connect); no open API or RSS. |
| **Naukrigulf** (`naukrigulf.com`) | **No** | **No** | Recruiter tools only; no open developer API or actively promoted public RSS syndication feeds found. |
| **Tanqeeb** (`tanqeeb.com`) | **No** | **No** | Operated by Izam, Inc.; no public developer API or public RSS feeds found. Terms restrict unauthorized extraction. |

### 3.2 Adzuna API — **Egypt NOT Supported**
- **Endpoint pattern:** `GET https://api.adzuna.com/v1/api/jobs/{country}/search/{page}?app_id={ID}&app_key={KEY}`
- **Docs:** `https://developer.adzuna.com/docs/search`
- **Egypt Coverage:** **NOT supported.** No `eg` country code exists. Supported 19 markets are: `at`, `au`, `be`, `br`, `ca`, `ch`, `de`, `es`, `fr`, `gb`, `in`, `it`, `mx`, `nl`, `nz`, `pl`, `sg`, `us`, `za`.
- **Auth & Free Tier:** Free signup (`app_id` + `app_key`), intended for evaluation, personal use, and light academic research. Production/commercial use requires a license agreement after a 14-day trial.
- **Verdict:** **Skip** for Egypt (only consider if later expanding to EU/UK/US relocation markets).

### 3.3 Jooble REST API — **Conditional / Low-Frequency Only**
- **Endpoint pattern:** `POST https://jooble.org/api/{api_key}` (country-specific domain infrastructure; **each country/domain requires its own unique key** — check Egypt portal `https://eg.jooble.org/api/about` or main registration `https://jooble.org/api/about`).
- **Auth:** Manual request form (not self-service instant dashboard); key emailed after approval.
- **Rate Limits (discrepancy flagged):**
  - Jooble API documentation excerpts cite **100 requests/day per key** (reset midnight UTC) for a specific country domain.
  - Older/secondary sources cite a **500 requests lifetime cap** unless a custom increase is requested. **Verify exact current cap when approved.**
- **Attribution / ToS:** Aggregator traffic-driver model; `link` routes back through Jooble. Terms restrict data warehousing/unauthorized scraping beyond limits.
- **Request Body (JSON):** `keywords` (required), `location` (required), `radius`, `salary`, `page`, `ResultOnPage`.
- **Exposed Fields** (`jobs[]` inside `{ totalCount, jobs }`):
  - ID: `id`
  - URL: `link` (Jooble redirect URL)
  - Title: `title`
  - Company: `company`
  - Location: `location`
  - Remote flag: None dedicated (parse `title`/`location`/`snippet`)
  - Published timestamp: `updated` (ISO string)
  - Description: **`snippet` only (truncated excerpt, not full description)**
  - Extras: `salary`, `source`, `type`
- **15–60 min Polling Suitability:** **Poor.** Even at 100 req/day, polling 4 queries every 15 min exhausts the daily quota in 6 hours. Only viable for **low-frequency sweeps (e.g., 2–4×/day)** with a small query set, after confirming Egypt key approval.

### 3.4 Careerjet Partner API (v4) — **Egypt Supported, Wrong Shape for Headless Cron**
- **Endpoint:** `GET https://search.api.careerjet.net/v4/query`
- **Docs:** `https://www.careerjet.com.eg/partners/api` (Egypt site: `careerjet.com.eg`)
- **Egypt Coverage:** **Supported.** `locale_code` accepts **`ar_EG`** (Arabic) / **`en_EG`** (English) — confirm exact active locale string in your Publisher account.
- **Auth:** Free Publisher API key via **HTTP Basic Auth** (username = `API_KEY`, password = empty string `""`, Base64 of `API_KEY:`).
- **Mandatory Per-Request End-User Fields (critical blocker for cron!):**
  - `user_ip` (required): real IP of the end-user performing the search.
  - `user_agent` (required): end-user browser `User-Agent`.
  - HTTP `Referer` header (required): exact publisher page URL where the search executes.
- **Rate Limits:** Secondary API directories cite **~1,000 requests/hour** (not verbatim in retrieved official v4 doc snippet — verify in publisher dashboard).
- **Attribution / ToS:** Built for live publisher search pages, not raw warehousing. Must keep tracking redirect `url` (`jobviewtrack.com`) intact and attribute Careerjet.
- **Exposed Fields** (`jobs[]` inside `{ type, hits, message, pages, response_time, jobs }`):
  - ID: None documented (dedup by `url` or composite key)
  - URL: `url` (`jobviewtrack.com` redirect)
  - Title: `title`
  - Company: `company`
  - Location: `locations`
  - Remote flag: None dedicated
  - Published timestamp: `date` (RFC-style date string)
  - Description: **`description` excerpt/fragment only** (`fragment_size`, default 120 chars)
  - Extras: `salary` (e.g., EGP)
- **15–60 min Polling Suitability:** **Not suitable for headless background cron polling** because `user_ip`/`user_agent`/`Referer` must reflect real end-user requests. Only consider for **on-demand, user-initiated search** inside the UI.

---

## Unverified Claims & Gaps (Verify Before Building Adapters)

Because this research relied on primary-source documentation via web search without live HTTP probes:

1. **Live JSON/XML payload verification needed** for all chosen adapters before locking parsers:
   - `RemoteOK`: confirm `apply_url` vs `url`, whether `id` is numeric/string, and exact current `legal` text at index `[0]`.
   - `Jobicy`: confirm exact field-name parity between `/api/jobs` (recommended) and `/api/v2/remote-jobs`, plus actual RSS XML fields at `https://jobicy.com/jobs-rss-feed`.
   - `Lever`: confirm exact `createdAt` type/unit (Unix ms expected).
   - `Ashby`: confirm whether public `posting-api/job-board` emits UUID `id`, `secondaryLocations`, and `descriptionPlain`.
   - `SmartRecruiters`: confirm whether list endpoint includes description or needs per-job detail fetch.
   - `We Work Remotely`: confirm exact `ETag` / `Last-Modified` header support.
   - `Himalayas`: confirm unauthenticated rate limit and exact cursor format.
2. **Egypt aggregator portal confirmations** (require signup/account):
   - **Jooble:** confirm `eg.jooble.org/api/about` approves Egypt API keys and whether the free quota is **100 req/day** or **500 lifetime**.
   - **Careerjet:** confirm active `ar_EG` / `en_EG` locale strings and exact official rate limit in the Publisher portal.
3. **Adzuna official country page:** the 19-country list (`at`…`za`, no `eg`) was consistent across multiple sources and Adzuna docs queries, though the exact official `developer.adzuna.com` countries table wasn't retrieved verbatim.

---

## Recommended Source Priority for Job Scraper

1. **Start with (Tier 1 — Remote, Login-Free, Clean):**
   - **Himalayas** (`/jobs/api`, get free API key — 15–60 min)
   - **Jobicy** (`/api/jobs` — 60 min, staggered off `:00`)
   - **We Work Remotely RSS** (programming/backend/fullstack/devops category feeds — 30–60 min)
   - **HN "Who is hiring?" via Algolia** (15–60 min incremental `created_at_i`, parse comment text)
   - **Arbeitnow** (`/api/job-board-api` — 30–60 min, filter `remote=true` or EU relocation)
   - Optional lower-cadence: **RemoteOK** (every 1–6 h), **Remotive** (max 4×/day, acknowledge 24 h lag)
2. **Highest-Signal Egypt/MENA + Remote Watchlist (Tier 2 — Public ATS APIs):**
   - Build one generic ATS connector supporting **Greenhouse**, **Lever** (US+EU), **Ashby**, and **SmartRecruiters** over a user-editable watchlist of Egypt/MENA tech companies and remote-first targets. Zero aggregator lag, full descriptions, lowest ToS/ban risk.
3. **Optional Egypt Aggregators (Tier 3):**
   - **Jooble Egypt** only after manually obtaining a key and accepting truncated snippets + low daily sweep cadence.
   - **Careerjet Egypt** only if adding live user-triggered search (not scheduled background polling).
   - **Skip** Adzuna (no Egypt), Working Nomads (undocumented endpoint), and Bayt/Forasna/Naukrigulf/Tanqeeb (no public API/RSS).
