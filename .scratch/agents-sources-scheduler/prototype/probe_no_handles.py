"""PROTOTYPE (throwaway): simulate Task Scheduler launch (no inherited stdio handles)
and detect any visible console/terminal/dialog windows system-wide."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pefile

PROTO_DIR = Path(__file__).resolve().parent
JS_DIR = PROTO_DIR / "dist" / "JobScraper"


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wt.DWORD),
        ("lpReserved", wt.LPWSTR),
        ("lpDesktop", wt.LPWSTR),
        ("lpTitle", wt.LPWSTR),
        ("dwX", wt.DWORD),
        ("dwY", wt.DWORD),
        ("dwXSize", wt.DWORD),
        ("dwYSize", wt.DWORD),
        ("dwXCountChars", wt.DWORD),
        ("dwYCountChars", wt.DWORD),
        ("dwFillAttribute", wt.DWORD),
        ("dwFlags", wt.DWORD),
        ("wShowWindow", wt.WORD),
        ("cbReserved2", wt.WORD),
        ("lpReserved2", ctypes.POINTER(ctypes.c_byte)),
        ("hStdInput", wt.HANDLE),
        ("hStdOutput", wt.HANDLE),
        ("hStdError", wt.HANDLE),
    ]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wt.HANDLE),
        ("hThread", wt.HANDLE),
        ("dwProcessId", wt.DWORD),
        ("dwThreadId", wt.DWORD),
    ]


def _snapshot_visible_windows() -> dict[int, tuple[int, str, str]]:
    user32 = ctypes.windll.user32
    found: dict[int, tuple[int, str, str]] = {}
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            pid = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            cls_buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls_buf, 256)
            title_buf = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, title_buf, 512)
            found[int(hwnd)] = (int(pid.value), cls_buf.value, title_buf.value)
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def _spawn_no_handles(cmdline: str) -> tuple[int, list[tuple[int, str, str]]]:
    """Launch with bInheritHandles=False and no STARTF_USESTDHANDLES (like Task Scheduler)."""
    kernel32 = ctypes.windll.kernel32
    si = STARTUPINFOW()
    si.cb = ctypes.sizeof(STARTUPINFOW)
    pi = PROCESS_INFORMATION()

    baseline = set(_snapshot_visible_windows().keys())
    new_windows: dict[int, tuple[int, str, str]] = {}
    stop = threading.Event()

    def watch():
        while not stop.is_set():
            for hwnd, info in _snapshot_visible_windows().items():
                if hwnd not in baseline:
                    new_windows[hwnd] = info
            time.sleep(0.005)

    t = threading.Thread(target=watch, daemon=True)
    t.start()
    try:
        buf = ctypes.create_unicode_buffer(cmdline)
        ok = kernel32.CreateProcessW(
            None,
            buf,
            None,
            None,
            False,  # bInheritHandles=False
            0,      # dwCreationFlags=0 (no CREATE_NO_WINDOW!)
            None,
            None,
            ctypes.byref(si),
            ctypes.byref(pi),
        )
        if not ok:
            raise OSError(f"CreateProcessW failed: {ctypes.GetLastError()}")
        kernel32.WaitForSingleObject(pi.hProcess, 30000)
        exit_code = wt.DWORD()
        kernel32.GetExitCodeProcess(pi.hProcess, ctypes.byref(exit_code))
        kernel32.CloseHandle(pi.hThread)
        kernel32.CloseHandle(pi.hProcess)
    finally:
        stop.set()
        t.join(timeout=2)
    return int(exit_code.value), list(new_windows.values())


def main() -> int:
    results = {}
    js_exe = JS_DIR / "js.exe"
    jsw_exe = JS_DIR / "jsw.exe"
    pyw_exe = Path(sys.executable).with_name("pythonw.exe")

    # Sizes & PE subsystems
    results["artifacts"] = {}
    for exe in (js_exe, jsw_exe):
        if exe.exists():
            pe = pefile.PE(str(exe))
            results["artifacts"][exe.name] = {
                "size_bytes": exe.stat().st_size,
                "subsystem": pe.OPTIONAL_HEADER.Subsystem,
            }
    internal_size = sum(
        f.stat().st_size for f in (JS_DIR / "_internal").rglob("*") if f.is_file()
    )
    results["internal_size_bytes"] = internal_size

    with tempfile.TemporaryDirectory(prefix="js-nohandle-") as tmp:
        tmp_path = Path(tmp)

        # 1. jsw.exe --data-dir ... init (no handles)
        d1 = tmp_path / "jsw-data"
        rc1, win1 = _spawn_no_handles(
            subprocess.list2cmdline([str(jsw_exe), "--data-dir", str(d1), "init"])
        )
        log1 = d1 / "logs" / "console-output.log"
        results["jsw_init_no_handles"] = {
            "exit_code": rc1,
            "new_visible_windows": win1,
            "log_exists": log1.exists(),
            "log_tail": log1.read_text(encoding="utf-8", errors="replace") if log1.exists() else "",
        }

        # 2. jsw.exe --data-dir ... status (no handles)
        rc2, win2 = _spawn_no_handles(
            subprocess.list2cmdline([str(jsw_exe), "--data-dir", str(d1), "status"])
        )
        results["jsw_status_no_handles"] = {
            "exit_code": rc2,
            "new_visible_windows": win2,
            "log_tail": log1.read_text(encoding="utf-8", errors="replace") if log1.exists() else "",
        }

        # 3. jsw.exe fetch with no saved session (exercises error path + exit code 1 + imports whatsapp/neonize!)
        rc3, win3 = _spawn_no_handles(
            subprocess.list2cmdline([str(jsw_exe), "--data-dir", str(d1), "fetch"])
        )
        results["jsw_fetch_no_session_no_handles"] = {
            "exit_code": rc3,
            "new_visible_windows": win3,
            "log_tail": log1.read_text(encoding="utf-8", errors="replace") if log1.exists() else "",
        }

        # 4. pythonw.exe -m jobscraper --data-dir ... init (no handles)
        d2 = tmp_path / "pyw-data"
        rc4, win4 = _spawn_no_handles(
            subprocess.list2cmdline([str(pyw_exe), "-m", "jobscraper", "--data-dir", str(d2), "init"])
        )
        log2 = d2 / "logs" / "console-output.log"
        results["pythonw_init_no_handles"] = {
            "exit_code": rc4,
            "new_visible_windows": win4,
            "log_exists": log2.exists(),
            "log_tail": log2.read_text(encoding="utf-8", errors="replace") if log2.exists() else "",
        }

        # 5. pythonw.exe -m jobscraper --data-dir ... fetch (no handles, no session -> imports neonize)
        rc5, win5 = _spawn_no_handles(
            subprocess.list2cmdline([str(pyw_exe), "-m", "jobscraper", "--data-dir", str(d2), "fetch"])
        )
        results["pythonw_fetch_no_session_no_handles"] = {
            "exit_code": rc5,
            "new_visible_windows": win5,
            "log_tail": log2.read_text(encoding="utf-8", errors="replace") if log2.exists() else "",
        }

        # 6. pythonw.exe running neonize NewClient + _silenced_fd_output with truly NO handles
        r6 = tmp_path / "pyw-neonize.json"
        probe_script = PROTO_DIR / "probe_windowless.py"
        rc6, win6 = _spawn_no_handles(
            subprocess.list2cmdline([str(pyw_exe), str(probe_script), "--child", str(r6), "--neonize"])
        )
        results["pythonw_neonize_no_handles"] = {
            "exit_code": rc6,
            "new_visible_windows": win6,
            "child_report": json.loads(r6.read_text(encoding="utf-8")) if r6.exists() else None,
        }

        # 7. pythonw.exe calling `git --version` WITHOUT CREATE_NO_WINDOW (tests paths.py:54 risk!)
        r7 = tmp_path / "pyw-git.json"
        rc7, win7 = _spawn_no_handles(
            subprocess.list2cmdline([str(pyw_exe), str(probe_script), "--child", str(r7), "--git"])
        )
        results["pythonw_git_no_create_no_window"] = {
            "exit_code": rc7,
            "new_visible_windows": win7,
            "child_report": json.loads(r7.read_text(encoding="utf-8")) if r7.exists() else None,
        }

        # 8. js.exe interactive --version & --help sanity
        p_ver = subprocess.run([str(js_exe), "--version"], capture_output=True, text=True)
        results["js_exe_version"] = {"rc": p_ver.returncode, "stdout": p_ver.stdout.strip()}

    (PROTO_DIR / "jsw-probe-results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
