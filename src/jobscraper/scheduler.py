"""Native scheduler integration for `js schedule`."""

from __future__ import annotations

import html
import os
import re
import shlex
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from .config import Config
from .paths import AppPaths

TASK_NAME = "Job Scraper Fetch"
SYSTEMD_SERVICE = "jobscraper-fetch.service"
SYSTEMD_TIMER = "jobscraper-fetch.timer"
_XML_BEGIN = "---XML-BEGIN---"
_XML_END = "---XML-END---"


@dataclass(frozen=True)
class ScheduleStatus:
    installed: bool
    platform: str
    executable_path: str | None = None
    data_dir_path: str | None = None
    installed_interval_minutes: int | None = None
    config_interval_minutes: int = 0
    interval_mismatch: bool = False
    path_mismatch: bool = False
    state: str | None = None
    last_run_at: str | None = None
    last_run_result: str | None = None
    next_run_at: str | None = None
    command: str | None = None
    plan_text: str = ""


class SchedulerError(RuntimeError):
    pass


def fetch_command(paths: AppPaths) -> tuple[str, list[str]]:
    data_args = ["--data-dir", str(paths.root)]
    if getattr(sys, "frozen", False):
        executable = Path(sys.executable)
        if os.name == "nt":
            for name in ("jsw.exe", "js.exe"):
                candidate = executable.with_name(name)
                if candidate.exists():
                    executable = candidate
                    break
        else:
            candidate = executable.with_name("js")
            if candidate.exists():
                executable = candidate
        return str(executable), [*data_args, "fetch"]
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
    kwargs = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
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
        **kwargs,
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


