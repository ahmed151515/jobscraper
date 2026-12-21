# LinkedIn Job Access and Free API Options

**Date:** 2026-12-21  
**Ticket:** [03-research-linkedin-access.md](../issues/03-research-linkedin-access.md)  
**Scope:** Compare official LinkedIn APIs, login-free guest endpoints, notable open-source "free LinkedIn API" libraries, third-party freemium job APIs, and legal/ToS/account-ban risks.

> **Verification note:** Research was conducted against primary-source docs/repos returned via web search (`learn.microsoft.com`, `github.com`, `linkedin.com`, `serpapi.com`, `rapidapi.com`, `jooble.org`, `adzuna.com`, `openwebninja.com`, `apify.com`, `nubela.co`). Because the sandbox has no outbound network access, live HTTP probes against `linkedin.com` endpoints and full raw-page fetches were not performed. Claims that come only from secondary sources, search summaries, or conflicting reports are explicitly flagged as **unverified** or **disputed**. Nothing here constitutes legal advice.

---

## Executive Summary

**Can you access LinkedIn job listings reliably without storing LinkedIn passwords/cookies or running heavy browser automation?**

- **Official LinkedIn API:** **No.** LinkedIn has no public/self-serve Jobs Search API. The official Talent Solutions Job Posting API is strictly for approved partners to *publish* jobs outward to LinkedIn, not to search or aggregate them.
- **Direct login-free guest HTTP (`jobs-guest/jobs/api/...`):** **Works technically at low volume, but is fragile and violates `robots.txt` / User Agreement.** It requires no credentials or browser, returns raw HTML (not JSON), caps pagination, rate-limits aggressively (`429` / `999` / `/authwall`), and is explicitly disallowed by `robots.txt` (`Disallow: /jobs-guest/`).
- **Open-source libraries:** Only the login-free HTTP bucket (e.g., `speedyapply/JobSpy`, `VishwaGauravIn/linkedin-jobs-api`) avoids credentials and browsers; Voyager wrappers (e.g., `tomquirk/linkedin-api`, now removed/private) require `li_at` cookies or passwords and risk account bans; browser scrapers (`spinlud/*`, `joeyism/linkedin_scraper`) require heavy Chrome/Playwright/Patchright runtimes *and* authenticated sessions.
- **Third-party freemium APIs:** Viable for **low-volume personal/prototype use without LinkedIn credentials** — e.g., SerpApi `linkedin_jobs` (250 searches/mo free), JSearch via OpenWeb Ninja/RapidAPI (200 req/mo free, indirectly via Google for Jobs), or Fantastic.jobs on RapidAPI (25 req/mo, 250 jobs/mo free). None provides LinkedIn-blessed access, quotas are tight, and vendors carry shutdown risk (see *LinkedIn v. Nubela / Proxycurl*, 2025). Adzuna and Jooble are legitimate job aggregators but do **not** offer a reliable LinkedIn feed.

**Bottom line for a zero-credential, no-browser job scraper:** Avoid storing LinkedIn credentials/cookies (`li_at`) and avoid headless browser automation. If LinkedIn coverage is desired at all, treat it as an optional, rate-limited, best-effort source — either via a low-volume third-party free tier (e.g., JSearch via Google for Jobs or SerpApi `linkedin_jobs`) or acknowledging the ToS/stability risk of login-free `jobs-guest` HTTP — rather than a primary, guaranteed dependency.

---

## 1. Official LinkedIn Jobs API Availability & Eligibility

Verified against Microsoft Learn's LinkedIn Talent Solutions documentation:

