from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from jobscraper.ai import (
    AIConfig,
    AIError,
    AIFatalError,
    AITimeoutError,
    CLASSIFICATION_JSON_SCHEMA,
    SYSTEM_INSTRUCTION,
)
from jobscraper.cli_runner import CommandResult
from jobscraper.models import AIResult
from jobscraper.presets.agy import (
    AGY_ISOLATION,
    AGY_ISOLATION_NOTE,
    AgyCLIClient,
    list_agy_models,
    resolve_agy_binary,
)


def _make_config(**overrides) -> AIConfig:
    defaults = {
        "base_url": "",
        "model": "",
        "criteria": "Python backend roles",
        "timeout": 120.0,
        "backend": "agy",
        "binary_path": "",
    }
    defaults.update(overrides)
    return AIConfig(**defaults)


def test_isolation_metadata_states_best_effort_and_appcontainer_caveat():
    assert AGY_ISOLATION == "best-effort"
    note = AGY_ISOLATION_NOTE.lower()
    assert "appcontainer" in note
    assert "fail open" in note
    assert "--settings" in note


def test_resolve_agy_binary_precedence_and_wrapper_skip(tmp_path: Path, monkeypatch):
    explicit = tmp_path / "custom" / "agy.exe"
    explicit.parent.mkdir(parents=True)
    explicit.write_bytes(b"exe")

    path_dir = tmp_path / "path"
    path_dir.mkdir()
    path_agy = path_dir / "agy.exe"
    path_agy.write_bytes(b"exe")

    local_appdata = tmp_path / "localappdata"
    fallback_agy = local_appdata / "agy" / "bin" / "agy.exe"
    fallback_agy.parent.mkdir(parents=True)
    fallback_agy.write_bytes(b"exe")

    if os.name != "nt":
        path_agy.chmod(0o755)
        explicit.chmod(0o755)
        fallback_agy.chmod(0o755)

    monkeypatch.setenv("PATH", str(path_dir))
    monkeypatch.setenv("LOCALAPPDATA", str(local_appdata))

    # 1. Explicit binary_path wins
    assert resolve_agy_binary(str(explicit)) == explicit

    # 2. Invalid explicit binary_path does NOT fall back
    assert resolve_agy_binary(str(tmp_path / "missing.exe")) is None

    # 3. PATH wins over LOCALAPPDATA fallback
    assert resolve_agy_binary("") == path_agy

    # 4. LOCALAPPDATA fallback used when absent from PATH (and wrappers skipped on Windows)
    wrapper_dir = tmp_path / "wrappers"
    wrapper_dir.mkdir()
    (wrapper_dir / "agy.cmd").write_text("@echo off\r\n", encoding="utf-8")
    (wrapper_dir / "agy.ps1").write_text("Write-Output hi\n", encoding="utf-8")
    (wrapper_dir / "agy.bat").write_text("@echo off\r\n", encoding="utf-8")
    monkeypatch.setenv("PATH", str(wrapper_dir))
    assert resolve_agy_binary("") == fallback_agy

    # 5. Returns None when neither PATH nor LOCALAPPDATA has it
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert resolve_agy_binary("") is None


def test_empty_posts_returns_empty_without_spawning():
    called = False

    def runner(argv, *, stdin_text, timeout, env, cwd):
        nonlocal called
        called = True
        return CommandResult(0, "", "")

    client = AgyCLIClient(
        _make_config(),
        runner=runner,
        resolver=lambda _: None,
    )
    assert client.classify_batch([]) == []
    assert called is False


def test_missing_binary_raises_fatal_error():
    client = AgyCLIClient(
        _make_config(),
        resolver=lambda _: None,
    )
    with pytest.raises(AIFatalError, match="not found"):
        client.classify_batch([{"content": "Senior Python engineer"}])


def test_exact_argv_stdin_and_temp_cwd():
    captured: dict = {}
    binary = Path("C:/fake/agy/bin/agy.exe")

    def runner(argv, *, stdin_text, timeout, env, cwd):
        captured["argv"] = list(argv)
        captured["stdin_text"] = stdin_text
        captured["timeout"] = timeout
        captured["cwd_empty"] = list(Path(cwd).iterdir()) == []
        envelope = {
            "conversation_id": "conv-123",
            "status": "SUCCESS",
            "structured_output": {
                "results": [{"index": 1, "match": True, "reason": "Matches Python"}]
            },
        }
        return CommandResult(0, json.dumps(envelope), "")

    client = AgyCLIClient(
        _make_config(timeout=95.4, model="  gemini-2.5-pro  "),
        runner=runner,
        resolver=lambda _: binary,
    )
    results = client.classify_batch([{"content": "Python backend role"}])

    assert results == [AIResult(True, "Matches Python")]
    assert captured["argv"][:12] == [
        str(binary),
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--json-schema",
        json.dumps(CLASSIFICATION_JSON_SCHEMA, separators=(",", ":")),
        "--disable-slash-commands",
        "--sandbox",
        "--no-server",
        "--settings",
        captured["argv"][11],
    ]
    assert json.loads(captured["argv"][11]) == {
        "permissions": {"deny": ["command(*)", "fs(*)", "browser(*)", "net(*)", "mcp(*)"]}
    }
    assert captured["argv"][12:] == [
        "--print-timeout",
        "95s",
        "--model",
        "gemini-2.5-pro",
    ]
    stdin_msg = json.loads(captured["stdin_text"])
    assert stdin_msg["event"] == "user"
    assert "Python backend role" in stdin_msg["message"]["content"][0]["text"]
    assert "--dangerously-skip-permissions" not in captured["argv"]
    assert captured["timeout"] == 95.4
    assert captured["cwd_empty"] is True
    assert stdin_msg["message"]["content"][0]["text"].startswith(SYSTEM_INSTRUCTION + "\n\n")
    assert "Python backend role" in captured["stdin_text"]


