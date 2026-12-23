from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from jobscraper.ai import (
    CLASSIFICATION_JSON_SCHEMA,
    SYSTEM_INSTRUCTION,
    AIConfig,
    AIError,
    AIFatalError,
    AITimeoutError,
)
from jobscraper.cli_runner import CommandResult
from jobscraper.models import AIResult
from jobscraper.presets.claude import (
    CLAUDE_ISOLATION,
    ClaudeCLIClient,
    resolve_claude_binary,
)
from jobscraper.presets.codex import (
    CODEX_ISOLATION,
    CODEX_ISOLATION_NOTE,
    CodexCLIClient,
    codex_env_with_rg,
    resolve_codex_binary,
)


def _config(
    *,
    backend: str = "claude",
    model: str = "",
    binary_path: str = "",
    criteria: str = "Backend Python roles only",
    timeout: float = 45.0,
) -> AIConfig:
    return AIConfig(
        base_url="",
        model=model,
        criteria=criteria,
        timeout=timeout,
        backend=backend,
        binary_path=binary_path,
    )


def _sample_posts() -> list[dict]:
    return [
        {"hash": "h1", "content": "Hiring Senior Python Engineer"},
        {"hash": "h2", "content": "Selling used sofa"},
    ]


def test_isolation_constants():
    assert CLAUDE_ISOLATION == "zero-tool"
    assert CODEX_ISOLATION == "best-effort"
    assert "read-only" in CODEX_ISOLATION_NOTE
    assert "unelevated" in CODEX_ISOLATION_NOTE


def test_resolve_claude_binary_order_and_wrappers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    explicit = tmp_path / "custom" / "claude.exe"
    explicit.parent.mkdir(parents=True)
    explicit.write_bytes(b"bin")

    path_dir = tmp_path / "path"
    path_dir.mkdir()
    path_cmd = path_dir / "claude.cmd"
    path_cmd.write_text("@echo off\r\n", encoding="utf-8")
    path_ps1 = path_dir / "claude.ps1"
    path_ps1.write_text("Write-Output hi\n", encoding="utf-8")
    path_bat = path_dir / "claude.bat"
    path_bat.write_text("@echo off\r\n", encoding="utf-8")

    home = tmp_path / "home"
    fallback = home / ".local" / "bin" / "claude.exe"
    fallback.parent.mkdir(parents=True)
    fallback.write_bytes(b"bin")
    if os.name != "nt":
        explicit.chmod(0o755)
        fallback.chmod(0o755)

    monkeypatch.setenv("PATH", str(path_dir))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))

    # Explicit binary wins over PATH and fallback.
    assert resolve_claude_binary(str(explicit)) == explicit
    # Missing explicit path fails closed instead of falling back.
    assert resolve_claude_binary(str(tmp_path / "missing.exe")) is None

    if os.name == "nt":
        # Explicit wrappers are skipped on Windows.
        assert resolve_claude_binary(str(path_cmd)) is None
        assert resolve_claude_binary(str(path_ps1)) is None
        assert resolve_claude_binary(str(path_bat)) is None
        # PATH containing only wrappers falls back to %USERPROFILE%\.local\bin\claude.exe.
        assert resolve_claude_binary("") == fallback
        # Native exe on PATH wins over fallback.
        path_exe = path_dir / "claude.exe"
        path_exe.write_bytes(b"bin")
        assert resolve_claude_binary("") == path_exe
    else:
        assert resolve_claude_binary("") == fallback


def test_claude_missing_binary_raises_fatal():
    with pytest.raises(AIFatalError, match="(?i)claude"):
        ClaudeCLIClient(_config(backend="claude"), resolver=lambda _p: None)


def test_claude_empty_posts_returns_empty_without_spawning(tmp_path: Path):
    exe = tmp_path / "claude.exe"
    exe.write_bytes(b"bin")
    called = False

    def runner(argv, *, stdin_text, timeout, env, cwd):
        nonlocal called
        called = True
        raise AssertionError("Should not spawn for empty posts")

    client = ClaudeCLIClient(
        _config(backend="claude"),
        runner=runner,
        resolver=lambda _p: exe,
    )
    assert client.classify_batch([]) == []
    assert called is False