- **No public Job Search API:** LinkedIn does **not** expose an open-access or self-serve REST API for searching, reading, or aggregating its global job-seeker inventory.
- **What actually exists — Job Posting API (outbound only):**
  - Core endpoint (versioned REST model): `POST https://api.linkedin.com/rest/simpleJobPostings:batchCreate` (up to 100 postings per batch; OAuth 2.0 client credentials + `LinkedIn-Version` header, e.g., `202611` shown in Microsoft Learn docs).
  - Complementary endpoints: Job Posting Status API / Notifications API (track status changes for jobs *you* posted) and XML Feeds for ATS ingestion.
  - Supports Basic (free) and Promoted (paid job-slot) postings — Promoted postings require explicit Business Development approval.
- **Partner Program eligibility:**
  - Restricted strictly to **approved LinkedIn Talent Solutions Partners** (ATS vendors, enterprise clients, job distributors).
  - Requires contacting a LinkedIn Relationship Manager / Business Development contact or submitting the **LinkedIn Talent Solutions Partner Request Form**.
  - Requires meeting evaluation criteria, signing a formal **API agreement with strict data restrictions**, and ensuring customers accept *LinkedIn Jobs Terms and Conditions* (with audit records maintained).
- **Open Permissions comparison:** Self-service "Open Permissions" in the LinkedIn Developer Portal cover only Consumer Solutions scopes (e.g., *Sign In with LinkedIn using OpenID Connect* and `w_member_social` / *Share on LinkedIn*). Talent Solutions APIs are **never** self-serve.

**Primary sources:**
- Microsoft Learn — LinkedIn Talent Solutions / Job Posting API documentation: `https://learn.microsoft.com/en-us/linkedin/talent/` (search-verified pages covering Job Posting API access restrictions, `POST /rest/simpleJobPostings:batchCreate`, `LinkedIn-Version: 202611`, Job Posting Status/Notifications APIs, and Partner Request Form).
- Microsoft Learn — LinkedIn Open Permissions / Shared API docs: `https://learn.microsoft.com/en-us/linkedin/shared/` (search-verified distinction between self-service Consumer Open Permissions and vetted Talent Solutions products).
- *Note:* Exact URL paths under `/en-us/linkedin/talent/` were surfaced via Google grounding redirects; confirm exact slug before deep-linking in production docs.

---

## 2. Login-Free Guest Job-Search Endpoints (`jobs-guest/jobs/api/...`)

### Endpoints & Response Format

| Endpoint | Purpose | Response Format | Auth Required |
|---|---|---|---|
| `https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search` | Paginated public job search cards | **Raw HTML fragment** (`<li>` job card elements — **not JSON**) | None (logged-out) |
| `https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{jobId}` | Single public job posting detail | **Raw HTML fragment** | None (logged-out) |

*Note:* Some scrapers (including variants of `JobSpy`) also query `/jobs/view/{jobId}` for job details instead of `jobs-guest/jobs/api/jobPosting/{jobId}`.

### Query Parameters (Search Endpoint)

Confirmed across developer docs/open-source scrapers (exact undocumented server-side validation rules are **unverified** live):

- `keywords` — search query string (e.g., `software engineer`)
- `location` — location text string (e.g., `San Francisco, CA`)
- `geoId` — LinkedIn numeric geography ID (e.g., `103644278` for US)
- `start` — pagination offset (`0`, `10`, `20`, … — see pagination note below)
- `f_TPR` — time-posted filter (e.g., `r86400` past 24h, `r604800` past week)
- `f_E` — experience level (e.g., `1` Internship, `2` Entry, `3` Associate, `4` Mid-Senior, etc.)
- `f_C` — company numeric ID filter
- `distance` — radius in miles
- *Unverified against guest endpoint directly:* workplace type (`f_WT`) and job type (`f_JT`) appear on standard LinkedIn search URLs, but acceptance/behavior on `jobs-guest` was not independently confirmed from primary code snippets in this pass.

### Extracted Fields