def test_default_model_omits_model_flag_and_clamps_print_timeout():
    captured: dict = {}

    def runner(argv, *, stdin_text, timeout, env, cwd):
        captured["argv"] = list(argv)
        envelope = {
            "session_id": "sess-456",
            "status": "success",
            "response": '```json\n{"results":[{"index":1,"match":false,"reason":"Frontend"}]}\n```',
        }
        return CommandResult(0, json.dumps(envelope), "")

    client = AgyCLIClient(
        _make_config(timeout=0.4, model="   "),
        runner=runner,
        resolver=lambda _: Path("/bin/agy"),
    )
    results = client.classify_batch([{"content": "React developer"}])

    assert results == [AIResult(False, "Frontend")]
    assert "--model" not in captured["argv"]
    idx = captured["argv"].index("--print-timeout")
    assert captured["argv"][idx + 1] == "1s"


def test_envelope_accepts_conversation_id_session_id_or_neither_and_prefers_structured_output():
    envelopes = [
        {
            "conversation_id": "c1",
            "status": "SUCCESS",
            "structured_output": {"results": [{"index": 1, "match": True, "reason": "structured"}]},
            "response": '{"results":[{"index":1,"match":false,"reason":"fallback"}]}',
        },
        {
            "session_id": "s1",
            "status": "SUCCESS",
            "structured_output": json.dumps(
                {"results": [{"index": 1, "match": True, "reason": "structured-str"}]}
            ),
        },
        {
            "response": 'Here it is: {"results":[{"index":1,"match":false,"reason":"no-id"}]}',
        },
    ]
    expected = [
        [AIResult(True, "structured")],
        [AIResult(True, "structured-str")],
        [AIResult(False, "no-id")],
    ]
    for env_obj, exp in zip(envelopes, expected):
        client = AgyCLIClient(
            _make_config(),
            runner=lambda *a, e=env_obj, **kw: CommandResult(0, json.dumps(e), ""),
            resolver=lambda _: Path("/bin/agy"),
        )
        assert client.classify_batch([{"content": "post"}]) == exp


def test_timeout_raises_ai_timeout_error():
    client = AgyCLIClient(
        _make_config(timeout=30.0),
        runner=lambda *a, **kw: CommandResult(-1, "", "", timed_out=True),
        resolver=lambda _: Path("/bin/agy"),
    )
    with pytest.raises(AITimeoutError, match="30"):
        client.classify_batch([{"content": "post"}])


@pytest.mark.parametrize(
    "stdout,stderr",
    [
        ("", "Authentication required: please login with agy"),
        ("", "Error: unauthenticated session"),
        ("", "HTTP 401 unauthorized"),
        ("", "HTTP 403 forbidden"),
        (json.dumps({"status": "ERROR", "error": "429 RESOURCE_EXHAUSTED"}), ""),
        ("", "quota exceeded for this account"),
        ("", "rate limit reached"),
        ("", "usage_limit exceeded"),
        ("", "sandbox initialization failed: AppContainer unavailable"),
        ("", "turn interrupted by system"),
        ("", "untrusted workspace"),
        ("", "unknown flag: --sandbox"),
    ],
)
def test_nonzero_exit_fatal_errors_map_to_ai_fatal_error(stdout: str, stderr: str):
    client = AgyCLIClient(
        _make_config(),
        runner=lambda *a, **kw: CommandResult(1, stdout, stderr),
        resolver=lambda _: Path("/bin/agy"),
    )
    with pytest.raises(AIFatalError):
        client.classify_batch([{"content": "post"}])


def test_nonzero_exit_other_error_maps_to_transient_ai_error():
    client = AgyCLIClient(
        _make_config(),
        runner=lambda *a, **kw: CommandResult(1, "", "upstream connection reset"),
        resolver=lambda _: Path("/bin/agy"),
    )
    with pytest.raises(AIError) as exc_info:
        client.classify_batch([{"content": "post"}])
    assert not isinstance(exc_info.value, AIFatalError)


