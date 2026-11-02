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
    assert scheduler.fetch_command(paths)[0] in output
    assert (
        "Config says 15 minutes; installed task uses 30. "
        "Run `js schedule install`."
    ) in output