- **From search cards (`seeMoreJobPostings/search`):** Lightweight card data — job posting ID, title, company name, location, posting date, link to job posting (must parse HTML via BeautifulSoup/Cheerio).
- **From detail endpoint (`jobPosting/{jobId}`):**
  - Full HTML description (commonly under `.show-more-less-html` or description container).
  - Job criteria list (`.description__job-criteria-list li` — `<h3>` label + `<span>` value, typically Seniority level, Employment type, Job function, Industries).
  - Apply URL (anchor button or embedded `<code>` element, e.g., `code[id*=apply-url]` / `.apply-button`, depending on Easy Apply vs external ATS link).

### Pagination — Disputed Page Size (10 vs. 25) & Hard Cap

- **Disputed/unverified live:** Older tutorials and several scraper write-ups state `seeMoreJobPostings/search` returns **25** results per request (`start=0, 25, 50`), while multiple newer sources report the guest endpoint returns a maximum of **10** job cards per request (`start=0, 10, 20, 30, ...`), attributing "25" to legacy or logged-in desktop UI pagination (warning that incrementing by 25 skips items 10–24, 35–49, etc.). Because no live probe was run, **treat page size as runtime-variable / unverified**: parsers should increment `start` by the actual number of returned cards (or test live) rather than hardcoding 25.
- **Depth cap:** Multiple sources report pagination stops returning new/valid results around `start=1000` (unverified live; exact ceiling may vary by query/geo).

### Rate Limiting, Blocks & Stability

- **HTTP `429 Too Many Requests`:** Triggered aggressively on rapid or concurrent requests from a single IP, especially datacenter/cloud IPs. One source reports throttling after roughly ~10 paginated requests (~100 cards) from a single IP without delays; `speedyapply/JobSpy` issues note temporary `429` blocks sometimes clear after ~60 seconds if request velocity drops. Exact thresholds are **undocumented and volatile**.
- **HTTP `999` & `/authwall`:** LinkedIn also returns non-standard status code `999` (request denied) or redirects to `/authwall` / login pages, particularly on detail-page bursts. In `speedyapply/JobSpy` Issue `#458`, once LinkedIn begins blocking individual detail requests, remaining job fetches log warnings and return empty descriptions.
- **Stability:** Undocumented, unversioned internal HTML endpoint. CSS class names, response batch size, anti-bot fingerprints (note `JobSpy` added `curl_cffi` TLS impersonation), and availability can change without notice. `linkedin.com/robots.txt` explicitly disallows `/jobs-guest/` (see Section 5).

**Sources:**
- `speedyapply/JobSpy` repo & issues (e.g., Issue `#458`, `pyproject.toml`): `https://github.com/speedyapply/JobSpy`
- Guest endpoint parsing patterns: search-verified across `dev.to`, `linkedapi.io`, `devgenius.io`, `apify.com`, `linkedinscraperapi.com`, and GitHub scraper code (secondary developer docs — no official LinkedIn documentation exists for `jobs-guest`).

---

## 3. Notable Open-Source "Free LinkedIn API" Projects & Scrapers

Strictly classified by mechanism: **login-free HTTP** vs. **cookie/credential-based HTTP** vs. **headless browser automation**.

