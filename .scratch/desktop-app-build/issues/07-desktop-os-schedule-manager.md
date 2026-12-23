# 07: Desktop OS Schedule Manager and path/interval repair

**What to build:** Build the **OS Schedule** tab inside **Sources & Schedule** managing the native Windows Task Scheduler task or Linux `systemd --user` timer (`ADR-0003` unchanged), surfacing separate warnings for **interval mismatch** and **moved portable folder path**, one-click **Repair Schedule**, removal, and a copyable plan viewer (including cron fallback).

**Blocked by:** 03, 04

**Status:** ready-for-agent

- [ ] Displays honest states for `Not installed`, `Installed`, and `Mismatch` (showing installed executable path, `--data-dir`, interval, last run time/exit code, and next run).
- [ ] Changing `fetch.interval_minutes` does not silently rewrite the OS task; instead, an **interval-mismatch** warning banner appears with **Install / Apply Interval**.
- [ ] When the installed executable or `--data-dir` differs from the current portable location, a **moved-path** warning banner appears with one-click **Repair Schedule** (also surfaceable as a subtle top banner on app startup).
- [ ] **View Cron / XML Plan** opens a read-only copyable `SchedulePlanDialog` showing the generated PowerShell/XML or systemd unit + cron line.
- [ ] **Remove Schedule** confirms and deletes only Job Scraper's task/unit.
- [ ] All scheduler subprocess calls run on a worker thread (never freezing the UI) and display clean error messages if `systemctl` or `powershell` fails.
- [ ] Offscreen Qt tests (with injectable fake scheduler status/actions) verify `Not installed`, interval mismatch, moved-path Repair banner, plan modal copy text, and Remove confirmation.