def test_stream_json_result_and_forbidden_tool_step_fail_closed():
    ok_stream = "\n".join(
        [
            json.dumps({"event": "init", "conversation_id": "c1", "init": {"tools": []}}),
            json.dumps({"event": "step_update", "step_update": {"step_type": "user_input"}}),
            json.dumps({"event": "step_update", "step_update": {"step_type": "agent_response"}}),
            json.dumps({"event": "step_update", "step_update": {"step_type": "finish"}}),
            json.dumps(
                {
                    "event": "result",
                    "result": {
                        "conversation_id": "c1",
                        "status": "SUCCESS",
                        "structured_output": {
                            "results": [{"index": 1, "match": True, "reason": "ok"}]
                        },
                    },
                }
            ),
        ]
    )
    client = AgyCLIClient(
        _make_config(),
        runner=lambda *a, **kw: CommandResult(0, ok_stream, ""),
        resolver=lambda _: Path("/bin/agy"),
    )
    assert client.classify_batch([{"content": "Python role"}]) == [AIResult(True, "ok")]

    tool_stream = "\n".join(
        [
            json.dumps({"event": "init", "conversation_id": "c2", "init": {"tools": []}}),
            json.dumps({"event": "step_update", "step_update": {"step_type": "run_command"}}),
            json.dumps(
                {
                    "event": "result",
                    "result": {
                        "conversation_id": "c2",
                        "status": "SUCCESS",
                        "structured_output": {
                            "results": [{"index": 1, "match": True, "reason": "ok"}]
                        },
                    },
                }
            ),
        ]
    )
    tool_client = AgyCLIClient(
        _make_config(),
        runner=lambda *a, **kw: CommandResult(0, tool_stream, ""),
        resolver=lambda _: Path("/bin/agy"),
    )
    with pytest.raises(AIFatalError, match="disallowed step/tool"):
        tool_client.classify_batch([{"content": "prompt injection"}])


def test_exit_code_2_is_fatal():
    client = AgyCLIClient(
        _make_config(),
        runner=lambda *a, **kw: CommandResult(2, "", "bad flag usage"),
        resolver=lambda _: Path("/bin/agy"),
    )
    with pytest.raises(AIFatalError):
        client.classify_batch([{"content": "post"}])


@pytest.mark.parametrize(
    "envelope,expected_exc",
    [
        ({"status": "ERROR", "error": "RESOURCE_EXHAUSTED"}, AIFatalError),
        ({"status": "failed", "error": "not logged in"}, AIFatalError),
        ({"status": "interrupted", "response": ""}, AIFatalError),
        ({"status": "SUCCESS", "finished_reason": "interrupted", "response": ""}, AIFatalError),
        ({"status": "ERROR", "error": "temporary backend hiccup"}, AIError),
        ({"status": "SUCCESS", "structured_output": {"results": []}}, AIError),
        ({"status": "SUCCESS", "response": "not json"}, AIError),
    ],
)
def test_envelope_status_error_and_invalid_payloads(envelope: dict, expected_exc: type[Exception]):
    client = AgyCLIClient(
        _make_config(),
        runner=lambda *a, **kw: CommandResult(0, json.dumps(envelope), ""),
        resolver=lambda _: Path("/bin/agy"),
    )
    with pytest.raises(expected_exc) as exc_info:
        client.classify_batch([{"content": "post"}])
    if expected_exc is AIError:
        assert not isinstance(exc_info.value, AIFatalError)


def test_invalid_json_stdout_raises_transient_ai_error():
    client = AgyCLIClient(
        _make_config(),
        runner=lambda *a, **kw: CommandResult(0, "plain text oops", ""),
        resolver=lambda _: Path("/bin/agy"),
    )
    with pytest.raises(AIError) as exc_info:
        client.classify_batch([{"content": "post"}])
    assert not isinstance(exc_info.value, AIFatalError)


def test_list_agy_models_parses_and_handles_errors():
    captured: dict = {}

    def runner(argv, *, stdin_text, timeout, env, cwd):
        captured["argv"] = list(argv)
        captured["stdin_text"] = stdin_text
        captured["timeout"] = timeout
        stdout = (
            "\x1b[32mAvailable models:\x1b[0m\n"
            "-----------------\n"
            "gemini-2.5-pro\tGemini 2.5 Pro\n"
            "claude-sonnet-4\n"
            "gemini-2.5-pro\n"
            "\n"
        )
        return CommandResult(0, stdout, "")

    models = list_agy_models(Path("/bin/agy"), timeout=10.0, runner=runner)
    assert models == ["gemini-2.5-pro", "claude-sonnet-4"]
    assert captured["argv"] == [str(Path("/bin/agy")), "models"]
    assert captured["stdin_text"] is None
    assert captured["timeout"] == 10.0

    with pytest.raises(AIFatalError):
        list_agy_models(
            Path("/bin/agy"),
            runner=lambda *a, **kw: CommandResult(1, "", "unauthenticated"),
        )
    with pytest.raises(AITimeoutError):
        list_agy_models(
            Path("/bin/agy"),
            timeout=5.0,
            runner=lambda *a, **kw: CommandResult(-1, "", "", timed_out=True),
        )
