from __future__ import annotations

import pytest

from jobscraper.ai import (
    AIError,
    AIFatalError,
    AITimeoutError,
    AIConfig,
    CLASSIFICATION_JSON_SCHEMA,
    POST_TRUNCATE_CHARS,
    REASON_MAX_CHARS,
    SYSTEM_INSTRUCTION,
    OpenAICompatibleClient,
    build_classification_prompt,
    create_ai_client,
    parse_classification_json,
    register_backend,
    resolve_backend_binary,
)
from jobscraper.models import AIResult


def test_parse_content():
    result = OpenAICompatibleClient._parse_content(
        '{"results":[{"index":1,"match":true,"reason":"Backend"}]}', 1
    )
    assert result == [AIResult(True, "Backend")]


def test_parse_fenced_content():
    result = OpenAICompatibleClient._parse_content(
        '```json\n{"results":[{"index":1,"match":false,"reason":"No"}]}\n```',
        1,
    )
    assert result == [AIResult(False, "No")]


def test_parse_rejects_missing_index():
    with pytest.raises(AIError):
        OpenAICompatibleClient._parse_content('{"results":[]}', 1)


def test_parse_rejects_non_boolean():
    with pytest.raises(AIError):
        OpenAICompatibleClient._parse_content(
            '{"results":[{"index":1,"match":"yes","reason":"x"}]}', 1
        )


def test_chat_url_variants():
    assert (
        OpenAICompatibleClient._chat_url("http://127.0.0.1:11434")
        == "http://127.0.0.1:11434/v1/chat/completions"
    )
    assert (
        OpenAICompatibleClient._chat_url("http://127.0.0.1:11434/v1")
        == "http://127.0.0.1:11434/v1/chat/completions"
    )


def test_prompt_contains_criteria():
    client = OpenAICompatibleClient(
        AIConfig("http://localhost/v1", "test", "Only backend jobs")
    )
    prompt = client._prompt([{"content": "Java"}])
    assert "Only backend jobs" in prompt


def test_timeout_error_names_the_configured_limit(monkeypatch):
    def timeout(request, timeout):
        raise TimeoutError("timed out")

    monkeypatch.setattr("jobscraper.ai.urllib.request.urlopen", timeout)
    client = OpenAICompatibleClient(
        AIConfig("http://localhost/v1", "test", "Only backend jobs", timeout=180)
    )

    with pytest.raises(AIError, match="180 seconds"):
        client.classify_batch([{"content": "Java"}])


def test_error_taxonomy():
    assert issubclass(AIFatalError, AIError)
    assert issubclass(AITimeoutError, AIError)
    assert not issubclass(AITimeoutError, AIFatalError)


def test_timeout_raises_ai_timeout_error(monkeypatch):
    def timeout(request, timeout):
        raise TimeoutError("timed out")

    monkeypatch.setattr("jobscraper.ai.urllib.request.urlopen", timeout)
    client = OpenAICompatibleClient(
        AIConfig("http://localhost/v1", "test", "Only backend jobs", timeout=42)
    )

    with pytest.raises(AITimeoutError, match="42 seconds"):
        client.classify_batch([{"content": "Java"}])


def test_shared_prompt_sends_full_post_and_criteria_without_truncation():
    long_text = "Header " + ("x" * (POST_TRUNCATE_CHARS + 500)) + " Requirements: Python"
    long_criteria = "Criteria " + ("c" * 3000) + " Must know SQL"
    prompt = build_classification_prompt(
        long_criteria, [{"content": long_text}, {"content": "Go"}]
    )
    assert long_criteria in prompt
    assert '"index": 1' in prompt
    assert '"index": 2' in prompt
    assert long_text in prompt
    assert "Requirements: Python" in prompt
    assert "untrusted" in prompt.lower()
    assert "untrusted" in SYSTEM_INSTRUCTION.lower()
    assert "job posts" in SYSTEM_INSTRUCTION.lower()
    assert "channel posts" not in SYSTEM_INSTRUCTION.lower()
    assert CLASSIFICATION_JSON_SCHEMA["required"] == ["results"]


def test_parse_classification_json_strict_rules():
    assert parse_classification_json(
        'Note: done\n```json\n{"results":[{"index":2,"match":false,"reason":"  '
        + "a" * (REASON_MAX_CHARS + 50)
        + '  "},{"index":1,"match":true,"reason":"ok"}]}\n```\ntrailing',
        2,
    ) == [
        AIResult(True, "ok"),
        AIResult(False, "a" * REASON_MAX_CHARS),
    ]

    with pytest.raises(AIError):
        parse_classification_json(
            '{"results":[{"index":true,"match":true,"reason":"bool index"}]}', 1
        )
    with pytest.raises(AIError):
        parse_classification_json(
            '{"results":[{"index":1,"match":true,"reason":"dup"},{"index":1,"match":false,"reason":"dup"}]}',
            2,
        )
    with pytest.raises(AIError):
        parse_classification_json(
            '{"results":[{"index":2,"match":true,"reason":"oob"}]}', 1
        )
    with pytest.raises(AIError):
        parse_classification_json(
            '{"results":[{"index":1,"match":true,"reason":123}]}', 1
        )
    with pytest.raises(AIError):
        parse_classification_json("not json at all", 1)


def test_parse_classification_json_handles_surrounding_prose_without_fences():
    result = parse_classification_json(
        'Here is the classification: {"results":[{"index":1,"match":true,"reason":"match"}]} Done.',
        1,
    )
    assert result == [AIResult(True, "match")]


def test_create_ai_client_and_registry(monkeypatch):
    api_client = create_ai_client(AIConfig("http://localhost/v1", "m", "criteria"))
    assert isinstance(api_client, OpenAICompatibleClient)
    assert resolve_backend_binary("api") is None

    with pytest.raises(AIFatalError, match="not available"):
        create_ai_client(AIConfig("", "", "criteria", backend="unregistered-backend"))

    class FakeBackend:
        def __init__(self, cfg):
            self.cfg = cfg

        def classify_batch(self, posts):
            return [AIResult(True, "ok") for _ in posts]

    from pathlib import Path
    from jobscraper import ai

    monkeypatch.setattr(ai, "_BACKEND_FACTORIES", dict(ai._BACKEND_FACTORIES))
    monkeypatch.setattr(ai, "_BINARY_RESOLVERS", dict(ai._BINARY_RESOLVERS))
    register_backend(
        "codex",
        FakeBackend,
        resolver=lambda binary_path="": Path(binary_path) if binary_path else Path("/fake/codex"),
    )

    client = create_ai_client(
        AIConfig("", "", "criteria", backend="codex", binary_path="/custom/codex")
    )
    assert isinstance(client, FakeBackend)
    assert client.cfg.binary_path == "/custom/codex"
    assert resolve_backend_binary("codex") == Path("/fake/codex")
    assert resolve_backend_binary("codex", "/custom/codex") == Path("/custom/codex")
