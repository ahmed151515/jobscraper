"""End-to-end verification under real Windows Task Scheduler (temp task, cleaned up)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

PROTO_DIR = Path(__file__).resolve().parent
ROOT = PROTO_DIR.parents[2]
JSW_EXE = ROOT / "dist" / "JobScraper" / "jsw.exe"
TASK_NAME = "Job Scraper Windowless Test"

sys.path.insert(0, str(PROTO_DIR))
import probe_no_handles as pnh


def _ps(script: str) -> str:
    res = subprocess.run(
        ["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(f"PowerShell failed ({res.returncode}): {res.stderr or res.stdout}")
    return res.stdout.strip()


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="js-ts-verify-") as tmp:
        data_dir = Path(tmp) / "data dir"
        # Initialize using jsw.exe first
        subprocess.run([str(JSW_EXE), "--data-dir", str(data_dir), "init"], check=True)
        log_path = data_dir / "logs" / "console-output.log"
        before_len = log_path.stat().st_size if log_path.exists() else 0

        arg_line = subprocess.list2cmdline(["--data-dir", str(data_dir), "fetch"])
        register = "\n".join([
            f"$action = New-ScheduledTaskAction -Execute {_ps_quote(str(JSW_EXE))} -Argument {_ps_quote(arg_line)} -WorkingDirectory {_ps_quote(str(data_dir))}",
            "$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddYears(1)",
            "$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -Hidden",
            f"Register-ScheduledTask -TaskName {_ps_quote(TASK_NAME)} -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null",
        ])

        baseline = set(pnh._snapshot_visible_windows().keys())
        seen_windows: dict[int, tuple[int, str, str]] = {}
        stop = threading.Event()

        def watch():
            while not stop.is_set():
                for hwnd, info in pnh._snapshot_visible_windows().items():
                    if hwnd not in baseline:
                        seen_windows[hwnd] = info
                time.sleep(0.005)

        try:
            _ps(register)
            t = threading.Thread(target=watch, daemon=True)
            t.start()
            _ps(f"Start-ScheduledTask -TaskName {_ps_quote(TASK_NAME)}")

            state = ""
            last_result = ""
            for _ in range(60):
                time.sleep(0.5)
                out = _ps(
                    f"$task = Get-ScheduledTask -TaskName {_ps_quote(TASK_NAME)}; "
                    f"$info = Get-ScheduledTaskInfo -TaskName {_ps_quote(TASK_NAME)}; "
                    "Write-Output \"$($task.State)|$($info.LastTaskResult)|$($info.NumberOfMissedRuns)\""
                )
                parts = out.split("|")
                state = parts[0]
                last_result = parts[1] if len(parts) > 1 else ""
                if state != "Running" and last_result != "267009" and last_result != "267011":
                    break
            time.sleep(0.2)
        finally:
            stop.set()
            try:
                _ps(f"Unregister-ScheduledTask -TaskName {_ps_quote(TASK_NAME)} -Confirm:$false -ErrorAction SilentlyContinue")
            except Exception:
                pass

        log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        appended = log_text[before_len:]
        report = {
            "task_state": state,
            "last_task_result": last_result,
            "new_visible_windows": list(seen_windows.values()),
            "appended_log": appended,
        }
        print(json.dumps(report, indent=2))
        assert last_result == "0", report
        assert seen_windows == {}, report
        assert "No enabled Channels" in appended, report
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
