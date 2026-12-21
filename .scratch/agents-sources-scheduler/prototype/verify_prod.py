"""Verify the rebuilt production dist/JobScraper bundle (no real WhatsApp session)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pefile

PROTO_DIR = Path(__file__).resolve().parent
ROOT = PROTO_DIR.parents[2]
JS_DIR = ROOT / "dist" / "JobScraper"

sys.path.insert(0, str(PROTO_DIR))
import probe_no_handles as pnh


def main() -> int:
    js_exe = JS_DIR / "js.exe"
    jsw_exe = JS_DIR / "jsw.exe"
    report: dict[str, object] = {}

    for exe in (js_exe, jsw_exe):
        pe = pefile.PE(str(exe))
        report[f"{exe.name}_subsystem"] = pe.OPTIONAL_HEADER.Subsystem

    ver = subprocess.run([str(js_exe), "--version"], capture_output=True, text=True)
    report["js_version"] = {"rc": ver.returncode, "out": ver.stdout.strip()}

    with tempfile.TemporaryDirectory(prefix="js-verify-") as tmp:
        data_dir = Path(tmp) / "data dir"
        # Check schedule print from frozen js.exe actually targets jsw.exe
        sched = subprocess.run(
            [str(js_exe), "--data-dir", str(data_dir), "schedule", "print"],
            capture_output=True,
            text=True,
        )
        report["schedule_print"] = {
            "rc": sched.returncode,
            "targets_jsw": str(jsw_exe) in sched.stdout,
            "stdout": sched.stdout.strip(),
        }

        # Handleless jsw.exe init / status / fetch
        for cmd in ("init", "status", "fetch"):
            rc, wins = pnh._spawn_no_handles(
                subprocess.list2cmdline([str(jsw_exe), "--data-dir", str(data_dir), cmd])
            )
            report[f"jsw_{cmd}"] = {"rc": rc, "new_visible_windows": wins}

        log_path = data_dir / "logs" / "console-output.log"
        log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        report["log_exists"] = log_path.exists()
        report["log_has_init"] = "Initialized Job Scraper" in log_text
        report["log_has_status"] = "Schedule: not installed" in log_text
        report["log_has_fetch"] = "No enabled Channels" in log_text

        # Exact CI Start-Process smoke check (quoting path with spaces)
        data_dir_ci = Path(tmp) / "ci smoke"
        ps_script = (
            f"$p = Start-Process -FilePath '{jsw_exe}' "
            f"-ArgumentList @('--data-dir', '\"{data_dir_ci}\"', 'init') -Wait -PassThru; "
            "Write-Output $p.ExitCode"
        )
        ci = subprocess.run(
            ["pwsh", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
        )
        ci_log = data_dir_ci / "logs" / "console-output.log"
        report["ci_start_process"] = {
            "rc": ci.returncode,
            "jsw_exit_code": ci.stdout.strip(),
            "log_exists": ci_log.exists(),
        }

    print(json.dumps(report, indent=2))
    assert report["js.exe_subsystem"] == 3
    assert report["jsw.exe_subsystem"] == 2
    assert report["js_version"] == {"rc": 0, "out": "js 0.1.1"}
    assert report["schedule_print"]["targets_jsw"] is True
    for cmd in ("init", "status", "fetch"):
        assert report[f"jsw_{cmd}"]["rc"] == 0
        assert report[f"jsw_{cmd}"]["new_visible_windows"] == [], report[f"jsw_{cmd}"]
    assert report["log_has_init"] and report["log_has_status"] and report["log_has_fetch"]
    assert report["ci_start_process"]["jsw_exit_code"] == "0"
    assert report["ci_start_process"]["log_exists"] is True
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
