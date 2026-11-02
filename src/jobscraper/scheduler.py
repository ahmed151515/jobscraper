"""Native scheduler integration for `js schedule`."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

from .config import Config
from .paths import AppPaths

TASK_NAME = "Job Scraper Fetch"
SYSTEMD_SERVICE = "jobscraper-fetch.service"
SYSTEMD_TIMER = "jobscraper-fetch.timer"


class SchedulerError(RuntimeError):
    pass


def fetch_command(paths: AppPaths) -> tuple[str, list[str]]:
    data_args = ["--data-dir", str(paths.root)]
    if getattr(sys, "frozen", False):
        return str(Path(sys.executable)), [*data_args, "fetch"]
    executable = Path(sys.executable)
    if os.name == "nt":
        pythonw = executable.with_name("pythonw.exe")
        if pythonw.exists():
            executable = pythonw
    return str(executable), ["-m", "jobscraper", *data_args, "fetch"]


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _powershell(script: str) -> str:
    executable = shutil.which("powershell") or shutil.which("pwsh")
    if not executable:
        raise SchedulerError("PowerShell was not found")
    result = subprocess.run(
        [
            executable,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            script,
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SchedulerError(
            (result.stderr or result.stdout or "PowerShell failed").strip()
        )
    return result.stdout.strip()


def _windows_install_script(paths: AppPaths, interval: int) -> str:
    executable, arguments = fetch_command(paths)
    argument_line = subprocess.list2cmdline(arguments)
    action = (
        f"$action = New-ScheduledTaskAction -Execute {_ps_quote(executable)}"
        f" -Argument {_ps_quote(argument_line)}"
        f" -WorkingDirectory {_ps_quote(str(paths.root))}"
    )
    return "\n".join(
        [
            action,
            "$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) "
            f"-RepetitionInterval (New-TimeSpan -Minutes {int(interval)}) "
            "-RepetitionDuration (New-TimeSpan -Days 3650)",
            "$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable "
            "-MultipleInstances IgnoreNew -Hidden",
            f"Register-ScheduledTask -TaskName {_ps_quote(TASK_NAME)} "
            "-Action $action -Trigger $trigger -Settings $settings -Force | Out-Null",
            "Write-Output 'installed'",
        ]
    )


def _windows_status_script() -> str:
    return "\n".join(
        [
            f"$task = Get-ScheduledTask -TaskName {_ps_quote(TASK_NAME)} "
            "-ErrorAction SilentlyContinue",
            "if ($null -eq $task) { Write-Output 'installed=false'; exit 0 }",
            f"$info = Get-ScheduledTaskInfo -TaskName {_ps_quote(TASK_NAME)}",
            f"$xml = Export-ScheduledTask -TaskName {_ps_quote(TASK_NAME)}",
            "Write-Output 'installed=true'",
            "Write-Output \"state=$($task.State)\"",
            "Write-Output \"last_run=$($info.LastRunTime)\"",
            "Write-Output \"next_run=$($info.NextRunTime)\"",
            "Write-Output \"last_result=$($info.LastTaskResult)\"",
            "$match = [regex]::Match($xml, '<Interval>PT(\\d+)M</Interval>')",
            "if ($match.Success) { Write-Output \"interval_minutes=$($match.Groups[1].Value)\" }",
            "$commandMatch = [regex]::Match($xml, '<Command>(.*?)</Command>')",
            "$argumentMatch = [regex]::Match($xml, '<Arguments>(.*?)</Arguments>')",
            "if ($commandMatch.Success) {",
            "  $command = [System.Net.WebUtility]::HtmlDecode($commandMatch.Groups[1].Value)",
            "  if ($argumentMatch.Success) {",
            "    $command += ' ' + [System.Net.WebUtility]::HtmlDecode($argumentMatch.Groups[1].Value)",
            "  }",
            "  Write-Output \"command=$command\"",
            "}",
        ]
    )


def _windows_task_xml(paths: AppPaths, interval: int) -> str:
    executable, arguments = fetch_command(paths)
    command = escape(executable)
    argument_line = escape(subprocess.list2cmdline(arguments))
    working_directory = escape(str(paths.root))
    return "\n".join(
        [
            '<?xml version="1.0" encoding="UTF-16"?>',
            '<Task version="1.2" '
            'xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">',
            "  <RegistrationInfo>",
            "    <Author>Job Scraper</Author>",
            "    <Description>Fetch Job Scraper Channel Posts</Description>",
            "  </RegistrationInfo>",
            "  <Triggers>",
            "    <CalendarTrigger>",
            "      <StartBoundary>2026-01-01T00:00:00</StartBoundary>",
            "      <Enabled>true</Enabled>",
            "      <ScheduleByDay>",
            "        <DaysInterval>1</DaysInterval>",
            "      </ScheduleByDay>",
            "      <Repetition>",
            f"        <Interval>PT{int(interval)}M</Interval>",
            "        <StopAtDurationEnd>false</StopAtDurationEnd>",
            "      </Repetition>",
            "    </CalendarTrigger>",
            "  </Triggers>",
            "  <Principals>",
            '    <Principal id="Author">',
            "      <LogonType>InteractiveToken</LogonType>",
            "      <RunLevel>LeastPrivilege</RunLevel>",
            "    </Principal>",
            "  </Principals>",
            "  <Settings>",
            "    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>",
            "    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>",
            "    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>",
            "    <AllowHardTerminate>true</AllowHardTerminate>",
            "    <StartWhenAvailable>true</StartWhenAvailable>",
            "    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>",
            "    <IdleSettings>",
            "      <StopOnIdleEnd>false</StopOnIdleEnd>",
            "      <RestartOnIdle>false</RestartOnIdle>",
            "    </IdleSettings>",
            "    <AllowStartOnDemand>true</AllowStartOnDemand>",
            "    <Enabled>true</Enabled>",
            "    <Hidden>true</Hidden>",
            "    <RunOnlyIfIdle>false</RunOnlyIfIdle>",
            "    <WakeToRun>false</WakeToRun>",
            "    <ExecutionTimeLimit>PT1H</ExecutionTimeLimit>",
            "    <Priority>7</Priority>",
            "  </Settings>",
            '  <Actions Context="Author">',
            "    <Exec>",
            f"      <Command>{command}</Command>",
            f"      <Arguments>{argument_line}</Arguments>",
            f"      <WorkingDirectory>{working_directory}</WorkingDirectory>",
            "    </Exec>",
            "  </Actions>",
            "</Task>",
        ]
    )


def _windows_remove_script() -> str:
    return "\n".join(
        [
            f"$task = Get-ScheduledTask -TaskName {_ps_quote(TASK_NAME)} "
            "-ErrorAction SilentlyContinue",
            "if ($null -eq $task) { Write-Output 'not_installed'; exit 0 }",
            f"Unregister-ScheduledTask -TaskName {_ps_quote(TASK_NAME)} "
            "-Confirm:$false -ErrorAction Stop",
            "Write-Output 'removed'",
        ]
    )


def _systemd_dir() -> Path:
    return Path.home() / ".config" / "systemd" / "user"


def _systemd_service_text(paths: AppPaths) -> str:
    executable, arguments = fetch_command(paths)
    exec_start = " ".join([_systemd_quote(executable), *map(_systemd_quote, arguments)])
    return "\n".join(
        [
            "[Unit]",
            "Description=Job Scraper Fetch",
            "After=network-online.target",
            "",
            "[Service]",
            "Type=oneshot",
            f"WorkingDirectory={_systemd_quote(str(paths.root))}",
            f"ExecStart={exec_start}",
            "",
        ]
    )


def _systemd_timer_text(interval: int) -> str:
    return "\n".join(
        [
            "[Unit]",
            "Description=Job Scraper Fetch Timer",
            "",
            "[Timer]",
            "OnBootSec=2min",
            f"OnUnitActiveSec={int(interval)}min",
            "Persistent=true",
            "",
            "[Install]",
            "WantedBy=timers.target",
            "",
        ]
    )


def _systemd_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _run_systemctl(*args: str) -> subprocess.CompletedProcess[str]:
    executable = shutil.which("systemctl")
    if not executable:
        raise SchedulerError("systemctl was not found")
    return subprocess.run(
        [executable, "--user", *args],
        capture_output=True,
        text=True,
    )


def install(paths: AppPaths, config: Config) -> str:
    interval = config.fetch_interval_minutes
    if os.name == "nt":
        _powershell(_windows_install_script(paths, interval))
        return f"Installed `{TASK_NAME}` every {interval} minutes."
    if not shutil.which("systemctl"):
        raise SchedulerError(
            "systemd is not available. Use the cron line from `js schedule print`."
        )
    unit_dir = _systemd_dir()
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / SYSTEMD_SERVICE).write_text(
        _systemd_service_text(paths), encoding="utf-8"
    )
    (unit_dir / SYSTEMD_TIMER).write_text(
        _systemd_timer_text(interval), encoding="utf-8"
    )
    result = _run_systemctl("daemon-reload")
    if result.returncode != 0:
        raise SchedulerError(result.stderr.strip() or "systemctl daemon-reload failed")
    result = _run_systemctl("enable", "--now", SYSTEMD_TIMER)
    if result.returncode != 0:
        raise SchedulerError(result.stderr.strip() or "systemctl enable failed")
    return f"Installed `{SYSTEMD_TIMER}` every {interval} minutes."


def status(paths: AppPaths, config: Config) -> str:
    interval = config.fetch_interval_minutes
    if os.name == "nt":
        output = _powershell(_windows_status_script())
        lines = [line for line in output.splitlines() if line.strip()]
        if "installed=false" in lines:
            return (
                f"Schedule: not installed. Config interval: {interval} minutes.\n"
                "Run `js schedule install` to create it."
            )
        installed_interval = ""
        for line in lines:
            if line.startswith("interval_minutes="):
                installed_interval = line.split("=", 1)[1]
        result = ["Schedule: installed", *lines, f"config_interval_minutes={interval}"]
        if installed_interval and installed_interval != str(interval):
            result.append(
                f"Config says {interval} minutes; installed task uses "
                f"{installed_interval}. Run `js schedule install`."
            )
        return "\n".join(result)

    timer = _systemd_dir() / SYSTEMD_TIMER
    if not timer.exists():
        return (
            f"Schedule: not installed. Config interval: {interval} minutes.\n"
            "Run `js schedule install` to create it."
        )
    enabled = _run_systemctl("is-enabled", SYSTEMD_TIMER)
    active = _run_systemctl("is-active", SYSTEMD_TIMER)
    timer_text = timer.read_text(encoding="utf-8")
    match = re.search(
        r"^OnUnitActiveSec=(\d+)min\s*$", timer_text, re.MULTILINE
    )
    installed_interval = match.group(1) if match else "unknown"
    executable, arguments = fetch_command(paths)
    command = shlex.join([executable, *arguments])
    result = [
        "Schedule: installed",
        f"timer={timer}",
        f"enabled={(enabled.stdout or enabled.stderr).strip()}",
        f"active={(active.stdout or active.stderr).strip()}",
        f"interval_minutes={installed_interval}",
        f"config_interval_minutes={interval}",
        f"command={command}",
    ]
    if installed_interval != "unknown" and installed_interval != str(interval):
        result.append(
            f"Config says {interval} minutes; installed task uses "
            f"{installed_interval}. Run `js schedule install`."
        )
    return "\n".join(result)


def print_plan(paths: AppPaths, config: Config) -> str:
    interval = config.fetch_interval_minutes
    if os.name == "nt":
        return _windows_task_xml(paths, interval)
    executable, arguments = fetch_command(paths)
    exec_start = " ".join([_systemd_quote(executable), *map(_systemd_quote, arguments)])
    return "\n\n".join(
        [
            f"# {SYSTEMD_SERVICE}\n{_systemd_service_text(paths)}",
            f"# {SYSTEMD_TIMER}\n{_systemd_timer_text(interval)}",
            "# Enable with:\n"
            "systemctl --user daemon-reload\n"
            f"systemctl --user enable --now {SYSTEMD_TIMER}",
            "# Cron alternative:\n"
            f"*/{interval} * * * * cd {paths.root} && {exec_start}",
        ]
    )


def remove(paths: AppPaths) -> str:
    if os.name == "nt":
        output = _powershell(_windows_remove_script())
        if "not_installed" in output:
            return "Schedule: not installed."
        return "Schedule removed."
    timer = _systemd_dir() / SYSTEMD_TIMER
    service = _systemd_dir() / SYSTEMD_SERVICE
    if not timer.exists() and not service.exists():
        return "Schedule: not installed."
    _run_systemctl("disable", "--now", SYSTEMD_TIMER)
    timer.unlink(missing_ok=True)
    service.unlink(missing_ok=True)
    _run_systemctl("daemon-reload")
    return "Schedule removed."
