# Wuzzuf (`wuzzuf.net`) Public Job Access Research

**Ticket:** [`../issues/02-research-wuzzuf-access.md`](../issues/02-research-wuzzuf-access.md)  
**Research context:** Offline sandbox (external facts gathered via web search across primary/public sources; **no live HTTP requests were made to `wuzzuf.net`**).  
**Evidence labels used below:**
- **Verified (source/directory):** Backed directly by an indexed code repository, official domain/listing metadata, or API directory record.
- **Reported (third-party scraper docs):** Cited by public scraper/actor documentation (e.g., Apify actors, wrappers) — useful leads, not first-party guarantees.
- **Unverified (needs live probe):** Must be checked outside this sandbox with a plain HTTP request or browser DevTools before implementation.

---

## Executive Summary

- **No official public API exists.** Wuzzuf (operated by BasharSoft) publishes no public developer API, OpenAPI spec, or developer portal (**Verified**: `apis.io` Wuzzuf profile).
- **Three plain-HTTP candidate surfaces exist** (none requiring user credentials or Playwright/Selenium), in order of what to probe first:
  1. **RSS/XML feed:** `GET https://wuzzuf.net/feeds/all-jobs.xml` (**Reported** by Apify actor docs, with conflicting secondary claims — **needs live probe**).
  2. **Undocumented internal JSON:API-style REST endpoints:** `POST https://wuzzuf.net/api/search/job` + `GET https://wuzzuf.net/api/job?filter[other][ids]=<id1>,<id2>` (**Verified** in open-source client code [`Aly-Reda/Wuzzuf-Jobs-Scraper`](https://github.com/Aly-Reda/Wuzzuf-Jobs-Scraper) — **current unauthenticated status and payload schema need live probe**).
  3. **Job detail structured data:** `GET https://wuzzuf.net/jobs/p/<slug>` parsing `<script type="application/ld+json">` (`@type: "JobPosting"`) (**Reported** by Apify actor docs — **needs live probe**).
- **Anti-bot & compliance are the main risks.** Multiple Apify Wuzzuf scrapers configure residential/unblocker proxies to handle Cloudflare/browser challenges and `403` blocks, and Apify docs report `robots.txt` disallows `/search/jobs/`. Verbatim contents of `https://wuzzuf.net/robots.txt` and `https://wuzzuf.net/user_agreement` could **not** be fetched from inside the offline sandbox and **must be reviewed before enabling scheduled fetching**.
- **Avoid HTML card scraping on `/search/jobs/`.** Frontend uses React with Emotion CSS-in-JS hashed class names (`css-1gatmva`, `css-m604qf`, etc.), which break on rebuilds, and `/search/jobs/` is reported disallowed in `robots.txt`.

---

## 1. Access Surfaces (API, RSS/Sitemap, Internal JSON, SSR / LD+JSON)

| Surface | URL / Pattern | Status | Notes & Evidence |
| --- | --- | --- | --- |
| **Official Developer API** | None found | **Verified: absent** | `apis.io` Wuzzuf profile indexes Wuzzuf (BasharSoft) with no public API, docs, or OpenAPI definitions. |
| **RSS / XML Feed** | `GET https://wuzzuf.net/feeds/all-jobs.xml` | **Reported / conflicting — needs live probe** | Referenced in Apify actor docs (`mlg14/wuzzuf-scraper` and sibling Apify Wuzzuf scraper docs) as a feed of recent public jobs. No GitHub repo or first-party page confirmed current availability, item cap, or freshness. |
| **Sitemaps** | Unknown (`robots.txt` `Sitemap:` line) | **Unverified — needs live probe** | No specific sitemap URL was confirmed in indexed results. Check `https://wuzzuf.net/robots.txt` for `Sitemap:` entries. |
| **Internal Search API** | `POST https://wuzzuf.net/api/search/job` | **Verified in older OSS code — needs live probe** | Found in [`Aly-Reda/Wuzzuf-Jobs-Scraper`](https://github.com/Aly-Reda/Wuzzuf-Jobs-Scraper). Accepts `content-type: application/json;charset=UTF-8` JSON body; returns JSON:API-like structure (`attributes`, `relationships`). |
| **Internal Batch Job Detail API** | `GET https://wuzzuf.net/api/job?filter[other][ids]=<id1>,<id2>` | **Verified in older OSS code — needs live probe** | Found in [`Aly-Reda/Wuzzuf-Jobs-Scraper`](https://github.com/Aly-Reda/Wuzzuf-Jobs-Scraper). Comma-separated job IDs fetched in bulk; returns JSON containing `salary`, `postedAt`, `hideSalary`, `attributes`, `relationships`. |
| **GraphQL / Algolia** | None found | **Unverified (no evidence)** | No public repo or doc confirmed a Wuzzuf GraphQL or Algolia endpoint. |
| **Job Detail HTML + LD+JSON** | `GET https://wuzzuf.net/jobs/p/<slug>` | **Reported — needs live probe** | Apify `jobscrawler/wuzzuf-jobs-scraper` docs state it checks JSON-LD / inline JSON first before DOM fallback. Standard `<script type="application/ld+json">` (`@type: "JobPosting"`) markup is expected but unverified live. |
| **SSR Hydration State (`__NEXT_DATA__` / `initialStoreState`)** | On `/search/jobs/` or `/jobs/p/<slug>` | **Unverified (no evidence)** | No primary repo or doc confirmed Next.js `__NEXT_DATA__` or `Wuzzuf.initialStoreState` on current pages. |
| **Search HTML DOM** | `GET https://wuzzuf.net/search/jobs/?q=...` | **Verified pattern, discouraged** | React + Emotion CSS-in-JS hashes (`div.css-1gatmva`, `h2.css-m604qf`, `a.css-17s97ql`) documented across GitHub repos (`NadaHaimn/Wuzzuf-web-scraping`, `miraehab/Web-Scrape-Data-From-Wuzzuf`) and StackOverflow. Brittle + reported disallowed by `robots.txt`. |

### Evidence Snippet: Internal API Requests (from [`Aly-Reda/Wuzzuf-Jobs-Scraper`](https://github.com/Aly-Reda/Wuzzuf-Jobs-Scraper))

Search endpoint:
```python
wuzzuf_search_api = "https://wuzzuf.net/api/search/job"
headers = {"content-type": "application/json;charset=UTF-8"}
data = json.dumps({
    "startIndex": 0,
    "pageSize": 10000,
    "longitude": "0",
    "latitude": "0",
    "q": job,
})
response = requests.post(wuzzuf_search_api, headers=headers, data=data)
results = response.json()
```

Batch job detail endpoint:
```python
wuzzuf_job_api = "https://wuzzuf.net/api/job?filter[other][ids]=" + ",".join(job_ids)
job_details_json = requests.get(wuzzuf_job_api).json()
```

> **Note:** Both snippets come from a community scraper whose code predates recent anti-bot reports (example `postedAt` timestamp in that repo is `"07/15/2021 12:15:47"`). Treat the endpoint paths and field shapes as strong primary-code leads that **must be live-probed** for 2026 availability, HTTP status codes, auth/cookie checks, and schema drift.

---

## 2. Query Parameters, Filtering, Pagination & Max Results

### Web Search URL (`https://wuzzuf.net/search/jobs/`)

Reported across Apify actor docs, `meka.im`, and `api.sh`:

| Parameter | Example | Evidence | Notes |
| --- | --- | --- | --- |
| `q` | `q=fullstack`, `q=python` | **Reported** (Apify, `meka.im`, `api.sh`, GitHub) | Keyword query; omitting reportedly returns all active jobs newest-first. |
| `filters[country][0]` | `filters[country][0]=Egypt` | **Reported** (Apify) | Nested array notation; multiple values increment index (`[0]`, `[1]`, ...). |
| `filters[city][0]` | `filters[city][0]=Cairo` | **Reported** (Apify) | City-level location filter. |
| `filters[post_date][0]` | `filters[post_date][0]=within_24_hours` | **Reported** (Apify) | Recency filter. Exact enum strings for week/month (`within_week`, etc.) are **unverified — check live UI**. |
| Workplace (remote/hybrid/on-site) | `on_site`, `hybrid`, `remote` | **Reported** (`api.sh`, `meka.im` wrapper enums) | Exact `wuzzuf.net` URL parameter key (e.g., `filters[workplace][0]` vs other key) is **unverified — check live UI**. |
| `start` | `start=0`, `start=1` | **Reported** (GitHub, Apify, Kaggle/Medium) | **Verify live:** page size is ~15 jobs/page, and community scripts variously treat `start` as 0-based page index (`0, 1, 2...`). Confirm whether live site expects page index or item offset (`0, 15, 30...`). |

Example filtered URL (per Apify docs):
```text
https://wuzzuf.net/search/jobs?q=fullstack&filters[country][0]=Egypt&filters[post_date][0]=within_24_hours
```

### Internal Search API (`POST https://wuzzuf.net/api/search/job`)

- **Verified keys (from `Aly-Reda/Wuzzuf-Jobs-Scraper`):**
  - `startIndex` (integer offset, e.g., `0`)
  - `pageSize` (integer; repo passed `10000`, current server-side max clamp is **unverified**)
  - `longitude` (`"0"` string)
  - `latitude` (`"0"` string)
  - `q` (keyword string)
- **Unverified keys (need DevTools Network inspection):**
  - Exact filter keys inside the POST body for country/Egypt, city, remote/workplace, `post_date`, and sort order.
  - Exact response envelope (`meta` / total count, `data`, `included`, pagination caps).

### Page Size & Maximum Result Behavior

- **Page size:** **15 jobs per page** on standard web search results (**Reported**: Apify docs, `api.sh`).
- **Max results / deep pagination cap:** No official Wuzzuf limit is documented. Deep pagination ceilings (e.g., ~1,000–1,500 results per query) are **unverified specifically for Wuzzuf**. For an incremental scheduler polling newest listings or `within_24_hours`, stopping at the last-seen watermark/ID avoids deep pagination; if backfilling larger sets, partition queries by city, category, or `post_date`.

---

## 3. Fields Available: Listings vs Detail Pages vs RSS

### Stable Job ID & Canonical URL

- **Canonical job URL:** `https://wuzzuf.net/jobs/p/<slug>` (**Verified** across GitHub repos, Apify, `meka.im`).
  - Slug begins with an alphanumeric token followed by title/company text (e.g., `chyztn0gmolu-rd-engineer-...` or `eLLqvyzdWzSg-...`).
  - Because the trailing title/company portion of the slug is SEO text, deduplicate on the **internal UUID** (e.g., `cc975ad5-140d-4d94...`, **Reported** by Apify docs) or the **short key prefix before the first `-`** if parsing URLs/RSS only.

### Field Comparison by Surface

| Field | Search Listing / HTML | Internal Batch API (`/api/job`) | Job Detail Page (`/jobs/p/<slug>`, LD+JSON + HTML) | RSS Feed (`/feeds/all-jobs.xml`, if live) |
| --- | --- | --- | --- | --- |
| **Stable job ID** | Link slug prefix (`<slug>`) | Likely UUID / `id` (**Unverified exact key**) | UUID in inline JSON / URL slug prefix (**Reported**) | Direct job URL / slug prefix (**Reported**) |
| **Canonical URL** | Yes (`/jobs/p/<slug>`) | Constructed from slug/ID (**Unverified**) | Yes | Yes (**Reported**) |
| **Title** | Yes | Yes (`attributes`) | Yes (some actors report bilingual EN/AR) | Yes (**Reported**) |
| **Company** | Name + profile link | `relationships` / company object (**Unverified shape**) | Name, profile URL (`/jobs/careers/...`), logo, industry, verification (**Reported**) | Employer name (**Reported**) |
| **Location** | City / area / country text | Structured / nested location (**Unverified shape**) | City, area, country | Location area (**Reported**) |
| **Salary** | Usually not shown on cards | Structured object: `{ min, max, currency, period, additionalDetails, isPaid }` + `hideSalary` (**Verified** in `Aly-Reda/Wuzzuf-Jobs-Scraper`) | Range in EGP/SAR when `hideSalary` is false; often hidden/`null` (**Reported**) | Not reported |
| **Posted timestamp** | Relative text on cards (e.g., "2 days ago") | `postedAt` timestamp (example `"07/15/2021 12:15:47"` in `Aly-Reda/Wuzzuf-Jobs-Scraper`; **verify live format**) | Publication date + expiration date (**Reported**) | Publication date (**Reported**) |
| **Description / Requirements** | Snippet/summary + skills/experience | Full description & requirements (**Verified** field presence in GitHub repos) | Full description & requirements (HTML/text) | High-level description & requirements (**Reported**) |
| **Extra metadata** | Work type, career level, experience years | Workplace mode, work types, skills, computed fields (**Verified/Reported**) | Workplace mode (on-site/hybrid/remote), career level, experience years, skills, applicant count & views (**Reported**: `thirdwatch/wuzzuf-jobs-scraper`) | Career level, work type (**Reported**) |

Example `salary` object documented in `Aly-Reda/Wuzzuf-Jobs-Scraper`:
```json
{
  "salary": {
    "min": null,
    "max": null,
    "currency": null,
    "period": null,
    "additionalDetails": null,
    "isPaid": true
  },
  "hideSalary": true
}
```

---

## 4. Anti-Bot Protections, Rate Limits, Headers/Cookies & Instability Risks

- **Cloudflare / WAF challenges (**Reported**):**
  - Apify Wuzzuf scraper docs (`mlg14/wuzzuf-scraper`, `jobscrawler/wuzzuf-jobs-scraper`, and related actors) state Wuzzuf uses anti-bot/browser-challenge protections (Cloudflare) and recommend Apify Proxy (`RESIDENTIAL` or `UNBLOCKER` groups) to handle blocks and rate limits.
  - Plain HTTP clients (`requests`, datacenter IPs) commonly report `403 Forbidden` or challenge pages against Cloudflare-protected sites when TLS fingerprints or IP reputation trip bot rules.
  - **Unverified live:** Whether `wuzzuf.net` currently enforces Cloudflare challenges on `/feeds/all-jobs.xml`, `/api/search/job`, `/api/job`, and `/jobs/p/<slug>` equally — and whether behavior differs from a local residential IP vs datacenter/CI IP — must be probed outside this sandbox.
- **Policy constraint (no bypass):** Job Scraper must **not** solve or bypass CAPTCHAs, Turnstile challenges, or anti-bot gates automatically. If plain HTTP receives a `403` / JS challenge / CAPTCHA, the adapter should report blocked status cleanly rather than escalating into stealth browsers or challenge solvers.
- **Headers & cookies:**
  - `Aly-Reda/Wuzzuf-Jobs-Scraper` only sent `content-type: application/json;charset=UTF-8` (older snapshot).
  - Later community guidance notes standard browser headers (`Accept: application/json`, `User-Agent`, `Referer: https://wuzzuf.net/`).
  - **Unverified live:** Whether anonymous cookies, CSRF tokens, or Cloudflare cookies (`__cf_bm`, `cf_clearance`) are required on `/api/search/job` or `/api/job`.
- **Rate limits:** No official rate limit is published (no public API). Keep polling conservative (e.g., low frequency scheduled runs, sequential requests with polite jitter, conditional stop at watermark) to avoid triggering WAF limits.
- **Instability risks:**
  1. **Internal API drift:** `/api/search/job` and `/api/job` are undocumented and can change schema, method, pagination clamp, or auth rules without notice.
  2. **Emotion CSS-in-JS churn:** Card class hashes (`css-1gatmva`, `css-m604qf`, `css-17s97ql`) change across frontend deployments.
  3. **Endpoint mismatch by IP type:** Works-on-laptop (residential IP) does not guarantee works-on-VPS/CI (datacenter IP).
  4. **Hidden salaries:** `hideSalary: true` / `null` min-max is common, so downstream scoring/filtering must treat salary as optional.

---

## 5. Terms of Service & `robots.txt`

- **Operator:** **BasharSoft** (`https://basharsoft.com`; also operates Forasna, Recruitera, iCareer). App Store contact emails listed for WUZZUF: `contact@wuzzuf.com`, `tech@basharsoft.com`.
- **`robots.txt` (`https://wuzzuf.net/robots.txt`):**
  - **Reported** (Apify actor docs): disallows automated access to `/search/jobs/` (dynamic search-result query paths) while allowing category/browse pages.
  - **Unverified verbatim:** Exact directives for `/api/`, `/feeds/`, `/jobs/p/`, `Crawl-delay`, `User-agent`, and `Sitemap:` were **not retrieved** in this offline sandbox. Fetch `https://wuzzuf.net/robots.txt` directly before coding the fetcher.
- **User Agreement / Terms of Use & Privacy:**
  - **Verified URL** (via WUZZUF's Apple App Store listing): `https://wuzzuf.net/user_agreement`
  - **Verified parent privacy framework:** BasharSoft Privacy Policy at `https://basharsoft.com` (search summary notes alignment with Egypt's Personal Data Protection Law).
  - **Unverified verbatim clauses:** Exact anti-scraping/crawler/automated-access wording in `https://wuzzuf.net/user_agreement` was **not retrieved** in this offline sandbox. Review directly before deploying automated polling or storing/redistributing listings (avoid harvesting personal/recruiter contact data).

---

## 6. Recommended Collection Strategy (Pending Live Probe)

Prefer the lightest, most compliant plain-HTTP path that actually passes a live check without bypassing anti-bot controls:

1. **First choice to test:** `GET https://wuzzuf.net/feeds/all-jobs.xml` — lowest request volume, no query-param scraping, but verify it still returns HTTP 200, recent items, and enough fields (and check `robots.txt`).
2. **Second choice to test:** `POST https://wuzzuf.net/api/search/job` (newest/filtered slice, small `pageSize`, stop at watermark) + `GET https://wuzzuf.net/api/job?filter[other][ids]=...` — best structured fields (`postedAt`, `salary`, UUID/ID, full description) if allowed by `robots.txt` and `user_agreement` and reachable via plain HTTP without challenges.
3. **Detail enrichment / fallback:** `GET https://wuzzuf.net/jobs/p/<slug>` parsing `application/ld+json` (`JobPosting`) — much more stable than Emotion CSS class selectors.
4. **Do not rely on:** Parsing `/search/jobs/` HTML with Emotion class hashes (brittle and reported disallowed in `robots.txt`), stored user credentials, or Playwright/CAPTCHA bypasses.
5. **Fallback if plain HTTP is blocked (403 / Cloudflare challenge):** Surface the block cleanly to the user/scheduler and rely on alternative sources, manual link import, or authorized partnership/data feed rather than attempting challenge bypass.

### Live Probe Checklist (Run Outside Sandbox)

1. `GET https://wuzzuf.net/robots.txt` — record verbatim `Disallow:` rules (`/search/jobs/`, `/api/`, `/feeds/`, `/jobs/p/`), `Crawl-delay`, and `Sitemap:` URLs.
2. Read `https://wuzzuf.net/user_agreement` — verify exact clauses on automated access, crawling, caching, and non-commercial/personal use.
3. `GET https://wuzzuf.net/feeds/all-jobs.xml` — confirm HTTP status, Content-Type, item count, fields, and newest `pubDate` (and whether any Cloudflare header/challenge appears).
4. `POST https://wuzzuf.net/api/search/job` with `{"startIndex":0,"pageSize":15,"longitude":"0","latitude":"0","q":"software"}` — confirm HTTP status, required headers/cookies, server-side `pageSize` max, response envelope (`data`/`meta`/`included`), and actual `postedAt` format.
5. Inspect `wuzzuf.net/search/jobs` in browser DevTools Network tab — capture exact `filters` keys for **Egypt**, **Remote/Hybrid**, **post_date** (24h / week), and **sort by newest** (and verify whether web `start=` is page index or offset).
6. `GET https://wuzzuf.net/api/job?filter[other][ids]=<id>` — verify whether batch detail lookup still works unauthenticated and confirm exact `id`, `slug`, `salary`, `hideSalary`, `postedAt`, and `description`/`requirements` fields.
7. `GET https://wuzzuf.net/jobs/p/<slug>` — verify whether `<script type="application/ld+json">` contains `@type: "JobPosting"` and compare fields against `/api/job`.
8. Test steps 3, 4, 6, 7 from both a local residential IP and the intended runtime host IP (if hosted/CI) to detect datacenter-IP Cloudflare blocking early.

---

## Primary & Secondary Sources Cited

- **API directory (primary absence check):** `apis.io` — Wuzzuf network profile (confirms BasharSoft operates Wuzzuf and no public developer API / OpenAPI definition is published).
- **Open-source client code (primary endpoint & field evidence):**
  - [`https://github.com/Aly-Reda/Wuzzuf-Jobs-Scraper`](https://github.com/Aly-Reda/Wuzzuf-Jobs-Scraper) — Python client using `POST https://wuzzuf.net/api/search/job` and `GET https://wuzzuf.net/api/job?filter[other][ids]=...`, documenting `startIndex`/`pageSize`/`longitude`/`latitude`/`q`, `postedAt`, `salary` object, `hideSalary`, `attributes`, `relationships`.
  - [`https://github.com/miraehab/Web-Scrape-Data-From-Wuzzuf`](https://github.com/miraehab/Web-Scrape-Data-From-Wuzzuf) — HTML job posting layout (`wuzzuf.net/jobs/p/...`).
  - [`https://github.com/NadaHaimn/Wuzzuf-web-scraping`](https://github.com/NadaHaimn/Wuzzuf-web-scraping) — `requests` + BeautifulSoup HTML scraping fields.
- **Official domain & legal entry points:**
  - `https://wuzzuf.net`
  - `https://wuzzuf.net/robots.txt` (path verified; verbatim contents pending live fetch)
  - `https://wuzzuf.net/user_agreement` (referenced by WUZZUF's Apple App Store listing; verbatim text pending live review)
  - `https://basharsoft.com` (parent company & privacy framework)
  - Support contacts listed in WUZZUF's Google Play listing: `contact@wuzzuf.com`, `tech@basharsoft.com`
- **Third-party scraper documentation (leads requiring live probe):**
  - `apify.com` actors: `mlg14/wuzzuf-scraper` (cites `https://wuzzuf.net/feeds/all-jobs.xml` and RSS fields), `jobscrawler/wuzzuf-jobs-scraper` (cites JSON-LD/JSON-first extraction and proxy requirements), `thirdwatch/wuzzuf-jobs-scraper` (cites bilingual titles, salary ranges, applicant/view counts), and sibling Apify Wuzzuf docs (cite `robots.txt` `/search/jobs/` disallow, `filters[country][0]`, `filters[city][0]`, `filters[post_date][0]=within_24_hours`, 15 jobs/page, Cloudflare/residential proxy requirement).
  - `meka.im` — Wuzzuf Jobs Scraper / API Playground (cites `/jobs/p/<slug>` example, UUID/slug structure, workplace modes).
  - `api.sh` — Wuzzuf job search API wrapper (cites 15 jobs/page, `on_site`/`hybrid`/`remote` modes).
  - StackOverflow threads referenced in search results documenting Wuzzuf's Emotion CSS-in-JS selectors (`div.css-1gatmva`, `h2.css-m604qf`).

---

## Live Probe Results (2026-12-21, Plain HTTP, No Proxy/Browser)

Tested read-only from a residential IP outside the offline sandbox:

| Step | Endpoint | Result | Finding |
| --- | --- | --- | --- |
| 1 | `GET /robots.txt` | **HTTP 200** (`5,933` B) | Does **not** disallow `/api/`, `/sitemap-job-1.xml`, `/feeds/`, or `/jobs/p/`. Disallows `/*?q=`, `/*?filters`, `/*&filters`, `/cgi-bin/`, `/login?`, `/iframe/`, and AI-training crawlers (`GPTBot`, `ClaudeBot`, etc.) + `Scrapy`/`Wget`. Explicitly declares **`Content-Signal: search=yes,ai-input=yes,ai-train=no,use=reference`**. Lists `Sitemap: https://wuzzuf.net/sitemap.xml`. |
| 2 | `GET /user_agreement` | **HTTP 200** (`137 KB`) | Permits viewing/downloading *"solely for personal, non-commercial, and informational purposes"*; prohibits redistribution, modification, republication, or commercial use. Matches local-first personal Job Scraper use. |
| 3 | `GET /feeds/all-jobs.xml` | **HTTP 200** (`14.9 MB`) | **STALE / FROZEN:** `5,135` items, newest `pubDate` is `Thu, 03 Dec 2026 14:10:40 GMT` (18 days stale on `2026-12-21`), oldest `Sun, 04 Oct 2026`. **Do not use.** |
| 4 | `GET /sitemap.xml` -> `GET /sitemap-job-1.xml` | **HTTP 200** (`1.4 MB` raw / **`127.1 KB` gzip**) | **FRESH:** `4,677` active Egypt job URLs (`/jobs/p/<short_slug>-...`), all `lastmod` = `2026-12-21T02:00:20+02:00` (Saudi jobs live separately in `sitemap-saudi-job-1.xml`). No `ETag`/`Last-Modified` header (`Cache-Control: no-cache, private`). |
| 5 | `GET /api/job?filter[other][ids]=<uuid>` | **HTTP 200** (`application/vnd.api+json`) | Returns full structured JSON:API job object (`id` UUID, `title`, `slug`, `postedAt` e.g. `"12/03/2026 14:10:40"`, `expireAt`, `description`, `requirements`, `salary`, `hideSalary`, `location` EN+AR, `workTypes`, `workplaceArrangement`, `careerLevel`, `workExperienceYears`, `keywords`, `status`, `redirectUrl`). **Note:** `filter[other][slugs]` and `filter[other][uri]` are ignored and return the full `709,579`-job table; short slug prefixes return `totalCount: 0` on `filter[other][ids]`. |
| 6 | `POST /api/search/job` | **HTTP 400** (not blocked) | Requires `Content-Type: application/vnd.api+json` (else `415`) and `Accept: application/vnd.api+json` (else `406`). Missing-parameter response lists: `arabicAggregation`, `filters`, `job_title_suggester`, `latitude`, `longitude`, `pageSize`, `q`, `startIndex`, `userType: "guest"`. |
| 7 | `GET /jobs/p/<slug>` | **HTTP 200** (`519 KB` HTML) | No Cloudflare challenge; sampled page had no `<script type="application/ld+json">` tag (inspect inline JSON/SSR hydration if enriching from HTML). |
| 8 | `GET /api/job?page[limit]=3&sort=-posted_at` | **HTTP 400** (not blocked) | Endpoint is live and supports JSON:API listing; error: `Sort parameter posted_at is not allowed.` |
| 9 | **`GET /api/job?page[limit]=5&page[offset]=0&sort=-postedAt`** | **HTTP 200** (`application/vnd.api+json`) | **Best endpoint discovered!** Returns active newest-first listings posted ~1 minute earlier (`12/21/2026 21:55:35` observed at `21:56` Cairo time — **`postedAt` is `Africa/Cairo` local time, NOT UTC**). Includes full structured fields: `title`, `slug`, `status`, `description`, `requirements`, `location` (`country.code`/`city`/`area` EN+AR), `workplaceArrangement` (`on_site`/`hybrid`/`remote`), `careerLevel`, `workExperienceYears` (`min`/`max`), `workTypes`, fixed **`workRoles`** (`id` + EN/AR `name`, e.g., `IT/Software Development`, `Customer Service/Support`, `Sales/Retail`), `salary`, `hideSalary`, `hideCompany`, and `relationships.company.data.id`. |
| 10 | `GET /api/company/{id}` | **HTTP 200** | Resolves employer display name cleanly (e.g., `GEMMA`). **Do NOT use `include=company`** on `/api/job` — that query timed out in live testing. |
| 11 | Taxonomy & filter probes | Mixed | `GET /api/country` -> **HTTP 200** (`164` countries). `/api/work-role(s)`, `/api/career-level(s)`, `/api/work-type(s)`, `/api/category`, `/api/job-categories` -> `404`. `filter[country]`/`filter[location.country.code]` -> `400` (`Filter should contain only allowed values`). `jobs/p/<slug>` HTML also contains `Wuzzuf.initialStoreState` (`275 KB`) and `application/ld+json` (`2` hits) if ever needed. |
| 12 | `sitemap-job-1.xml` geography check | `4,677` jobs | `4,527` (`96.8%`) end in `-egypt`; `~150` (`3.2%`) are non-Egypt (`50` Saudi Arabia, `28` US, `25` UAE, etc.). |
