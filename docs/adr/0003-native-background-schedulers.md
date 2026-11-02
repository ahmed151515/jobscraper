# Use native background schedulers for fetch

**Status:** Accepted (updated 2026-11-01)

`js fetch` must run without an open terminal and catch up after sleep. Fetching and classification are separate; the schedule runs only `js fetch`.

## Decision

The fetch interval comes from `config.json` (`fetch.interval_minutes`, 5-1440, default 15). `js schedule install` applies that interval to a native OS scheduler:

- Linux: a systemd user timer (`jobscraper-fetch.timer`, `Persistent=true`) with a printed cron fallback (`*/N * * * *`).
- Windows: Task Scheduler task `Job Scraper Fetch`, hidden, with `StartWhenAvailable=true` and `MultipleInstances=IgnoreNew`.

`js schedule status` reads the installed task/unit and reports a mismatch with config. `js schedule print` is read-only. `js schedule remove` deletes only Job Scraper's task/unit. Changing the config interval does not silently modify the OS; the user must run `js schedule install`.

No listener service, NSSM, `node-windows`, or other wrapper is used. `js fetch` is a short-lived command with a single-instance lock, not a daemon. Automatic classification is not part of the schedule: it runs only inside `js fetch` when `classify.when = on_fetch`, or when the user runs `js classify`.

## Consequences

- Windows runs as the current user under "run only when the user is logged on" by default; an administrator can re-register with stored credentials to run while logged off.
- Linux needs lingering enabled for headless runs.
- The WhatsApp session and data directory belong to that OS user. Data lives in the project-local `.jobscraper/` directory; `.jobscraper/` must not be committed.
- Missed fetches catch up on the next trigger; overlapping fetch runs exit without doing work.
- The schedule never starts the AI model when `classify.when = manual`.
- A changed interval is visible as a config/task mismatch until the user reinstalls.
