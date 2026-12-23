from __future__ import annotations

import os
import subprocess
from types import SimpleNamespace

import pytest

from jobscraper import scheduler
from jobscraper.config import load_config
from jobscraper.paths import AppPaths


windows_only = pytest.mark.skipif(
    os.name != "nt", reason="Windows Task Scheduler tests only"
)


@windows_only
def test_windows_install_quotes_data_path_and_sets_working_directory(
    tmp_path, monkeypatch
):
    paths = AppPaths.create(tmp_path / "data dir").ensure()
    config = load_config(paths, create=True)
    captured: dict[str, str] = {}

    def fake_powershell(script: str) -> str:
        captured["script"] = script
        return "installed"

    monkeypatch.setattr(scheduler, "_powershell", fake_powershell)

    scheduler.install(paths, config)

    script = captured["script"]
    root = str(paths.root)
    assert f"-WorkingDirectory {scheduler._ps_quote(root)}" in script
    assert f'--data-dir "{root}"' in script


@windows_only
def test_windows_status_shows_installed_and_configured_intervals(
    tmp_path, monkeypatch
):
    paths = AppPaths.create(tmp_path / "data dir").ensure()
    config = load_config(paths, create=True)
    config.fetch_interval_minutes = 15
    command = r"C:\Users\Ahmed Khan\JobScraper\js.exe --data-dir C:\Users\Ahmed Khan\AppData\Roaming\JobScraper fetch"

    def fake_powershell(script: str) -> str:
        lines = [
            "installed=true",
            "state=Ready",
            "last_result=0",
            "interval_minutes=30",
        ]
        if "command=" in script:
            lines.append(f"command={command}")
        return "\n".join(lines)

    monkeypatch.setattr(scheduler, "_powershell", fake_powershell)

    output = scheduler.status(paths, config)

    assert "interval_minutes=30" in output
    assert "config_interval_minutes=15" in output
    assert f"command={command}" in output
    assert (
        "Config says 15 minutes; installed task uses 30. "
        "Run `js schedule install`."
    ) in output


@windows_only
def test_windows_print_plan_shows_exact_install_script(tmp_path):
    paths = AppPaths.create(tmp_path / "data dir").ensure()
    config = load_config(paths, create=True)
    config.fetch_interval_minutes = 15
    executable, arguments = scheduler.fetch_command(paths)
    root = str(paths.root)

    output = scheduler.print_plan(paths, config)
    expected = scheduler._windows_install_script(paths, 15)

    assert output == expected
    assert f"-WorkingDirectory {scheduler._ps_quote(root)}" in output
    assert f"New-ScheduledTaskAction -Execute {scheduler._ps_quote(executable)}" in output
    assert f"-Argument {scheduler._ps_quote(subprocess.list2cmdline(arguments))}" in output
    assert "New-TimeSpan -Minutes 15" in output
    assert "Register-ScheduledTask" in output


def test_linux_status_not_installed_reports_config_interval(tmp_path, monkeypatch):
    paths = AppPaths.create(tmp_path / "data dir").ensure()
    config = load_config(paths, create=True)
    config.fetch_interval_minutes = 20

    monkeypatch.setattr(scheduler, "_systemd_dir", lambda: tmp_path / "missing")
    monkeypatch.setattr(scheduler, "os", SimpleNamespace(name="posix"))

    output = scheduler.status(paths, config)

    assert "Schedule: not installed" in output
    assert "Config interval: 20 minutes" in output


def test_linux_status_reports_interval_mismatch(tmp_path, monkeypatch):
    paths = AppPaths.create(tmp_path / "data dir").ensure()
    config = load_config(paths, create=True)
    config.fetch_interval_minutes = 15

    unit_dir = tmp_path / "systemd"
    unit_dir.mkdir()
    (unit_dir / scheduler.SYSTEMD_TIMER).write_text(
        "[Timer]\nOnUnitActiveSec=30min\n",
        encoding="utf-8",
    )
    (unit_dir / scheduler.SYSTEMD_SERVICE).write_text(
        '[Service]\nExecStart="/old/js" "--data-dir" "/old/data" "fetch"\n',
        encoding="utf-8",
    )

    def fake_systemctl(*args: str):
        return subprocess.CompletedProcess(
            list(args), 0, stdout="enabled\n", stderr=""
        )

    monkeypatch.setattr(scheduler, "_systemd_dir", lambda: unit_dir)
    monkeypatch.setattr(scheduler, "_run_systemctl", fake_systemctl)
    monkeypatch.setattr(scheduler, "os", SimpleNamespace(name="posix"))

    output = scheduler.status(paths, config)

    assert "Schedule: installed" in output
    assert "interval_minutes=30" in output
    assert "config_interval_minutes=15" in output
    assert "command=" in output
    assert (
        'command="/old/js" "--data-dir" "/old/data" "fetch"' in output
    )
    assert scheduler.fetch_command(paths)[0] not in output
    assert (
        "Config says 15 minutes; installed task uses 30. "
        "Run `js schedule install`."
    ) in output