def test_claude_argv_stdin_and_structured_output(tmp_path: Path):
    exe = tmp_path / "claude.exe"
    exe.write_bytes(b"bin")
    captured: dict = {}

    def runner(argv, *, stdin_text, timeout, env, cwd):
        captured["argv"] = argv
        captured["stdin_text"] = stdin_text
        captured["timeout"] = timeout
        captured["cwd_empty"] = list(Path(cwd).iterdir()) == []
        envelope = {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "structured_output": {
                "results": [
                    {"index": 1, "match": True, "reason": "Python backend"},
                    {"index": 2, "match": False, "reason": "Not a job"},
                ]
            },
            "result": "ignored when structured_output present",
        }
        return CommandResult(returncode=0, stdout=json.dumps(envelope), stderr="")

    client = ClaudeCLIClient(
        _config(backend="claude", model="sonnet", timeout=120.0),
        runner=runner,
        resolver=lambda _p: exe,
    )
    results = client.classify_batch(_sample_posts())

    assert results == [
        AIResult(match=True, reason="Python backend"),
        AIResult(match=False, reason="Not a job"),
    ]
    expected_schema = json.dumps(CLASSIFICATION_JSON_SCHEMA, separators=(",", ":"))
    assert captured["argv"] == [
        str(exe),
        "-p",
        "--output-format",
        "json",
        "--json-schema",
        expected_schema,
        "--tools",
        "",
        "--strict-mcp-config",
        "--permission-mode",
        "dontAsk",
        "--no-session-persistence",
        "--bare",
        "--model",
        "sonnet",
    ]
    forbidden = {"--dangerously-skip-permissions", "--auto", "bypassPermissions"}
    assert forbidden.isdisjoint(captured["argv"])
    assert captured["stdin_text"].startswith(SYSTEM_INSTRUCTION + "\n\n")
    assert "Hiring Senior Python Engineer" in captured["stdin_text"]
    assert captured["timeout"] == 120.0
    assert captured["cwd_empty"] is True


def test_claude_omits_model_when_blank_and_falls_back_to_result_text(tmp_path: Path):
    exe = tmp_path / "claude.exe"
    exe.write_bytes(b"bin")
    captured: dict = {}

    def runner(argv, *, stdin_text, timeout, env, cwd):
        captured["argv"] = argv
        inner = json.dumps(
            {
                "results": [
                    {"index": 1, "match": True, "reason": "From result field"},
                ]
            }
        )
        envelope = {"is_error": False, "result": f"```json\n{inner}\n```"}
        return CommandResult(returncode=0, stdout=json.dumps(envelope), stderr="")

    client = ClaudeCLIClient(
        _config(backend="claude", model="   "),
        runner=runner,
        resolver=lambda _p: exe,
    )
    results = client.classify_batch([_sample_posts()[0]])

    assert "--model" not in captured["argv"]
    assert results == [AIResult(match=True, reason="From result field")]


def test_claude_timeout_raises_ai_timeout_error(tmp_path: Path):
    exe = tmp_path / "claude.exe"
    exe.write_bytes(b"bin")

    def runner(argv, *, stdin_text, timeout, env, cwd):
        return CommandResult(returncode=-1, stdout="", stderr="", timed_out=True)

    client = ClaudeCLIClient(
        _config(backend="claude", timeout=10.0),
        runner=runner,
        resolver=lambda _p: exe,
    )
    with pytest.raises(AITimeoutError, match="10"):
        client.classify_batch(_sample_posts())


