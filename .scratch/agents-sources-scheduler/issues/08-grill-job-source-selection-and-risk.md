# Select v1 job sources and risk boundaries

Type: grilling
Status: open
Blocked by: 02, 03, 04

## Question

Based on [Research Wuzzuf public job access](02-research-wuzzuf-access.md), [Research LinkedIn job access and free API options](03-research-linkedin-access.md), and [Research clean public job APIs and RSS feeds](04-research-public-job-apis.md), which specific job sources belong in v1, which are deferred, and which are explicitly rejected?

For each candidate, weigh:

- Login-free / credential-free viability (respecting the no-LinkedIn-cookies / no-browser-automation default unless explicitly overridden).
- Anti-bot and breakage fragility.
- Terms of Service / legal / account-ban risk.
- Signal quality for Egypt/MENA and Remote roles (generalized beyond tech/backend).
- Whether third-party API keys (stored in `secrets.json`) are acceptable for any chosen aggregator source.