def test_linux_remove_deletes_units(tmp_path, monkeypatch):
    paths = AppPaths.create(tmp_path / "data dir").ensure()
    unit_dir = tmp_path / "systemd"
    unit_dir.mkdir()
    timer = unit_dir / scheduler.SYSTEMD_TIMER
    service = unit_dir / scheduler.SYSTEMD_SERVICE
    timer.write_text("[Timer]\n", encoding="utf-8")
    service.write_text("[Service]\n", encoding="utf-8")
    calls: list[tuple[str, ...]] = []

    def fake_systemctl(*args: str):
        calls.append(args)
        return subprocess.CompletedProcess(list(args), 0, stdout="", stderr="")

    monkeypatch.setattr(scheduler, "_systemd_dir", lambda: unit_dir)
    monkeypatch.setattr(scheduler, "_run_systemctl", fake_systemctl)
    monkeypatch.setattr(scheduler, "os", SimpleNamespace(name="posix"))

    output = scheduler.remove(paths)

    assert output == "Schedule removed."
    assert not timer.exists()
    assert not service.exists()
    assert ("disable", "--now", scheduler.SYSTEMD_TIMER) in calls
    assert ("daemon-reload",) in calls


def test_linux_remove_reports_not_installed(tmp_path, monkeypatch):
    paths = AppPaths.create(tmp_path / "data dir").ensure()
    monkeypatch.setattr(scheduler, "_systemd_dir", lambda: tmp_path / "missing")
    monkeypatch.setattr(scheduler, "os", SimpleNamespace(name="posix"))

    assert scheduler.remove(paths) == "Schedule: not installed."


@windows_only
def test_windows_remove_reports_removed(tmp_path, monkeypatch):
    paths = AppPaths.create(tmp_path / "data dir").ensure()
    monkeypatch.setattr(scheduler, "_powershell", lambda script: "removed")

    assert scheduler.remove(paths) == "Schedule removed."


@windows_only
def test_windows_remove_reports_not_installed(tmp_path, monkeypatch):
    paths = AppPaths.create(tmp_path / "data dir").ensure()
    monkeypatch.setattr(
        scheduler, "_powershell", lambda script: "not_installed"
    )

    assert scheduler.remove(paths) == "Schedule: not installed."


@windows_only
def test_windows_frozen_fetch_command_prefers_jsw(tmp_path, monkeypatch):
    bundle = tmp_path / "JobScraper"
    bundle.mkdir()
    js_exe = bundle / "js.exe"
    jsw_exe = bundle / "jsw.exe"
    js_exe.write_bytes(b"")
    jsw_exe.write_bytes(b"")
    paths = AppPaths.create(tmp_path / "data").ensure()

    monkeypatch.setattr(scheduler.sys, "frozen", True, raising=False)
    monkeypatch.setattr(scheduler.sys, "executable", str(js_exe))

    executable, arguments = scheduler.fetch_command(paths)

    assert executable == str(jsw_exe)
    assert arguments == ["--data-dir", str(paths.root), "fetch"]


@windows_only
def test_windows_frozen_fetch_command_falls_back_to_js_when_jsw_missing(
    tmp_path, monkeypatch
):
    bundle = tmp_path / "JobScraper"
    bundle.mkdir()
    js_exe = bundle / "js.exe"
    js_exe.write_bytes(b"")
    paths = AppPaths.create(tmp_path / "data").ensure()

    monkeypatch.setattr(scheduler.sys, "frozen", True, raising=False)
    monkeypatch.setattr(scheduler.sys, "executable", str(js_exe))

    executable, arguments = scheduler.fetch_command(paths)

    assert executable == str(js_exe)
    assert arguments == ["--data-dir", str(paths.root), "fetch"]