@pytest.mark.parametrize(
    ("returncode", "stdout", "stderr", "expected_exc"),
    [
        (1, "", "Error: Not logged in. Please run claude auth login", AIFatalError),
        (1, json.dumps({"is_error": True, "result": "HTTP 429 usage_limit_reached"}), "", AIFatalError),
        (0, json.dumps({"is_error": True, "result": "Rate limit exceeded"}), "", AIFatalError),
        (1, "", "error: unknown option '--bare'", AIFatalError),
        (1, "", "Permission denied by sandbox policy", AIFatalError),
        (1, "", "Workspace is untrusted", AIFatalError),
        (1, "", "Quota exceeded for account", AIFatalError),
        (1, "", "Temporary upstream 503 service unavailable", AIError),
        (0, json.dumps({"is_error": True, "result": "Internal server error 500"}), "", AIError),
        (0, "not json at all", "", AIError),
    ],
)
def test_claude_error_classification(
    tmp_path: Path,
    returncode: int,
    stdout: str,
    stderr: str,
    expected_exc: type[Exception],
):
    exe = tmp_path / "claude.exe"
    exe.write_bytes(b"bin")

    def runner(argv, *, stdin_text, timeout, env, cwd):
        return CommandResult(returncode=returncode, stdout=stdout, stderr=stderr)

    client = ClaudeCLIClient(
        _config(backend="claude"),
        runner=runner,
        resolver=lambda _p: exe,
    )
    with pytest.raises(expected_exc) as exc_info:
        client.classify_batch(_sample_posts())
    if expected_exc is AIError:
        assert not isinstance(exc_info.value, AIFatalError)


def test_resolve_codex_binary_skips_wrappers_and_node_and_finds_vendored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    npm_dir = tmp_path / "npm"
    npm_dir.mkdir()
    codex_cmd = npm_dir / "codex.cmd"
    codex_cmd.write_text("@echo off\r\n", encoding="utf-8")
    codex_ps1 = npm_dir / "codex.ps1"
    codex_ps1.write_text("Write-Output hi\n", encoding="utf-8")
    node_exe = npm_dir / "node.exe"
    node_exe.write_bytes(b"node")

    vendored_root = (
        npm_dir
        / "node_modules"
        / "@openai"
        / "codex"
        / "node_modules"
        / "@openai"
        / "codex-win32-x64"
        / "vendor"
        / "x86_64-pc-windows-msvc"
    )
    codex_exe = vendored_root / "codex" / "codex.exe"
    codex_exe.parent.mkdir(parents=True)
    codex_exe.write_bytes(b"codex")
    # Decoy sibling executables that must NOT be selected.
    (vendored_root / "codex" / "codex-command-runner.exe").write_bytes(b"runner")
    rg_dir = vendored_root / "path"
    rg_dir.mkdir()
    (rg_dir / "rg.exe").write_bytes(b"rg")

    monkeypatch.setenv("PATH", str(npm_dir))
    monkeypatch.setenv("APPDATA", str(tmp_path / "empty-appdata"))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "empty-home"))

    # Explicit wrapper or node.exe fails closed.
    assert resolve_codex_binary(str(node_exe)) is None
    if os.name == "nt":
        assert resolve_codex_binary(str(codex_cmd)) is None
        assert resolve_codex_binary(str(codex_ps1)) is None
        # Explicit native binary succeeds.
        assert resolve_codex_binary(str(codex_exe)) == codex_exe
        # Discovers vendored codex.exe via sibling of codex.cmd on PATH.
        assert resolve_codex_binary("") == codex_exe

        # Discovers vendored codex.exe under APPDATA\npm when PATH is empty.
        monkeypatch.setenv("PATH", "")
        monkeypatch.setenv("APPDATA", str(tmp_path))
        assert resolve_codex_binary("") == codex_exe

        # Non-standard vendored subpath discovered via glob.
        alt_root = tmp_path / "alt"
        alt_exe = (
            alt_root
            / "npm"
            / "node_modules"
            / "@openai"
            / "codex"
            / "custom-vendor"
            / "codex.exe"
        )
        alt_exe.parent.mkdir(parents=True)
        alt_exe.write_bytes(b"codex-alt")
        monkeypatch.setenv("APPDATA", str(alt_root))
        assert resolve_codex_binary("") == alt_exe


