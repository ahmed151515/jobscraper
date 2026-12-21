# Prototype windowless Windows scheduled fetch launcher

Type: prototype
Status: resolved

## Question

How should `js schedule install` launch `js fetch` on Windows so **zero** terminal/console windows ever appear or flash — covering **both** the prebuilt PyInstaller bundle (`JobScraper\js.exe`, currently built with `console=True` in `packaging/jobscraper.spec`) and source installs (`pythonw.exe`, after commit `6109af7`) — without breaking interactive terminal commands (`js auth`, `js channels`) or `.jobscraper/logs/console-output.log` capture?

Check and prototype candidate approaches (e.g., companion GUI-subsystem `jsw.exe` / PyInstaller windowless target, `conhost.exe --headless`, `cmd`/VBScript/PowerShell hidden wrapper, or Task Scheduler settings) and verify whether `neonize` (native Go/C DLL) or any child process allocates/flashes a console when Win32 file descriptors 1/2 are missing under `pythonw.exe` or a windowless exe. Record concrete test evidence and the chosen launch mechanism so `docs/adr/0003-native-background-schedulers.md` can be updated accurately.

## Answer

Use a **companion GUI-subsystem (PE subsystem 2) executable directly** — zero wrapper scripts, zero child-process indirection:

- **Prebuilt Windows bundle**: add a second PyInstaller `EXE` target `jsw.exe` (`console=False`, `disable_windowed_traceback=True`) on `sys.platform == "win32"` inside `packaging/jobscraper.spec`, sharing the same `Analysis`, `PYZ`, and `_internal/` directory with `js.exe` (`console=True`). `scheduler.fetch_command()` prefers sibling `jsw.exe` when frozen on Windows (falling back to `js.exe` if missing).
- **Source installs**: keep `pythonw.exe` (PE subsystem 2).
- **Child subprocesses inside windowless runs**: pass `creationflags=subprocess.CREATE_NO_WINDOW` on Windows in `scheduler._powershell()` and `paths._git_ignores()` so windowless `status` or legacy-import checks never flash `powershell.EXE` or `git.exe`.
- **Stream capture & crash safety**: keep `_ensure_console_streams()` redirecting missing `sys.stdout`/`sys.stderr` to `.jobscraper/logs/console-output.log`, and return `bool` so `cli.main()` catches unexpected `Exception` in windowless mode, writes the traceback to `console-output.log`, and returns `1` instead of letting PyInstaller's windowed bootloader block Task Scheduler with a modal dialog (even `disable_windowed_traceback=True` shows a dialog on uncaught exceptions).

### Empirical evidence (Windows 11 build 26300, Python 3.11.15, PyInstaller 6.22.3, `neonize==0.5.2`)

- **Why `js.exe` popped a console**: `dist/JobScraper/js.exe` is PE subsystem `3` (CUI). Task Scheduler's `-Hidden` flag only hides the task entry in the Task Scheduler UI, not the console allocated under "run only when the user is logged on".
- **Why `neonize` itself is safe**: `neonize-windows-amd64.dll` imports only `GetConsoleMode`, `GetStdHandle`, `SetConsoleCtrlHandler`, and `WriteConsoleW` — no `AllocConsole`, `AttachConsole`, `CreateProcess`, or `ShellExecute`. Under handleless `pythonw.exe` (`bInheritHandles=False`, `win32_std_handle=0`, `fd_fstat` raising `OSError(9)`), `os.dup(1)`/`os.dup(2)` still succeeded (`3`/`4`), `_silenced_fd_output()` completed cleanly, and `NewClient(...)` succeeded with `console_hwnd=0` and `new_visible_windows=[]`. (None of the bundled DLLs except `python311.dll` import `CreateProcessW`.)
- **Rejected alternatives**:
  - `conhost.exe --headless`: **disqualified** — swallowed child exit code (`sys.exit(7)` returned `0`) and attached a real ConPTY (`console_hwnd != 0`, `isatty=True`) so `_ensure_console_streams()` never triggered and `console-output.log` was not created.
  - `powershell.exe -WindowStyle Hidden`: `powershell.exe` is PE subsystem `3` (CUI), flashing a console before parsing the flag.
  - VBScript (`wscript.exe`): deprecated on modern Windows and adds wrapper/AV risk.
  - PyInstaller `hide_console='hide-early'`: documents hiding *after* console creation (still flashes).
- **Bundle size trade-off**: `js.exe` = 16,254,508 B, `jsw.exe` = 16,250,988 B, shared `_internal/` = 64,288,223 B; zip went from `36.05 MiB` to `50.78 MiB` (`+14.72 MiB` because each `EXE` embeds `PYZ-00.pyz` = 15,850,067 B; second `EXE` added <0.5s to build time).
- **Hidden child console flashes caught by `EnumWindows` probe**: before the fix, handleless `jsw.exe status` flashed `ConsoleWindowClass` for `powershell.EXE` and handleless `pythonw.exe` running `git --version` flashed `ConsoleWindowClass` for `git.exe`.
- **Verification after production fix** (applied immediately at user request alongside patch bump `0.1.0` -> `0.1.1`):
  - `dist\JobScraper\js.exe` subsystem `3`, `--version` = `js 0.1.1`, `schedule print` targets `jsw.exe`.
  - `dist\JobScraper\jsw.exe` subsystem `2`; handleless `init`, `status`, and `fetch` all exited `0`, wrote to `logs\console-output.log`, and produced `new_visible_windows: []`.
  - CI `Start-Process` smoke invocation exited `0` and created `logs\console-output.log`.
  - Real Windows Task Scheduler temp task (`Job Scraper Windowless Test`, unregistered after test): `State=Ready`, `LastTaskResult=0`, `new_visible_windows: []`, and `console-output.log` captured the fetch output.
  - Tests: 97 total (94 passed sandboxed + 3 localhost HTTP tests passed outside sandbox).
  - Updated `docs/adr/0003-native-background-schedulers.md`, `README.md`, `docs/building.md`, and `.github/workflows/release.yml`.

### Prototype scripts

Kept under `.scratch/agents-sources-scheduler/prototype/` (`probe_windowless.py`, `probe_no_handles.py`, `probe_dup.py`, `jobscraper_proto.spec`, `verify_prod.py`, `verify_task_scheduler.py`, `probe-results.json`, `jsw-probe-results.json`). Bulky `prototype/build` and `prototype/dist` were deleted after verification.
