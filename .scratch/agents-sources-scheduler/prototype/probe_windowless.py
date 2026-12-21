"""PROTOTYPE (throwaway): probe windowless Windows launch behavior for ticket 05."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent / "probe-results.json"


def _console_hwnd() -> int:
    return int(ctypes.windll.kernel32.GetConsoleWindow())


def _visible_windows_for_pids(target_pids: set[int]) -> list[tuple[int, int, str, str]]:
    user32 = ctypes.windll.user32
    found: list[tuple[int, int, str, str]] = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(hwnd, _lparam):
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in target_pids and user32.IsWindowVisible(hwnd):
            cls_buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls_buf, 256)
            title_buf = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, title_buf, 512)
            found.append((int(pid.value), int(hwnd), cls_buf.value, title_buf.value))
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def _inspect_streams() -> dict[str, object]:
    info: dict[str, object] = {
        "executable": sys.executable,
        "frozen": bool(getattr(sys, "frozen", False)),
        "console_hwnd": _console_hwnd(),
    }
    for name, fd in (("stdin", 0), ("stdout", 1), ("stderr", 2)):
        stream = getattr(sys, name)
        fd_state = "ok"
        try:
            st = os.fstat(fd)
            fd_state = f"ok(mode={oct(st.st_mode)})"
        except OSError as exc:
            fd_state = f"OSError({exc.errno}: {exc.strerror})"
        dup_state = "ok"
        try:
            dup_fd = os.dup(fd)
            os.close(dup_fd)
        except OSError as exc:
            dup_state = f"OSError({exc.errno}: {exc.strerror})"
        std_handle = ctypes.windll.kernel32.GetStdHandle(
            {0: -10, 1: -11, 2: -12}[fd]
        )
        info[name] = {
            "is_none": stream is None,
            "type": type(stream).__name__,
            "isatty": bool(stream.isatty()) if stream is not None else None,
            "fd_fstat": fd_state,
            "fd_dup": dup_state,
            "win32_std_handle": int(std_handle) if std_handle is not None else None,
        }
    return info


def _child_mode(report_path: str, test_neonize: bool, test_git: bool) -> int:
    import json

    report: dict[str, object] = {"streams_before": _inspect_streams()}
    try:
        from jobscraper import cli as cli_module

        with tempfile.TemporaryDirectory(prefix="js-proto-") as tmp:
            log_path = Path(tmp) / "logs" / "console-output.log"
            cli_module._ensure_console_streams(tmp)
            report["streams_after_ensure"] = _inspect_streams()
            print("PROTOTYPE_MARKER_STDOUT")
            print("PROTOTYPE_MARKER_STDERR", file=sys.stderr)
            if sys.stdout is not None:
                sys.stdout.flush()
            if sys.stderr is not None:
                sys.stderr.flush()
            report["log_exists"] = log_path.exists()
            report["log_contents"] = (
                log_path.read_text(encoding="utf-8", errors="replace")
                if log_path.exists()
                else ""
            )
            if test_neonize:
                from jobscraper import whatsapp

                with whatsapp._silenced_fd_output():
                    import neonize
                    from neonize import NewClient

                    dummy_session = Path(tmp) / "dummy.db"
                    _client = NewClient(str(dummy_session), uuid="proto")
                report["neonize_ok"] = True
                report["neonize_version"] = getattr(neonize, "__version__", "unknown")
                report["console_hwnd_after_neonize"] = _console_hwnd()
            if test_git:
                # Monitor briefly whether calling git without CREATE_NO_WINDOW opens a console
                p = subprocess.Popen(["git", "--version"])
                p.wait(timeout=5)
                report["git_rc"] = p.returncode
    except BaseException as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
    Path(report_path).write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


def _run_probe(label: str, cmd: list[str], report_file: Path | None = None) -> dict[str, object]:
    import json

    stop = threading.Event()
    seen_windows: set[tuple[int, int, str, str]] = set()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def watch():
        while not stop.is_set():
            if proc.poll() is not None:
                break
            for item in _visible_windows_for_pids({proc.pid}):
                seen_windows.add(item)
            time.sleep(0.01)

    t = threading.Thread(target=watch, daemon=True)
    t.start()
    try:
        out, err = proc.communicate(timeout=30)
    finally:
        stop.set()
        t.join(timeout=2)

    entry: dict[str, object] = {
        "label": label,
        "cmd": cmd,
        "returncode": proc.returncode,
        "parent_captured_stdout": out[:500],
        "parent_captured_stderr": err[:500],
        "visible_windows_for_pid": [list(x) for x in sorted(seen_windows)],
    }
    if report_file is not None and report_file.exists():
        entry["child_report"] = json.loads(report_file.read_text(encoding="utf-8"))
    return entry


def main() -> int:
    import json

    if len(sys.argv) >= 3 and sys.argv[1] == "--child":
        return _child_mode(
            sys.argv[2],
            test_neonize="--neonize" in sys.argv,
            test_git="--git" in sys.argv,
        )

    py = Path(sys.executable)
    pyw = py.with_name("pythonw.exe")
    js_exe = ROOT / "dist" / "JobScraper" / "js.exe"

    results = []
    with tempfile.TemporaryDirectory(prefix="js-proto-run-") as tmp:
        tmp_path = Path(tmp)

        # 1. pythonw.exe running child probe
        r1 = tmp_path / "r_pythonw.json"
        results.append(
            _run_probe(
                "pythonw_neonize",
                [str(pyw), str(Path(__file__)), "--child", str(r1), "--neonize"],
                r1,
            )
        )

        # 2. pythonw.exe with no inherited stdio handles (DEVNULL / detached-like)
        r2 = tmp_path / "r_pythonw_detached.json"
        proc = subprocess.Popen(
            [str(pyw), str(Path(__file__)), "--child", str(r2), "--neonize"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.DETACHED_PROCESS,
        )
        proc.wait(timeout=30)
        results.append(
            {
                "label": "pythonw_detached_neonize",
                "returncode": proc.returncode,
                "child_report": json.loads(r2.read_text(encoding="utf-8")) if r2.exists() else None,
            }
        )

        # 3. conhost.exe --headless wrapping js.exe config
        if js_exe.exists():
            data_dir = tmp_path / "conhost-data"
            data_dir.mkdir()
            results.append(
                _run_probe(
                    "conhost_headless_js_exe_config",
                    ["conhost.exe", "--headless", str(js_exe), "--data-dir", str(data_dir), "config"],
                )
            )
            log_file = data_dir / "logs" / "console-output.log"
            results[-1]["console_output_log_exists"] = log_file.exists()
            results[-1]["console_output_log_len"] = log_file.stat().st_size if log_file.exists() else 0

            # 4. conhost.exe --headless wrapping python child probe
            r4 = tmp_path / "r_conhost_child.json"
            results.append(
                _run_probe(
                    "conhost_headless_python_child",
                    ["conhost.exe", "--headless", str(py), str(Path(__file__)), "--child", str(r4), "--neonize"],
                    r4,
                )
            )

            # 5. conhost.exe --headless exit code propagation
            results.append(
                _run_probe(
                    "conhost_headless_exit_code_7",
                    ["conhost.exe", "--headless", str(py), "-c", "import sys; sys.exit(7)"],
                )
            )

    OUT.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
