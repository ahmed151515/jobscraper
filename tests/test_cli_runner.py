from __future__ import annotations

import os
import subprocess
from pathlib import Path

from jobscraper.cli_runner import CommandResult, find_executable, run_cli_command


def test_run_cli_command_injectable_runner_uses_empty_temp_cwd():
    captured: dict = {}

    def fake_runner(argv, *, stdin_text, timeout, env, cwd):
        captured["argv"] = argv
        captured["stdin_text"] = stdin_text
        captured["timeout"] = timeout
        captured["env"] = env
        captured["cwd"] = cwd
        captured["cwd_exists"] = Path(cwd).is_dir()
        captured["cwd_empty"] = list(Path(cwd).iterdir()) == []
        return CommandResult(returncode=0, stdout="ok", stderr="")

    result = run_cli_command(
        ["agent", "--flag"],
        stdin_text="hello utf8 \u2713",
        timeout=30.0,
        env={"FOO": "bar"},
        runner=fake_runner,
    )

    assert result == CommandResult(returncode=0, stdout="ok", stderr="", timed_out=False)
    assert captured["argv"] == ["agent", "--flag"]
    assert captured["stdin_text"] == "hello utf8 \u2713"
    assert captured["timeout"] == 30.0
    assert captured["env"] == {"FOO": "bar"}
    assert captured["cwd_exists"] is True
    assert captured["cwd_empty"] is True
    assert not Path(captured["cwd"]).exists()


def test_run_cli_command_popen_options_with_stdin_and_devnull():
    calls: list[dict] = []

    class FakeProc:
        pid = 4321
        returncode = 0

        def __init__(self, argv, **kwargs):
            calls.append({"argv": argv, "kwargs": kwargs, "proc": self})
            self.input_seen = None
            self.timeout_seen = None

        def communicate(self, input=None, timeout=None):
            self.input_seen = input
            self.timeout_seen = timeout
            return "out", "err"

    res1 = run_cli_command(
        ["tool", "run"],
        stdin_text="payload",
        timeout=15.0,
        env={"A": "1"},
        popen_factory=FakeProc,
    )
    assert res1 == CommandResult(returncode=0, stdout="out", stderr="err", timed_out=False)
    k1 = calls[0]["kwargs"]
    assert k1["shell"] is False
    assert k1["stdin"] is subprocess.PIPE
    assert k1["stdout"] is subprocess.PIPE
    assert k1["stderr"] is subprocess.PIPE
    assert k1["encoding"] == "utf-8"
    assert k1["errors"] == "replace"
    assert k1["env"] == {"A": "1"}
    if os.name == "nt":
        assert k1["creationflags"] == subprocess.CREATE_NO_WINDOW
    else:
        assert k1["start_new_session"] is True
    assert calls[0]["proc"].input_seen == "payload"
    assert calls[0]["proc"].timeout_seen == 15.0

    res2 = run_cli_command(["tool", "version"], popen_factory=FakeProc)
    assert res2.returncode == 0
    k2 = calls[1]["kwargs"]
    assert k2["stdin"] is subprocess.DEVNULL
    assert k2["stderr"] is subprocess.PIPE
    assert calls[1]["proc"].input_seen is None


def test_run_cli_command_timeout_kills_process_tree(monkeypatch):
    kill_calls: list[tuple[list[str], dict]] = []

    def fake_run(cmd, **kwargs):
        kill_calls.append((cmd, kwargs))

    monkeypatch.setattr("jobscraper.cli_runner.subprocess.run", fake_run)

    class HangingProc:
        pid = 9876
        returncode = None

        def __init__(self, argv, **kwargs):
            self.calls = 0

        def communicate(self, input=None, timeout=None):
            self.calls += 1
            if self.calls == 1:
                raise subprocess.TimeoutExpired(cmd="hang", timeout=timeout)
            self.returncode = -9
            return "partial", "err-partial"

        def kill(self):
            self.returncode = -9

    result = run_cli_command(["hang"], timeout=1.5, popen_factory=HangingProc)

    assert result.timed_out is True
    assert result.stdout == "partial"
    assert result.stderr == "err-partial"
    if os.name == "nt":
        assert len(kill_calls) == 1
        cmd, kwargs = kill_calls[0]
        assert cmd == ["taskkill", "/T", "/F", "/PID", "9876"]
        assert kwargs["creationflags"] == subprocess.CREATE_NO_WINDOW


def test_find_executable_explicit_path_and_wrapper_filtering(tmp_path: Path, monkeypatch):
    exe = tmp_path / "agent.exe"
    exe.write_bytes(b"bin")
    cmd = tmp_path / "agent.cmd"
    cmd.write_text("@echo off\r\n", encoding="utf-8")
    ps1 = tmp_path / "agent.ps1"
    ps1.write_text("Write-Output hi\n", encoding="utf-8")
    bat = tmp_path / "agent.bat"
    bat.write_text("@echo off\r\n", encoding="utf-8")

    # Explicit valid path wins
    assert find_executable(str(exe), ("agent",)) == exe

    # Explicit missing path returns None without falling back to PATH/fallbacks
    monkeypatch.setenv("PATH", str(tmp_path))
    assert find_executable(str(tmp_path / "missing.exe"), ("agent",), (exe,)) is None

    if os.name == "nt":
        # Explicit wrapper skipped when skip_wrappers=True, allowed when False
        for wrapper in (cmd, ps1, bat):
            assert find_executable(str(wrapper), ("agent",)) is None
            assert find_executable(str(wrapper), ("agent",), skip_wrappers=False) == wrapper

        # PATH scan skips wrapper dir and finds native exe in fallback dir
        wrapper_dir = tmp_path / "wrappers"
        wrapper_dir.mkdir()
        (wrapper_dir / "tool.cmd").write_text("@echo off\r\n", encoding="utf-8")
        native_dir = tmp_path / "native"
        native_dir.mkdir()
        native_exe = native_dir / "tool.exe"
        native_exe.write_bytes(b"bin")
        monkeypatch.setenv("PATH", str(wrapper_dir))
        assert find_executable("", ("tool",), (native_exe,)) == native_exe
        assert find_executable("", ("tool",), (native_exe,), skip_wrappers=False) == wrapper_dir / "tool.cmd"
    else:
        exe.chmod(0o755)
        assert find_executable("", ("agent.exe",)) == exe
