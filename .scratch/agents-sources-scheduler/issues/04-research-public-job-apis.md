# Research clean public job APIs and RSS feeds

Type: research
Status: resolved

## Question

Which official/public, login-free job board APIs or RSS/JSON feeds (covering Egypt/MENA and/or Remote roles) are strong low-risk candidates for Job Scraper alongside WhatsApp Channels, Wuzzuf, and LinkedIn?

Investigate against primary sources (official API docs, RSS specs, ToS):

1. Remote-focused public APIs/RSS (e.g., RemoteOK, Remotive, Arbeitnow, Jobicy, We Work Remotely RSS, Hacker News Hiring / Algolia API).
2. Public ATS job board APIs if useful for targeted company lists (e.g., Greenhouse, Lever, Ashby public JSON endpoints).
3. Any Egypt/MENA-specific public APIs, RSS feeds, or aggregators (e.g., Bayt, Forasna, Naukrigulf, Tanqeeb, Adzuna, Jooble, Careerjet — verifying Egypt coverage and free-tier rules).
4. For each candidate: auth requirement (none vs free API key), rate limits, attribution/ToS constraints, available fields (ID, URL, title, company, location, remote flag, published timestamp, description), and suitability for periodic fetching every 15–60 minutes.

Save findings with primary-source citations to `.scratch/agents-sources-scheduler/research/public-job-apis.md`.

## Answer

Full findings, schemas, rate limits, attribution rules, and primary-source URLs are in [public-job-apis.md](../research/public-job-apis.md).

Key takeaways:

- **Strong login-free remote sources for 15–60 min polling:** **Himalayas** (`/jobs/api`; get free API key for 60 req/min & 10k req/day; must keep exact `applicationLink` and attribute), **Jobicy** (`/api/jobs`; 30 req/s/IP hard cap, recommended sync ≤1/hr staggered off `:00`), **We Work Remotely RSS** (category feeds, free with attribution), **HN "Who is hiring?" via Algolia** (10k req/hr/IP, 1,000-hit query cap, unstructured comments), and **Arbeitnow** (`/api/job-board-api`; EU/DE/UK + `remote` boolean, 300/page).
- **Throttle/delay cautions:** **RemoteOK** (`/api`) has no published limit, legal object at `[0]`, requires credit + direct follow links → poll conservatively (1–6 h). **Remotive** (`/api/remote-jobs`) is **delayed 24 h**, recommends **max 4×/day**, blocks >2 req/min, and bans syndication to Google/LinkedIn/Jooble → unsuitable for 15–60 min polling. Skip **Working Nomads** (`exposed_jobs` undocumented).
- **Highest-signal targeted sources (incl. Egypt/MENA engineering hubs):** Public ATS JSON APIs — **Greenhouse**, **Lever** (US & EU hosts), **Ashby**, and **SmartRecruiters** (10 req/s, 8 concurrent) — expose direct unauthenticated employer feeds with minimal lag. **Workable** widget is undocumented with strict IP lockouts (use gently if at all).
- **Egypt/MENA boards & aggregators:** **Bayt**, **Forasna**, **Naukrigulf**, and **Tanqeeb** offer no open public APIs or RSS feeds. **Adzuna does NOT support Egypt (`eg`)**. **Jooble** (`eg.jooble.org`) needs a manual per-country key, returns truncated `snippet` only, and has low free quota (docs cite 100 req/day; verify vs older 500 lifetime claims). **Careerjet v4** supports Egypt (`ar_EG`/`en_EG`) but requires end-user `user_ip`, `user_agent`, and `Referer` per request — unsuitable for headless cron polling.