def test_codex_env_with_rg_prepends_sibling_path_dir(tmp_path: Path):
    vendor = tmp_path / "vendor" / "x86_64-pc-windows-msvc"
    codex_exe = vendor / "codex" / "codex.exe"
    codex_exe.parent.mkdir(parents=True)
    codex_exe.write_bytes(b"codex")
    rg_dir = vendor / "path"
    rg_dir.mkdir()
    (rg_dir / "rg.exe").write_bytes(b"rg")

    sys_dir = str(tmp_path / "system-bin")
    env = codex_env_with_rg(codex_exe, {"PATH": sys_dir, "KEEP": "1"})
    assert env["KEEP"] == "1"
    assert env["PATH"].split(os.pathsep)[0] == str(rg_dir)
    assert env["PATH"].split(os.pathsep)[1] == sys_dir

    # When no sibling path/ exists, PATH is left untouched.
    standalone = tmp_path / "bin" / "codex.exe"
    standalone.parent.mkdir()
    standalone.write_bytes(b"codex")
    env_plain = codex_env_with_rg(standalone, {"PATH": sys_dir})
    assert env_plain["PATH"] == sys_dir


def test_codex_missing_binary_raises_fatal():
    with pytest.raises(AIFatalError, match="(?i)codex"):
        CodexCLIClient(_config(backend="codex"), resolver=lambda _p: None)


def test_codex_empty_posts_returns_empty_without_spawning(tmp_path: Path):
    exe = tmp_path / "codex.exe"
    exe.write_bytes(b"codex")
    called = False

    def runner(argv, *, stdin_text, timeout, env, cwd):
        nonlocal called
        called = True
        raise AssertionError("Should not spawn for empty posts")

    client = CodexCLIClient(
        _config(backend="codex"),
        runner=runner,
        resolver=lambda _p: exe,
    )
    assert client.classify_batch([]) == []
    assert called is False


def test_codex_argv_temp_schema_rg_env_and_jsonl_parsing(tmp_path: Path):
    vendor = tmp_path / "vendor" / "x86_64-pc-windows-msvc"
    exe = vendor / "codex" / "codex.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"codex")
    rg_dir = vendor / "path"
    rg_dir.mkdir()
    (rg_dir / "rg.exe").write_bytes(b"rg")

    captured: dict = {}

    def runner(argv, *, stdin_text, timeout, env, cwd):
        captured["argv"] = argv
        captured["stdin_text"] = stdin_text
        captured["timeout"] = timeout
        captured["env"] = env
        captured["cwd"] = Path(cwd)
        captured["cwd_empty"] = list(Path(cwd).iterdir()) == []
        schema_idx = argv.index("--output-schema") + 1
        schema_path = Path(argv[schema_idx])
        captured["schema_path"] = schema_path
        captured["schema_outside_cwd"] = schema_path.parent != Path(cwd)
        captured["schema_json"] = json.loads(schema_path.read_text(encoding="utf-8"))

        jsonl_lines = [
            "WARNING: failed to clean up stale arg0 temp dirs",
            json.dumps({"type": "thread.started", "thread_id": "t1"}),
            json.dumps({"type": "turn.started"}),
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "id": "i1",
                        "type": "agent_message",
                        "text": json.dumps(
                            {
                                "results": [
                                    {"index": 1, "match": True, "reason": "Matches criteria"},
                                    {"index": 2, "match": False, "reason": "Furniture post"},
                                ]
                            }
                        ),
                    },
                }
            ),
            json.dumps({"type": "turn.completed", "usage": {"input_tokens": 10}}),
        ]
        return CommandResult(returncode=0, stdout="\n".join(jsonl_lines), stderr="")

    client = CodexCLIClient(
        _config(backend="codex", model="gpt-5-codex", timeout=90.0),
        runner=runner,
        resolver=lambda _p: exe,
    )
    results = client.classify_batch(_sample_posts())

    assert results == [
        AIResult(match=True, reason="Matches criteria"),
        AIResult(match=False, reason="Furniture post"),
    ]
    schema_path = captured["schema_path"]
    cwd = captured["cwd"]
    assert captured["argv"] == [
        str(exe),
        "-a",
        "never",
        "exec",
        "--skip-git-repo-check",
        "--ephemeral",
        "--ignore-user-config",
        "--ignore-rules",
        "--color",
        "never",
        "-s",
        "read-only",
        "-c",
        'web_search="disabled"',
        "-c",
        "features.shell_tool=false",
        "--output-schema",
        str(schema_path),
        "--json",
        "-C",
        str(cwd),
        "-m",
        "gpt-5-codex",
    ]
    forbidden = {"--dangerously-bypass-approvals-and-sandbox", "--auto", "--yolo"}
    assert forbidden.isdisjoint(captured["argv"])
    assert captured["cwd_empty"] is True
    assert captured["schema_outside_cwd"] is True
    assert captured["schema_json"] == CLASSIFICATION_JSON_SCHEMA
    assert not schema_path.exists()
    assert not cwd.exists()
    assert captured["env"]["PATH"].split(os.pathsep)[0] == str(rg_dir)
    assert captured["stdin_text"].startswith(SYSTEM_INSTRUCTION + "\n\n")
    assert captured["timeout"] == 90.0