def _windows_status_script(*, include_xml: bool = False) -> str:
    lines = [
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
    if include_xml:
        lines.extend(
            [
                f"Write-Output '{_XML_BEGIN}'",
                "Write-Output $xml",
                f"Write-Output '{_XML_END}'",
            ]
        )
    return "\n".join(lines)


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
    service = _systemd_dir() / SYSTEMD_SERVICE
    command = "unknown"
    if service.exists():
        service_text = service.read_text(encoding="utf-8")
        match = re.search(r"^ExecStart=(.*)$", service_text, re.MULTILINE)
        if match:
            command = match.group(1).strip()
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


def _normalize_path_for_compare(value: str) -> str:
    normalized = os.path.normpath(value.strip().strip('"'))
    if os.name == "nt":
        normalized = os.path.normcase(normalized)
    return normalized


def _paths_equal(installed: str | None, expected: str) -> bool:
    if not installed:
        return False
    return _normalize_path_for_compare(installed) == _normalize_path_for_compare(expected)


def _extract_data_dir_from_args(args_text: str | None) -> str | None:
    if not args_text:
        return None
    quoted = re.search(r'--data-dir\s+"([^"]+)"', args_text)
    if quoted:
        return quoted.group(1)
    single_quoted = re.search(r"--data-dir\s+'([^']+)'", args_text)
    if single_quoted:
        return single_quoted.group(1)
    unquoted = re.search(r"--data-dir\s+(.+?)(?:\s+--|\s+fetch(?:\s|$)|$)", args_text)
    if unquoted:
        return unquoted.group(1).strip()
    return None


def _parse_windows_xml(
    xml_text: str,
) -> tuple[str | None, str | None, int | None]:
    exe: str | None = None
    args: str | None = None
    interval: int | None = None
    if xml_text.strip():
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError:
            cmd_match = re.search(r"<Command>(.*?)</Command>", xml_text, re.DOTALL)
            if cmd_match:
                exe = html.unescape(cmd_match.group(1)).strip().strip('"') or None
            arg_match = re.search(r"<Arguments>(.*?)</Arguments>", xml_text, re.DOTALL)
            if arg_match:
                args = html.unescape(arg_match.group(1)).strip() or None
            int_match = re.search(r"<Interval>PT(\d+)M</Interval>", xml_text)
            if int_match:
                interval = int(int_match.group(1))
        else:
            for elem in root.iter():
                tag = elem.tag.rsplit("}", 1)[-1]
                text = (elem.text or "").strip()
                if tag == "Command" and exe is None and text:
                    exe = text.strip('"') or None
                elif tag == "Arguments" and args is None and text:
                    args = text
                elif tag == "Interval" and interval is None and text:
                    match = re.fullmatch(r"PT(\d+)M", text)
                    if match:
                        interval = int(match.group(1))
    data_dir = _extract_data_dir_from_args(args)
    return exe, data_dir, interval


def _split_command_fallback(command: str | None) -> tuple[str | None, str | None]:
    if not command:
        return None, None
    data_dir = _extract_data_dir_from_args(command)
    marker_match = re.search(r"\s--data-dir\b", command)
    if marker_match:
        exe = command[: marker_match.start()].strip().strip('"') or None
        return exe, data_dir
    return command.strip().strip('"') or None, data_dir


def _parse_systemd_exec_start(exec_start: str | None) -> tuple[str | None, str | None]:
    if not exec_start:
        return None, None
    try:
        tokens = shlex.split(exec_start, posix=True)
    except ValueError:
        return _split_command_fallback(exec_start)
    if not tokens:
        return None, None
    exe = tokens[0]
    data_dir: str | None = None
    for index, token in enumerate(tokens):
        if token == "--data-dir" and index + 1 < len(tokens):
            data_dir = tokens[index + 1]
            break
        if token.startswith("--data-dir="):
            data_dir = token.split("=", 1)[1]
            break
    return exe, data_dir


def _parse_int(value: str | None) -> int | None:
    if not value:
        return None
    stripped = value.strip()
    return int(stripped) if stripped.isdigit() else None


def get_schedule_status(paths: AppPaths, config: Config) -> ScheduleStatus:
    """Return structured native OS schedule status and mismatch flags."""
    interval = config.fetch_interval_minutes
    expected_exe, _ = fetch_command(paths)
    expected_data = str(paths.root)

    if os.name == "nt":
        output = _powershell(_windows_status_script(include_xml=True))
        raw_xml = ""
        meta_text = output
        if _XML_BEGIN in output:
            meta_text, after_begin = output.split(_XML_BEGIN, 1)
            raw_xml = after_begin.split(_XML_END, 1)[0].strip()

        kv: dict[str, str] = {}
        for line in meta_text.splitlines():
            stripped = line.strip()
            if not stripped or "=" not in stripped:
                continue
            key, value = stripped.split("=", 1)
            kv[key.strip()] = value.strip()

        if kv.get("installed") != "true":
            return ScheduleStatus(
                installed=False,
                platform="windows",
                config_interval_minutes=interval,
                plan_text=print_plan(paths, config),
            )

        exe, data_dir, xml_interval = _parse_windows_xml(raw_xml)
        command = kv.get("command") or None
        if exe is None or data_dir is None:
            fb_exe, fb_data = _split_command_fallback(command)
            exe = exe or fb_exe
            data_dir = data_dir or fb_data
        installed_interval = xml_interval
        if installed_interval is None:
            installed_interval = _parse_int(kv.get("interval_minutes"))
        interval_mismatch = (
            installed_interval is not None and installed_interval != interval
        )
        path_mismatch = (not _paths_equal(exe, expected_exe)) or (
            not _paths_equal(data_dir, expected_data)
        )
        return ScheduleStatus(
            installed=True,
            platform="windows",
            executable_path=exe,
            data_dir_path=data_dir,
            installed_interval_minutes=installed_interval,
            config_interval_minutes=interval,
            interval_mismatch=interval_mismatch,
            path_mismatch=path_mismatch,
            state=kv.get("state") or None,
            last_run_at=kv.get("last_run") or None,
            last_run_result=kv.get("last_result") or None,
            next_run_at=kv.get("next_run") or None,
            command=command,
            plan_text=raw_xml or print_plan(paths, config),
        )

    unit_dir = _systemd_dir()
    timer = unit_dir / SYSTEMD_TIMER
    if not timer.exists():
        return ScheduleStatus(
            installed=False,
            platform="linux",
            config_interval_minutes=interval,
            plan_text=print_plan(paths, config),
        )

    timer_text = timer.read_text(encoding="utf-8")
    match = re.search(r"^OnUnitActiveSec=(\d+)min\s*$", timer_text, re.MULTILINE)
    installed_interval = int(match.group(1)) if match else None

    service = unit_dir / SYSTEMD_SERVICE
    service_text = ""
    command: str | None = None
    exe: str | None = None
    data_dir: str | None = None
    if service.exists():
        service_text = service.read_text(encoding="utf-8")
        exec_match = re.search(r"^ExecStart=(.*)$", service_text, re.MULTILINE)
        if exec_match:
            command = exec_match.group(1).strip()
            exe, data_dir = _parse_systemd_exec_start(command)
        if not data_dir:
            wd_match = re.search(r"^WorkingDirectory=(.*)$", service_text, re.MULTILINE)
            if wd_match:
                data_dir = wd_match.group(1).strip().strip('"') or None

    state: str | None = None
    last_run_at: str | None = None
    next_run_at: str | None = None
    try:
        active = _run_systemctl("is-active", SYSTEMD_TIMER)
        state = (active.stdout or active.stderr).strip() or None
        show = _run_systemctl(
            "show",
            SYSTEMD_TIMER,
            "-p",
            "LastTriggerUSec",
            "-p",
            "NextElapseUSecRealtime",
        )
        if show.returncode == 0 and show.stdout:
            for line in show.stdout.splitlines():
                if "=" not in line:
                    continue
                k, v = line.split("=", 1)
                v = v.strip()
                if not v or v.lower() == "n/a":
                    continue
                if k == "LastTriggerUSec":
                    last_run_at = v
                elif k == "NextElapseUSecRealtime":
                    next_run_at = v
    except SchedulerError:
        pass

    interval_mismatch = (
        installed_interval is not None and installed_interval != interval
    )
    path_mismatch = (not _paths_equal(exe, expected_exe)) or (
        not _paths_equal(data_dir, expected_data)
    )
    cron_exec = command or " ".join(
        [_systemd_quote(expected_exe), *map(_systemd_quote, fetch_command(paths)[1])]
    )
    plan_sections = []
    if service_text:
        plan_sections.append(f"# {SYSTEMD_SERVICE}\n{service_text}")
    plan_sections.append(f"# {SYSTEMD_TIMER}\n{timer_text}")
    plan_sections.append(
        "# Cron alternative:\n"
        f"*/{installed_interval or interval} * * * * cd {data_dir or expected_data} && {cron_exec}"
    )

    return ScheduleStatus(
        installed=True,
        platform="linux",
        executable_path=exe,
        data_dir_path=data_dir,
        installed_interval_minutes=installed_interval,
        config_interval_minutes=interval,
        interval_mismatch=interval_mismatch,
        path_mismatch=path_mismatch,
        state=state,
        last_run_at=last_run_at,
        last_run_result=None,
        next_run_at=next_run_at,
        command=command,
        plan_text="\n\n".join(plan_sections),
    )


def print_plan(paths: AppPaths, config: Config) -> str:
    interval = config.fetch_interval_minutes
    if os.name == "nt":
        return _windows_install_script(paths, interval)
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