@windows_only
def test_windows_powershell_uses_create_no_window(monkeypatch):
    captured: dict[str, object] = {}

    def fake_run(cmd, **kwargs):
        captured["kwargs"] = kwargs
        return subprocess.CompletedProcess(cmd, 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(scheduler.shutil, "which", lambda name: "pwsh.exe")
    monkeypatch.setattr(scheduler.subprocess, "run", fake_run)

    assert scheduler._powershell("Write-Output 'ok'") == "ok"
    assert captured["kwargs"]["creationflags"] == subprocess.CREATE_NO_WINDOW


@windows_only
def test_windows_get_schedule_status_not_installed(tmp_path, monkeypatch):
    paths = AppPaths.create(tmp_path / "data dir").ensure()
    config = load_config(paths, create=True)
    config.fetch_interval_minutes = 20

    monkeypatch.setattr(scheduler, "_powershell", lambda script: "installed=false")

    info = scheduler.get_schedule_status(paths, config)

    assert info.installed is False
    assert info.platform == "windows"
    assert info.config_interval_minutes == 20
    assert info.installed_interval_minutes is None
    assert info.interval_mismatch is False
    assert info.path_mismatch is False
    assert "Register-ScheduledTask" in info.plan_text


@windows_only
def test_windows_get_schedule_status_detects_interval_and_path_mismatch(
    tmp_path, monkeypatch
):
    paths = AppPaths.create(tmp_path / "moved data").ensure()
    config = load_config(paths, create=True)
    config.fetch_interval_minutes = 15

    raw_xml = (
        '<?xml version="1.0" encoding="UTF-16"?>'
        '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">'
        "<Triggers><TimeTrigger><Repetition><Interval>PT30M</Interval></Repetition></TimeTrigger></Triggers>"
        "<Actions><Exec>"
        r"<Command>C:\Old Folder\jsw.exe</Command>"
        r'<Arguments>--data-dir "C:\Old Folder\.jobscraper" fetch</Arguments>'
        "</Exec></Actions></Task>"
    )

    def fake_powershell(script: str) -> str:
        assert "---XML-BEGIN---" in script
        return "\n".join(
            [
                "installed=true",
                "state=Ready",
                "last_run=12/23/2026 04:00:00",
                "next_run=12/23/2026 04:30:00",
                "last_result=0",
                "interval_minutes=30",
                r'command=C:\Old Folder\jsw.exe --data-dir "C:\Old Folder\.jobscraper" fetch',
                "---XML-BEGIN---",
                raw_xml,
                "---XML-END---",
            ]
        )

    monkeypatch.setattr(scheduler, "_powershell", fake_powershell)

    info = scheduler.get_schedule_status(paths, config)

    assert info.installed is True
    assert info.platform == "windows"
    assert info.executable_path == r"C:\Old Folder\jsw.exe"
    assert info.data_dir_path == r"C:\Old Folder\.jobscraper"
    assert info.installed_interval_minutes == 30
    assert info.config_interval_minutes == 15
    assert info.interval_mismatch is True
    assert info.path_mismatch is True
    assert info.last_run_at == "12/23/2026 04:00:00"
    assert info.next_run_at == "12/23/2026 04:30:00"
    assert info.last_run_result == "0"
    assert info.state == "Ready"
    assert info.plan_text == raw_xml


@windows_only
def test_windows_get_schedule_status_matches_current_paths_and_interval(
    tmp_path, monkeypatch
):
    paths = AppPaths.create(tmp_path / "data dir").ensure()
    config = load_config(paths, create=True)
    config.fetch_interval_minutes = 15
    expected_exe, _ = scheduler.fetch_command(paths)
    expected_data = str(paths.root)

    raw_xml = (
        "<Task><Triggers><TimeTrigger><Repetition><Interval>PT15M</Interval></Repetition></TimeTrigger></Triggers>"
        "<Actions><Exec>"
        f"<Command>{expected_exe}</Command>"
        f'<Arguments>--data-dir "{expected_data}" fetch</Arguments>'
        "</Exec></Actions></Task>"
    )

    def fake_powershell(script: str) -> str:
        return "\n".join(
            [
                "installed=true",
                "state=Ready",
                "last_result=0",
                "interval_minutes=15",
                "---XML-BEGIN---",
                raw_xml,
                "---XML-END---",
            ]
        )

    monkeypatch.setattr(scheduler, "_powershell", fake_powershell)

    info = scheduler.get_schedule_status(paths, config)

    assert info.installed is True
    assert info.interval_mismatch is False
    assert info.path_mismatch is False
    assert info.executable_path == expected_exe
    assert info.data_dir_path == expected_data


def test_linux_get_schedule_status_not_installed_includes_plan(tmp_path, monkeypatch):
    paths = AppPaths.create(tmp_path / "data dir").ensure()
    config = load_config(paths, create=True)
    config.fetch_interval_minutes = 20

    monkeypatch.setattr(scheduler, "_systemd_dir", lambda: tmp_path / "missing")
    monkeypatch.setattr(scheduler, "os", SimpleNamespace(name="posix", path=os.path))

    info = scheduler.get_schedule_status(paths, config)

    assert info.installed is False
    assert info.platform == "linux"
    assert info.config_interval_minutes == 20
    assert info.interval_mismatch is False
    assert info.path_mismatch is False
    assert scheduler.SYSTEMD_SERVICE in info.plan_text
    assert scheduler.SYSTEMD_TIMER in info.plan_text
    assert "*/20 * * * *" in info.plan_text


def test_linux_get_schedule_status_detects_interval_and_path_mismatch(
    tmp_path, monkeypatch
):
    paths = AppPaths.create(tmp_path / "new data").ensure()
    config = load_config(paths, create=True)
    config.fetch_interval_minutes = 15

    unit_dir = tmp_path / "systemd"
    unit_dir.mkdir()
    (unit_dir / scheduler.SYSTEMD_TIMER).write_text(
        "[Timer]\nOnUnitActiveSec=30min\n",
        encoding="utf-8",
    )
    (unit_dir / scheduler.SYSTEMD_SERVICE).write_text(
        '[Service]\nWorkingDirectory="/old/data"\n'
        'ExecStart="/old/js" "--data-dir" "/old/data" "fetch"\n',
        encoding="utf-8",
    )

    def fake_systemctl(*args: str):
        if args == ("is-active", scheduler.SYSTEMD_TIMER):
            return subprocess.CompletedProcess(list(args), 0, stdout="active\n", stderr="")
        if args[0] == "show":
            return subprocess.CompletedProcess(
                list(args),
                0,
                stdout="LastTriggerUSec=Mon 2026-12-23 04:00:00 UTC\nNextElapseUSecRealtime=Mon 2026-12-23 04:30:00 UTC\n",
                stderr="",
            )
        return subprocess.CompletedProcess(list(args), 0, stdout="enabled\n", stderr="")

    monkeypatch.setattr(scheduler, "_systemd_dir", lambda: unit_dir)
    monkeypatch.setattr(scheduler, "_run_systemctl", fake_systemctl)
    monkeypatch.setattr(scheduler, "os", SimpleNamespace(name="posix", path=os.path))

    info = scheduler.get_schedule_status(paths, config)

    assert info.installed is True
    assert info.platform == "linux"
    assert info.executable_path == "/old/js"
    assert info.data_dir_path == "/old/data"
    assert info.installed_interval_minutes == 30
    assert info.config_interval_minutes == 15
    assert info.interval_mismatch is True
    assert info.path_mismatch is True
    assert info.state == "active"
    assert info.last_run_at == "Mon 2026-12-23 04:00:00 UTC"
    assert info.next_run_at == "Mon 2026-12-23 04:30:00 UTC"
    assert "OnUnitActiveSec=30min" in info.plan_text
    assert "Cron alternative:" in info.plan_text


def test_linux_frozen_desktop_fetch_command_prefers_sibling_js(tmp_path, monkeypatch):
    bundle = tmp_path / "JobScraper"
    bundle.mkdir()
    desktop_bin = bundle / "JobScraperDesktop"
    js_bin = bundle / "js"
    desktop_bin.write_bytes(b"")
    js_bin.write_bytes(b"")
    paths = AppPaths.create(tmp_path / "data").ensure()

    monkeypatch.setattr(scheduler, "os", SimpleNamespace(name="posix", path=os.path))
    monkeypatch.setattr(scheduler.sys, "frozen", True, raising=False)
    monkeypatch.setattr(scheduler.sys, "executable", str(desktop_bin))

    executable, arguments = scheduler.fetch_command(paths)

    assert executable == str(js_bin)
    assert arguments == ["--data-dir", str(paths.root), "fetch"]

    js_bin.unlink()
    fallback_exe, fallback_args = scheduler.fetch_command(paths)
    assert fallback_exe == str(desktop_bin)
    assert fallback_args == ["--data-dir", str(paths.root), "fetch"]


@windows_only
def test_windows_frozen_desktop_fetch_command_prefers_jsw_then_js(tmp_path, monkeypatch):
    bundle = tmp_path / "JobScraper"
    bundle.mkdir()
    desktop_exe = bundle / "JobScraperDesktop.exe"
    js_exe = bundle / "js.exe"
    jsw_exe = bundle / "jsw.exe"
    desktop_exe.write_bytes(b"")
    js_exe.write_bytes(b"")
    jsw_exe.write_bytes(b"")
    paths = AppPaths.create(tmp_path / "data").ensure()

    monkeypatch.setattr(scheduler.sys, "frozen", True, raising=False)
    monkeypatch.setattr(scheduler.sys, "executable", str(desktop_exe))

    executable, arguments = scheduler.fetch_command(paths)
    assert executable == str(jsw_exe)
    assert arguments == ["--data-dir", str(paths.root), "fetch"]

    jsw_exe.unlink()
    fallback_exe, fallback_args = scheduler.fetch_command(paths)
    assert fallback_exe == str(js_exe)
    assert fallback_args == ["--data-dir", str(paths.root), "fetch"]