def test_codex_omits_model_when_blank_and_timeout_raises(tmp_path: Path):
    exe = tmp_path / "codex.exe"
    exe.write_bytes(b"codex")
    captured: dict = {}

    def runner(argv, *, stdin_text, timeout, env, cwd):
        captured["argv"] = argv
        return CommandResult(returncode=-1, stdout="", stderr="", timed_out=True)

    client = CodexCLIClient(
        _config(backend="codex", model=""),
        runner=runner,
        resolver=lambda _p: exe,
    )
    with pytest.raises(AITimeoutError, match="45"):
        client.classify_batch(_sample_posts())
    assert "-m" not in captured["argv"]


def test_codex_fail_closed_on_shell_tool_flag_rejection_never_retries(tmp_path: Path):
    exe = tmp_path / "codex.exe"
    exe.write_bytes(b"codex")
    calls = 0

    def runner(argv, *, stdin_text, timeout, env, cwd):
        nonlocal calls
        calls += 1
        return CommandResult(
            returncode=1,
            stdout="",
            stderr="Error: unknown feature flag `features.shell_tool`",
        )

    client = CodexCLIClient(
        _config(backend="codex"),
        runner=runner,
        resolver=lambda _p: exe,
    )
    with pytest.raises(AIFatalError, match="shell_tool"):
        client.classify_batch(_sample_posts())
    assert calls == 1


@pytest.mark.parametrize(
    ("returncode", "stdout", "stderr", "expected_exc"),
    [
        (
            0,
            json.dumps({"type": "turn.failed", "error": {"message": "429 usage_limit_reached"}}),
            "",
            AIFatalError,
        ),
        (
            0,
            json.dumps({"type": "error", "message": "Not logged in. Please run codex login"}),
            "",
            AIFatalError,
        ),
        (1, "", "HTTP 401 unauthorized", AIFatalError),
        (1, "", "untrusted workspace directory", AIFatalError),
        (1, "", "error: unexpected argument '--ignore-rules'", AIFatalError),
        (1, "", "sandbox setup failed: helper_unknown_error", AIFatalError),
        (
            0,
            json.dumps({"type": "turn.failed", "error": {"message": "transient upstream error"}}),
            "",
            AIError,
        ),
        (
            0,
            json.dumps({"type": "turn.completed", "usage": {}}),
            "",
            AIError,
        ),
        (
            0,
            "\n".join(
                [
                    json.dumps(
                        {
                            "type": "item.completed",
                            "item": {"type": "agent_message", "text": "invalid json"},
                        }
                    ),
                    json.dumps({"type": "turn.completed"}),
                ]
            ),
            "",
            AIError,
        ),
    ],
)
def test_codex_error_classification(
    tmp_path: Path,
    returncode: int,
    stdout: str,
    stderr: str,
    expected_exc: type[Exception],
):
    exe = tmp_path / "codex.exe"
    exe.write_bytes(b"codex")

    def runner(argv, *, stdin_text, timeout, env, cwd):
        return CommandResult(returncode=returncode, stdout=stdout, stderr=stderr)

    client = CodexCLIClient(
        _config(backend="codex"),
        runner=runner,
        resolver=lambda _p: exe,
    )
    with pytest.raises(expected_exc) as exc_info:
        client.classify_batch(_sample_posts())
    if expected_exc is AIError:
        assert not isinstance(exc_info.value, AIFatalError)