| Project | Language | Mechanism Bucket | Auth / Runtime Required | License | Maintenance Status | Known Breakage / Caveats |
|---|---|---|---|---|---|---|
| [`speedyapply/JobSpy`](https://github.com/speedyapply/JobSpy) (`python-jobspy` v1.5.0) | Python (`>=3.10`) | **Login-free HTTP** | None for LinkedIn (`requests` + `curl_cffi>=0.16.2` + `beautifulsoup4`; also supports `proxies=[]` and optional `mcp-jobspy` CLI) | MIT | **Active** (not archived; v1.5.0 in `pyproject.toml`) | HTTP `429`/`999` & `/authwall` on bursts/cloud IPs; empty descriptions when detail fetches are blocked (Issue `#458`). Requires proxies beyond small runs. Also scrapes Indeed, Glassdoor, ZipRecruiter, etc. |
| [`VishwaGauravIn/linkedin-jobs-api`](https://github.com/VishwaGauravIn/linkedin-jobs-api) | Node.js / npm | **Login-free HTTP** | None (queries `seeMoreJobPostings/search`, parses HTML) | Apache-2.0 | **Active / unarchived** (~337 GitHub stars; exact last-commit date unverified) | HTTP `429` on bursts/cloud IPs; brittle HTML selectors; README disclaimers warn LinkedIn layout changes break scraping anytime. |
| `tomquirk/linkedin-api` | Python | **Cookie / credential-based HTTP** (Voyager API `/voyager/api/...`) | Username/password or `li_at` + `JSESSIONID` cookies | MIT (historical PyPI metadata) | **Removed / unavailable** (no longer publicly accessible on GitHub per community reports; exact takedown date/reason **unverified**) | `ChallengeException`, CAPTCHAs, JS checkpoints, session invalidation, direct account-ban risk. |
| Voyager forks (e.g., `open-linkedin-api`, `nsandman/linkedin-api`, `eracle/linkedin-api` / `OpenOutreach`) | Python / JS | **Cookie / credential-based HTTP** (Voyager API) | `li_at` cookie / session tokens | Varies (not individually inspected) | **Fragmented** across community forks; exact commit/archive status per fork **unverified** | Same Voyager breakage, challenge loops, and high personal-account ban risk as `tomquirk/linkedin-api`. |
| [`spinlud/py-linkedin-jobs-scraper`](https://github.com/spinlud/py-linkedin-jobs-scraper) | Python | **Headless browser** | Local Google Chrome + **Patchright** (anti-detection Playwright fork). **Not anonymous:** Chrome `userDataDir` (recommended) or `LI_AT_COOKIE` / `LI_RM_COOKIE` + `LI_BCOOKIE` | MIT | **Active** (not archived; migrated to Patchright) | Heavy browser footprint; standalone `li_at` cookies expire and cannot be auto-renewed; cookie-only mode often challenged/refused on cloud/CI hosts. |
| [`spinlud/linkedin-jobs-scraper`](https://github.com/spinlud/linkedin-jobs-scraper) | TypeScript / Node.js | **Headless browser** | **Puppeteer** + local Chrome profile (`userDataDir`) or `li_at` cookie | MIT | **Active** (not archived) | Same cloud/CI cookie challenge limits and heavy browser runtime as the Python counterpart. |
| [`joeyism/linkedin_scraper`](https://github.com/joeyism/linkedin_scraper) (v3.0+) | Python | **Headless browser** | **Playwright** `async`/`await` (legacy v2.11.2 used Selenium); saved session cookie file (`browser.load_session("session.json")`) | Apache-2.0 (v3+; older versions reportedly referenced GPL) | **Active** (not archived; major v3 rewrite) | Requires pre-authenticated session state for full scraping; MFA/anti-bot prompts; frequent DOM breakage requiring PR updates. |

**Key observation:**
- **Only the Login-free HTTP bucket (`JobSpy`, `linkedin-jobs-api`)** satisfies "no LinkedIn passwords/cookies and no heavy browser automation." Even `JobSpy` has had to adopt `curl_cffi` (TLS-fingerprint impersonation) to stay viable against anti-bot filtering.
- Exact pagination step size inside `JobSpy`'s `jobspy/linkedin/__init__.py` (whether it currently increments by `10` or `25`) was **not** retrieved verbatim from source lines in this search pass — inspect source before relying on it.
- None of the notable open-source **cookie/Voyager** or **headless browser** projects are suitable for a credential-free, lightweight architecture.

---

## 4. Third-Party Freemium / Free-Tier Job Search APIs

Explicitly distinguishing **which APIs actually include LinkedIn listings** vs. general job aggregators that do not:

| API / Provider | Actually Includes LinkedIn Listings? | How It Sources LinkedIn Data | Free Tier / Quota | Commercial / ToS / Attribution | Reliability & Caveats |
|---|---|---|---|---|---|
| **[SerpApi](https://serpapi.com/pricing)** (`linkedin_jobs`, `linkedin_jobs_listing`, `google_jobs`) | **Yes — directly** (`linkedin_jobs` & `linkedin_jobs_listing` engines) and indirectly via `google_jobs` | Managed public scraping (no caller login/cookies; SerpApi handles proxies & CAPTCHAs) | **250 searches/mo** free (50 req/hr, no credit card; identical cached queries within 1 hr are free) | **U.S. Legal Shield (up to $2M) applies only to Production Plan and above** — *not* Free/Starter/Developer. Underlying data/PII still user's compliance responsibility. | High operational convenience; each search/detail request consumes 1 credit, so 250/mo is very small for polling + full descriptions. |
| **JSearch** by [OpenWeb Ninja](https://www.openwebninja.com/) (direct or RapidAPI) | **Indirectly only** (subset indexed by Google for Jobs) | Wraps **Google for Jobs**; returns `job_publisher: "LinkedIn"` when indexed + `job_apply_link` | **Basic: 200 req/mo** free (no credit card; 1,000 req/hr). Paid plans start ~USD 25/mo per secondary comparison (verify live). RapidAPI adds marketplace fee (~30% reported by secondary source). | RapidAPI / OpenWeb Ninja AUP. Preserves `job_publisher` and `job_apply_link` for outbound attribution; underlying job-description copyright stays with employers/publishers. | More legally insulated than direct LinkedIn scraping (reads Google for Jobs), but **incomplete/delayed** LinkedIn coverage compared to LinkedIn search itself. |
| **Fantastic.jobs** — `LinkedIn Job Search API` & `Active Jobs DB` (RapidAPI / Apify) | **Yes** (marketed as LinkedIn job search / multi-source dataset) | Aggregated/managed dataset (exact upstream ingestion for LinkedIn listings — guest HTTP vs. feeds — **unverified**) | **RapidAPI Basic: 25 req/mo** and hard cap **250 jobs/mo** (1,000 req/hr; each call costs 1 req + N job credits) | Subject to RapidAPI + Fantastic.jobs terms (exact attribution/redistribution text not retrieved — **verify before commercial use**). | Very tight free job cap (250 jobs/mo); up to 1,000 jobs/call on paid plans. |
| **Apify Store** cookie-free LinkedIn actors (e.g., `mibedk/linkedin-jobs-public-search`, `cheap_scraper/linkedin-job-scraper`) | **Yes — directly** | Public/no-cookie scraping actors (typically over LinkedIn public job pages / `jobs-guest`) | Pay-per-result actors (~USD 0.10–2.00 per 1,000 jobs reported); free Apify trial credits allow low-volume testing (verify exact current free-tier USD cap on `apify.com/pricing`). | Apify platform ToS + individual actor developer terms; does not indemnify against LinkedIn ToS claims. | Individual community actors vary widely in maintenance and can break or be delisted abruptly when LinkedIn changes HTML/blocks. |
| **[Monid](https://monid.ai/lp/free-linkedin-api)** (`monid.ai`) | **Yes — via third-party catalog** (free daily tier is **people/profiles only**, not jobs) | AI-agent tool router / prepaid gateway routing to third-party scrapers (Apify, Litescrape, Ploid, etc.) behind one key | Free daily tier (~30 people searches + 30 profile reads/day) for profiles; **jobs are metered pay-per-call/result** (`$1.00` free signup credit, `$5.00` Stripe top-up min, no subscription). | Not an official LinkedIn API or partner. Same compliance/GDPR and vendor-shutdown risk (*Proxycurl* precedent) as other scraping aggregators. | Single key, no LinkedIn login/cookies/browser required; exact current LinkedIn **jobs** endpoint pricing/schema requires inspecting Monid's catalog. |
| **[Adzuna API](https://developer.adzuna.com/)** *(contrast)* | **No reliable/dedicated LinkedIn source** | General web/ATS job aggregator; abstracts original source behind `redirect_url` | Free tier for testing/personal/evaluation; **commercial/gov/academic orgs capped at 14-day evaluation trial** | **Strict attribution:** every listing/data block must display **"Adzuna"** (logo spec e.g., 116×23 px) hyperlinked to local Adzuna domain. Ongoing commercial use needs a license. | Reliable general job-board API (good salary estimates), **not** a substitute for LinkedIn-specific listings. |
| **[Jooble API](https://jooble.org/api/about)** *(contrast)* | **No reliable/dedicated LinkedIn source** | General web-crawled job aggregator; may incidentally index public postings, no LinkedIn pipeline or rich metadata | **100 req/day per API key** (resets midnight UTC; **country-specific keys** — e.g., US key only returns US jobs) | Links route through Jooble; branding/attribution required under ToS. | Returns **truncated descriptions (snippets)** and unparsed free-text salary strings; unsuitable as a LinkedIn source. |

### Third-Party Vendor Extinction Risk: Proxycurl Shutdown (2025)

Any strategy relying on an unofficial third-party LinkedIn data API faces sudden vendor shutdown risk:
- In **`LinkedIn Corp. v. Nubela Pte. Ltd. et al.`** (N.D. Cal., No. `3:25-cv-00828`, filed **January 24, 2025**), LinkedIn sued Proxycurl's parent company over creating hundreds of thousands of fake accounts to scrape member profiles and resell them via API.
- On **July 4, 2025**, Proxycurl/Nubela published a shutdown notice (`nubela.co`) permanently closing the API, citing legal-defense cost asymmetry under the American Rule.
- In **July 2025**, LinkedIn announced a resolution with a **permanent injunction** barring unauthorized access and ordering deletion of LinkedIn data.
- *Scope note:* Proxycurl involved fake-account mass *profile* scraping (far more aggressive than login-free public *job* search), but demonstrates LinkedIn actively litigates against commercial third-party LinkedIn-data APIs.

---

## 5. Legal, Terms of Service, `robots.txt` & Account-Ban Risks

> *Not legal advice. Consult qualified counsel before any commercial, high-volume, or public redistribution deployment.*

### Primary LinkedIn Policy Texts

1. **LinkedIn User Agreement (`https://www.linkedin.com/legal/user-agreement`)**  
   *(Note: Exact effective date of the latest revision was not fetched directly from the live page; secondary summaries cite late 2024 / late 2025 updates.)*
   - **Applies to unregistered "Visitors" as well as Members:**
     > *"Registered users of our Services are 'Members' and unregistered users are 'Visitors'."*
   - **Section 8.2 ("Don'ts")** expressly prohibits members/users from:
     - **Scraping:** *"Develop, support or use software, devices, scripts, robots or any other means or processes (including crawlers, browser plugins and add-ons or any other technology) to scrape the Services or otherwise copy profiles and other data from the Services."*
     - **Fake accounts / misrepresentation:** creating false identities or using another's account.
     - **Bypassing limits / access controls:** overriding security features or exceeding use limits.
     - **Unauthorized automation & redistribution:** using bots to access the Services or disclosing/monetizing data without consent.

2. **LinkedIn `robots.txt` (`https://www.linkedin.com/robots.txt`)**
   - Header notice states automated access without express permission is prohibited (whitelist requests go to `whitelist-crawl@linkedin.com`; permitted crawling is subject to `http://www.linkedin.com/legal/crawling-terms`).
   - Explicitly blocks guest and job-search/API routes, including:
     - `Disallow: /jobs-guest/`
     - `Disallow: /jobs?runSearch*`
     - `Disallow: /jobs/view/externalApply/`
     - `Disallow: /api/jobPostings/jobs*`

### Relevant U.S. Case Law Context

- **`hiQ Labs, Inc. v. LinkedIn Corp.`** (`31 F.4th 1180` (9th Cir. 2022); N.D. Cal. No. `17-cv-03301-EMC`):
  - **CFAA (federal anti-hacking law):** The Ninth Circuit held twice (2019; April 2022 after *Van Buren v. United States*) that scraping **publicly accessible, non-password-gated** data likely does *not* violate the CFAA's "without authorization" clause.
  - **Contract law turned the case:** In **November 2022**, the district court granted LinkedIn summary judgment for **breach of contract** (hiQ had accounts and used automated bots/fake profiles). In **December 2022**, a **Consent Judgment** entered a **USD 500,000 judgment**, permanent injunction, and deletion of scraped data and code. (As part of that private settlement, hiQ stipulated to CFAA liability as to itself without overturning the Ninth Circuit precedent.)
- **`Meta Platforms, Inc. v. Bright Data Ltd.`** (N.D. Cal., January 23, 2024, Judge Edward Chen):
  - Held **Meta's** Terms of Service bound logged-in users, not logged-off scraping of publicly available data.
  - **Crucial caveat for LinkedIn:** This does **not** automatically insulate logged-out LinkedIn scraping, because LinkedIn's User Agreement explicitly defines and purports to bind unregistered **"Visitors"** (whether a given scraper assented via browsewrap/notice is fact-specific).
- **`LinkedIn Corp. v. Nubela Pte. Ltd.` (Proxycurl)** (N.D. Cal., No. `3:25-cv-00828`, Jan–July 2025):
  - Confirms LinkedIn actively enforces Section 8.2 against unauthorized data-API businesses (permanent shutdown + injunction).

### Risk Matrix by Access Category

| Approach | LinkedIn Account-Ban Risk | Credential / Secret Exposure Risk | Technical Breakage / Rate-Limit Risk | ToS / `robots.txt` / Legal Risk |
|---|---|---|---|---|
| **Official Talent Solutions API** | None | Low (OAuth 2.0) | Low | Compliant (but **unavailable** for job search) |
| **Login-free HTTP (`jobs-guest` / `JobSpy` / `linkedin-jobs-api`)** | **None** (no account used) | **None** | **High** (`429`, `999`, `/authwall`, unversioned HTML, 10-vs-25 drift) | **Moderate–High** — explicitly disallowed by `robots.txt` (`/jobs-guest/`) & Section 8.2; CFAA risk low for public pages under *hiQ* (9th Cir.), but civil breach-of-contract / cease-and-desist risk remains (especially if scaled, commercialized, or operated by a LinkedIn Member with notice). |
| **Cookie / Voyager HTTP (`li_at`, `tomquirk/linkedin-api` forks)** | **Very High** (suspension / permanent ban) | **Very High** (long-lived session cookie / password stored) | **Very High** (`ChallengeException`, repo takedowns, checkpoints) | **Very High** — clear contractual breach under authenticated account + fake-account/circumvention exposure. |
| **Headless browser w/ session (`spinlud/*`, `joeyism/*`)** | **High** (detection despite Patchright/Playwright) | **High** (persistent Chrome profile / cookies) | **High** (heavy RAM/CPU, DOM churn, cookie expiry, CI blocks) | **Very High** — authenticated automation directly violates Section 8.2. |
| **3rd-party direct scraper API (SerpApi `linkedin_jobs`, Fantastic.jobs, Apify)** | **None** for caller | Low (API key only) | **Moderate** (upstream breakage absorbed by vendor, **shutdown risk** like Proxycurl) | **Low–Moderate** for caller personal use; commercial redistribution still faces downstream ToS/copyright risk. SerpApi Legal Shield excluded on Free tier. |
| **3rd-party Google-for-Jobs wrapper (JSearch)** | **None** for caller | Low (API key only) | **Low–Moderate** (depends on Google for Jobs indexing) | **Lowest unofficial option** (does not scrape LinkedIn directly; note Google ToS & employer copyright for redistributed descriptions). |

---

## 6. Unverified Items Requiring Live Verification (If Adopted)

1. Exact current batch size returned by `seeMoreJobPostings/search` (**10** vs. **25**) and exact pagination increment in `speedyapply/JobSpy` v1.5.0 source (`jobspy/linkedin/__init__.py`).
2. Whether `f_WT` / `f_JT` filters are honored by `jobs-guest/jobs/api/seeMoreJobPostings/search`.
3. Exact effective date and verbatim text of the current revision of `https://www.linkedin.com/legal/user-agreement` and `https://www.linkedin.com/legal/crawling-terms`.
4. Exact current free-tier credit allowance on `apify.com/pricing`, paid pricing for JSearch direct vs. RapidAPI, and Fantastic.jobs' exact upstream LinkedIn sourcing and attribution terms.
5. Current commit activity / archive status of `tomquirk/linkedin-api` forks (`open-linkedin-api`, `nsandman/linkedin-api`, etc.) — irrelevant unless cookie/Voyager auth were considered (not recommended).

---

## Primary Sources Cited

- **LinkedIn Talent Solutions API (Microsoft Learn):** `https://learn.microsoft.com/en-us/linkedin/talent/` (Job Posting API, `simpleJobPostings:batchCreate`, Partner Request Form) and `https://learn.microsoft.com/en-us/linkedin/shared/` (Open Permissions).
- **LinkedIn User Agreement:** `https://www.linkedin.com/legal/user-agreement` (Section 1 "Visitors" / Members definition, Section 8.2 "Don'ts").
- **LinkedIn `robots.txt`:** `https://www.linkedin.com/robots.txt` (automated access notice, `Disallow: /jobs-guest/`, `/jobs?runSearch*`, `/api/jobPostings/jobs*`, `/jobs/view/externalApply/`).
- **GitHub repositories:**
  - `https://github.com/speedyapply/JobSpy` (`pyproject.toml` v1.5.0, MIT, `curl_cffi`, Issue `#458`)
  - `https://github.com/VishwaGauravIn/linkedin-jobs-api` (Apache-2.0)
  - `https://github.com/spinlud/py-linkedin-jobs-scraper` (MIT, Patchright + Chrome profile / `LI_AT_COOKIE`)
  - `https://github.com/spinlud/linkedin-jobs-scraper` (MIT, Puppeteer)
  - `https://github.com/joeyism/linkedin_scraper` (Apache-2.0 v3+, Playwright)
- **Third-party API docs & pricing:**
  - SerpApi: `https://serpapi.com/pricing`, `https://serpapi.com/linkedin-jobs-api`, `https://serpapi.com/legal-shield`, `https://serpapi.com/google-jobs-api`
  - OpenWeb Ninja / JSearch: `https://www.openwebninja.com/` (RapidAPI JSearch Basic tier)
  - Fantastic.jobs (RapidAPI): `LinkedIn Job Search API` & `Active Jobs DB` listings
  - Apify Store: `mibedk/linkedin-jobs-public-search`, `cheap_scraper/linkedin-job-scraper`
  - Adzuna Developer Docs & Terms: `https://developer.adzuna.com/`
  - Jooble API Docs: `https://jooble.org/api/about`
- **Court cases / primary announcements:**
  - *hiQ Labs, Inc. v. LinkedIn Corp.*, `31 F.4th 1180` (9th Cir. 2022); N.D. Cal. No. `17-cv-03301-EMC` (Nov 2022 summary judgment; Dec 2022 Consent Judgment).
  - *Meta Platforms, Inc. v. Bright Data Ltd.* (N.D. Cal., Jan 23, 2024, Judge Edward Chen).
  - *LinkedIn Corp. v. Nubela Pte. Ltd. et al.* (Proxycurl), N.D. Cal. No. `3:25-cv-00828` (filed Jan 24, 2025); Nubela shutdown notice (`nubela.co`, July 4, 2025); LinkedIn resolution announcement (July 2025).
