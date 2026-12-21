# Research LinkedIn job access and free API options

Type: research
Status: resolved

## Question

What LinkedIn job-search access options exist — specifically comparing official APIs, login-free public/guest endpoints, and widely-cited "free LinkedIn API" open-source projects or third-party freemium APIs — and which (if any) work reliably without storing LinkedIn passwords/cookies or running heavy browser automation?

Investigate against primary sources (official LinkedIn docs, `robots.txt` / User Agreement, GitHub source repos of notable libraries such as `python-jobspy` or similar, and third-party API docs):

1. Official LinkedIn Jobs API availability and eligibility constraints.
2. Login-free guest job-search endpoints (e.g., `jobs-guest/jobs/api/...` patterns): what they return, pagination, fields, rate limiting (429), and stability over time.
3. Notable open-source "free LinkedIn API" projects/scrapers: classify each as login-free HTTP vs cookie/credential-based vs headless browser, noting maintenance status and known breakage.
4. Third-party freemium/free-tier job search APIs that include LinkedIn listings (e.g., RapidAPI/JSearch or aggregators): free quotas, TOS/licensing, attribution, and reliability.
5. Legal/ToS and account-ban risk comparison for each category.

Save findings with primary-source citations to `.scratch/agents-sources-scheduler/research/linkedin-access.md`.

## Answer

LinkedIn offers **no public or self-serve Job Search API** — the official Talent Solutions Job Posting API (`POST /rest/simpleJobPostings:batchCreate`) is outbound-only and restricted to vetted partners. No unofficial approach is both credential-free and officially sanctioned/stable:

- **Login-free guest HTTP (`jobs-guest/jobs/api/seeMoreJobPostings/search` & `jobPosting/{id}`)** is the only direct open-source pattern requiring no LinkedIn passwords/cookies or browser automation (used by `speedyapply/JobSpy` v1.5.0 [MIT] and `VishwaGauravIn/linkedin-jobs-api` [Apache-2.0]). It returns raw HTML (not JSON), has a disputed 10-vs-25 page size and ~1,000-offset ceiling (unverified live), hits `429`/`999`/`/authwall` aggressively on bursts/cloud IPs, and is explicitly disallowed by `robots.txt` (`Disallow: /jobs-guest/`) and User Agreement Section 8.2.
- **Cookie/Voyager wrappers** (`tomquirk/linkedin-api`, now removed/private on GitHub, and its forks) and **headless browsers** (`spinlud/*` via Patchright/Puppeteer, `joeyism/linkedin_scraper` v3+ via Playwright) require authenticated sessions (`li_at` cookies or Chrome profiles) and carry **high account-ban and credential-exposure risk** plus heavy maintenance/runtime cost.
- **Third-party freemium APIs** avoid caller LinkedIn credentials but have tight free quotas and vendor-shutdown risk (e.g., Proxycurl shut down permanently in July 2025 after *LinkedIn v. Nubela*): **SerpApi** `linkedin_jobs` (250 searches/mo free; Legal Shield only on Production+), **JSearch** via OpenWeb Ninja/RapidAPI (200 req/mo free; *indirectly* via Google for Jobs — lowest unofficial ToS exposure, partial coverage), and **Fantastic.jobs** on RapidAPI (25 req/mo, 250 jobs/mo free). **Adzuna** (14-day commercial trial, strict attribution) and **Jooble** (100 req/day/country, snippets only) do **not** provide reliable LinkedIn feeds.
- **Legal/ToS risk:** LinkedIn's User Agreement binds unregistered "Visitors" as well as Members (unlike Meta's pre-2024 ToS in *Meta v. Bright Data*), and Section 8.2 prohibits scraping; *hiQ v. LinkedIn* (31 F.4th 1180) limits CFAA liability for public pages but ended in a Dec 2022 USD 500,000 Consent Judgment for breach of contract.

**Recommendation:** Never store LinkedIn passwords/cookies or run headless browsers. Treat LinkedIn as an optional, rate-limited best-effort source (preferring JSearch/Google for Jobs or tight low-volume SerpApi free tier if avoiding direct `jobs-guest` requests), not a primary dependency.

Full report with primary-source citations and unverified-item flags: [linkedin-access.md](../research/linkedin-access.md).
