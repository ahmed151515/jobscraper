from __future__ import annotations

import pytest

from jobscraper.ai import AIError, AIConfig, OpenAICompatibleClient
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
