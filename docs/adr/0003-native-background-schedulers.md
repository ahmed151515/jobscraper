# Use native background schedulers for fetch

**Status:** Accepted (updated 2026-12-21)

`js fetch` must run without an open terminal and catch up after sleep. Fetching and classification are separate; the schedule runs only `js fetch`.

## Decision

The fetch interval comes from `config.json` (`fetch.interval_minutes`, 5-1440, default 15). `js schedule install` applies that interval to a native OS scheduler:

- Linux: a systemd user timer (`jobscraper-fetch.timer`, `Persistent=true`) with a printed cron fallback (`*/N * * * *`).
- Windows: Task Scheduler task `Job Scraper Fetch`, hidden, with `StartWhenAvailable=true` and `MultipleInstances=IgnoreNew`, launching a GUI-subsystem (PE subsystem 2) executable directly so zero console window ever appears or flashes:
  - Prebuilt bundle: sibling `JobScraper\jsw.exe` (PyInstaller `console=False`, `disable_windowed_traceback=True`, sharing `_internal/` with the interactive console `JobScraper\js.exe`).
  - Source install: sibling `pythonw.exe` (falling back to `python.exe` if absent).

Task Scheduler's `-Hidden` flag only hides the task entry in Task Scheduler UI; it does not suppress the console allocated for a CUI (`console=True`, PE subsystem 3) executable under "run only when the user is logged on". Alternative wrappers were rejected after Windows 11 (build 26300) prototyping:

- `conhost.exe --headless`: swallows the child's exit code (returned `0` for `sys.exit(7)`) and attaches a real ConPTY so `sys.stdout` is not `None` and `.jobscraper/logs/console-output.log` stays empty.
- `powershell.exe -WindowStyle Hidden`: `powershell.exe` is a CUI binary (PE subsystem 3), so a console window flashes before the flag hides it.
- VBScript (`wscript.exe`): deprecated in modern Windows and adds a wrapper script/AV surface.

Under `jsw.exe` and `pythonw.exe`, `sys.stdout` and `sys.stderr` are `None`, so `_ensure_console_streams()` redirects them to `.jobscraper/logs/console-output.log`. When streams were redirected, `cli.main()` catches unexpected exceptions, writes the traceback to `console-output.log`, and returns exit code `1` so PyInstaller's windowed bootloader never blocks Task Scheduler with a modal dialog. Internal helper subprocesses (`git` in `paths.py`, `powershell` in `scheduler.py`) pass `CREATE_NO_WINDOW` on Windows so windowless runs never flash child consoles.

`js schedule status` reads the installed task/unit and reports a mismatch with config. `js schedule print` is read-only. `js schedule remove` deletes only Job Scraper's task/unit. Changing the config interval does not silently modify the OS; the user must run `js schedule install`.

No listener service, NSSM, `node-windows`, or other wrapper is used. `js fetch` is a short-lived command with a single-instance lock, not a daemon. Automatic classification is not part of the schedule: it runs only inside `js fetch` when `classify.when = on_fetch`, or when the user runs `js classify`.

## Consequences

- Windows runs as the current user under "run only when the user is logged on" by default; an administrator can re-register with stored credentials to run while logged off.
- The Windows release zip contains both `js.exe` (interactive CLI) and `jsw.exe` (windowless scheduled fetch) sharing `_internal/` (+14.72 MiB compressed in the prototype because PyInstaller embeds `PYZ` inside each `EXE`).
- Upgrading from `v0.1.0` requires re-running `js schedule install` so an existing task switches from `js.exe` to `jsw.exe`.
- Linux needs lingering enabled for headless runs.
- The WhatsApp session and data directory belong to that OS user. Data lives in the project-local `.jobscraper/` directory; `.jobscraper/` must not be committed.
- Missed fetches catch up on the next trigger; overlapping fetch runs exit without doing work.
- The schedule never starts the AI model when `classify.when = manual`.
- A changed interval is visible as a config/task mismatch until the user reinstalls.
