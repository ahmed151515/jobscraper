from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path
from unittest.mock import patch

import pytest

from jobscraper.ai_picker import (
    CLAUDE_MODEL_ALIASES,
    CLI_DEFAULT_SENTINEL,
    MANUAL_MODEL_SENTINEL,
    discover_backend_models,
    fetch_api_models,
    run_ai_picker,
)
from jobscraper.cli import main
from jobscraper.cli_runner import CommandResult
from jobscraper.config import (
    ConfigError,
    get_api_key,
    load_config,
    save_api_key,
    save_config,
)


class _FakeKeyring:
    def __init__(self) -> None:
        self.data: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self.data.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self.data[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self.data.pop((service_name, username), None)


class _FakeHTTPResponse:
    def __init__(self, body: str) -> None:
        self._data = body.encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, *args) -> None:
        return None


@pytest.mark.parametrize(
    ("base_url", "expected_url"),
    [
        ("http://127.0.0.1:11434", "http://127.0.0.1:11434/v1/models"),
        ("http://127.0.0.1:11434/", "http://127.0.0.1:11434/v1/models"),
        ("http://127.0.0.1:11434/v1", "http://127.0.0.1:11434/v1/models"),
        ("http://127.0.0.1:11434/v1/", "http://127.0.0.1:11434/v1/models"),
        ("https://example.com/proxy/openai", "https://example.com/proxy/openai/models"),
    ],
)
def test_fetch_api_models_normalizes_url_and_deduplicates(base_url: str, expected_url: str):
    seen: dict[str, object] = {}

    def opener(request, timeout=None):
        seen["url"] = request.full_url
        seen["auth"] = request.get_header("Authorization")
        seen["timeout"] = timeout
        payload = {
            "data": [
                {"id": "qwen2.5:7b"},
                {"id": " llama3.2 "},
                {"id": "qwen2.5:7b"},
                {"id": ""},
                {"name": "no-id"},
            ]
        }
        return _FakeHTTPResponse(json.dumps(payload))

    models = fetch_api_models(base_url, api_key="sk-test", timeout=5.0, opener=opener)

    assert models == ["qwen2.5:7b", "llama3.2"]
    assert seen["url"] == expected_url
    assert seen["auth"] == "Bearer sk-test"
    assert seen["timeout"] == 5.0


def test_fetch_api_models_omits_auth_header_when_key_blank():
    seen: dict[str, object] = {}

    def opener(request, timeout=None):
        seen["auth"] = request.get_header("Authorization")
        return _FakeHTTPResponse(json.dumps({"data": [{"id": "local-model"}]}))

    assert fetch_api_models("http://127.0.0.1:1234/v1", opener=opener) == ["local-model"]
    assert seen["auth"] is None


@pytest.mark.parametrize(
    "exc",
    [
        urllib.error.URLError("connection refused"),
        urllib.error.HTTPError("http://x/v1/models", 401, "Unauthorized", {}, io.BytesIO(b"")),
        TimeoutError("timed out"),
    ],
)
def test_fetch_api_models_returns_empty_on_errors(exc: BaseException):
    def opener(_request, timeout=None):
        raise exc

    assert fetch_api_models("http://127.0.0.1:11434/v1", opener=opener) == []


def test_fetch_api_models_returns_empty_on_invalid_json():
    def opener(_request, timeout=None):
        return _FakeHTTPResponse("not json at all")

    assert fetch_api_models("http://127.0.0.1:11434/v1", opener=opener) == []


def test_discover_opencode_models_filters_ansi_blank_and_malformed():
    seen_env: dict[str, str] = {}
    seen_argv: list[str] = []

    def runner(argv, **kwargs):
        seen_argv.extend(argv)
        seen_env.update(kwargs.get("env") or {})
        stdout = "\n".join(
            [
                "",
                "\x1b[32mopenai/gpt-4o\x1b[0m",
                "   ",
                "not-a-model",
                "too/many/slashes",
                "provider with space/model",
                "/missing-provider",
                "missing-model/",
                "anthropic/claude-sonnet-4",
                "openai/gpt-4o",
            ]
        )
        return CommandResult(returncode=0, stdout=stdout, stderr="", timed_out=False)

    with patch("jobscraper.presets.opencode.resolve_opencode_binary", return_value=Path("C:/bin/opencode-cli.exe")):
        models = discover_backend_models("opencode", runner=runner)

    assert models == ["openai/gpt-4o", "anthropic/claude-sonnet-4"]
    assert seen_argv[-1] == "models"
    assert seen_env.get("OPENCODE_DISABLE_MODELS_FETCH") == "1"


def test_discover_agy_models_and_error_fallback():
    def ok_runner(argv, **kwargs):
        assert argv[-1] == "models"
        return CommandResult(
            returncode=0,
            stdout="MODEL\n-----\ngemini-2.5-pro  Pro\n\x1b[36mclaude-sonnet-4\x1b[0m  Sonnet\n",
            stderr="",
            timed_out=False,
        )

    def fail_runner(_argv, **kwargs):
        return CommandResult(returncode=1, stdout="", stderr="boom", timed_out=False)

    with patch("jobscraper.presets.agy.resolve_agy_binary", return_value=Path("C:/bin/agy.exe")):
        assert discover_backend_models("agy", runner=ok_runner) == [
            "gemini-2.5-pro",
            "claude-sonnet-4",
        ]
        assert discover_backend_models("agy", runner=fail_runner) == []


def test_discover_claude_and_codex_models_do_not_read_codex_cache(tmp_path: Path, monkeypatch):
    assert discover_backend_models("claude") == list(CLAUDE_MODEL_ALIASES) == [
        "sonnet",
        "opus",
        "haiku",
    ]

    fake_home = tmp_path / "home"
    cache_file = fake_home / ".codex" / "models_cache.json"
    cache_file.parent.mkdir(parents=True)
    cache_file.write_text(json.dumps({"models": ["gpt-5-codex"]}), encoding="utf-8")
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("USERPROFILE", str(fake_home))

    real_read_text = Path.read_text

    def guarded_read_text(self: Path, *args, **kwargs):
        if "models_cache.json" in str(self):
            raise AssertionError("codex discovery must not read ~/.codex/models_cache.json")
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", guarded_read_text)
    assert discover_backend_models("codex") == []


def test_picker_api_interactive_saves_config_and_keyring(app_paths, config, monkeypatch):
    fake_keyring = _FakeKeyring()
    monkeypatch.setattr("jobscraper.secrets._default_keyring_backend", lambda: fake_keyring)
    config.classify_when = "on_fetch"
    save_config(app_paths, config)

    seen_selects: list[tuple[str, list[tuple[str, str]]]] = []
    select_answers = iter(["api", "qwen2.5:7b"])

    def select_fn(prompt, choices, default=None):
        seen_selects.append((prompt, choices))
        return next(select_answers)

    def opener(request, timeout=None):
        assert request.full_url == "http://127.0.0.1:11434/v1/models"
        assert request.get_header("Authorization") == "Bearer sk-live-123"
        return _FakeHTTPResponse(json.dumps({"data": [{"id": "qwen2.5:7b"}, {"id": "mistral"}]}))

    lines: list[str] = []
    saved = run_ai_picker(
        app_paths,
        config,
        is_tty=True,
        select_fn=select_fn,
        text_fn=lambda _prompt, default="": default,
        password_fn=lambda _prompt: "sk-live-123",
        print_fn=lines.append,
        binary_resolver=lambda name, _path="": Path(f"C:/bin/{name}.exe") if name == "claude" else None,
        opener=opener,
    )

    assert saved is True
    loaded = load_config(app_paths)
    assert loaded.ai_backend == "api"
    assert loaded.ai_base_url == "http://127.0.0.1:11434/v1"
    assert loaded.ai_model == "qwen2.5:7b"
    assert loaded.classify_when == "on_fetch"
    assert get_api_key(app_paths, backend=fake_keyring) == "sk-live-123"

    backend_labels = [label for label, _value in seen_selects[0][1]]
    assert any("API (OpenAI-compatible)" in lbl and "zero-tool" in lbl for lbl in backend_labels)
    assert any("claude" in lbl and "[installed]" in lbl and "zero-tool" in lbl for lbl in backend_labels)
    assert any("codex" in lbl and "[not found]" in lbl and "best-effort" in lbl for lbl in backend_labels)
    assert any("opencode" in lbl and "best-effort, no Windows OS sandbox" in lbl for lbl in backend_labels)
    assert any("agy" in lbl and "[not found]" in lbl and "best-effort" in lbl for lbl in backend_labels)

    model_values = [value for _label, value in seen_selects[1][1]]
    assert model_values == ["qwen2.5:7b", "mistral", MANUAL_MODEL_SENTINEL]


def test_picker_api_falls_back_to_manual_on_fetch_error(app_paths, config, monkeypatch):
    fake_keyring = _FakeKeyring()
    monkeypatch.setattr("jobscraper.secrets._default_keyring_backend", lambda: fake_keyring)
    save_config(app_paths, config)

    text_answers = iter(["http://127.0.0.1:1234", "my-manual-model"])
    lines: list[str] = []

    def bad_opener(_request, timeout=None):
        raise urllib.error.URLError("offline")

    saved = run_ai_picker(
        app_paths,
        config,
        is_tty=True,
        select_fn=lambda _prompt, _choices, default=None: "api",
        text_fn=lambda _prompt, default="": next(text_answers),
        password_fn=lambda _prompt: "",
        print_fn=lines.append,
        binary_resolver=lambda _name, _path="": None,
        opener=bad_opener,
    )

    assert saved is True
    loaded = load_config(app_paths)
    assert loaded.ai_base_url == "http://127.0.0.1:1234"
    assert loaded.ai_model == "my-manual-model"
    assert fake_keyring.data == {}


def test_picker_api_rejects_empty_model(app_paths, config, monkeypatch):
    fake_keyring = _FakeKeyring()
    monkeypatch.setattr("jobscraper.secrets._default_keyring_backend", lambda: fake_keyring)
    save_config(app_paths, config)

    text_answers = iter(["http://127.0.0.1:11434/v1", "   "])

    with pytest.raises(ConfigError, match="ai.model"):
        run_ai_picker(
            app_paths,
            config,
            is_tty=True,
            select_fn=lambda _prompt, _choices, default=None: "api",
            text_fn=lambda _prompt, default="": next(text_answers),
            password_fn=lambda _prompt: "sk-should-not-save",
            print_fn=lambda _msg: None,
            binary_resolver=lambda _name, _path="": None,
            opener=lambda _req, timeout=None: _FakeHTTPResponse('{"data": []}'),
        )

    assert fake_keyring.data == {}
    assert load_config(app_paths).ai_model == ""


@pytest.mark.parametrize(
    ("backend", "expected_models", "chosen_model", "expected_note_fragment"),
    [
        ("opencode", ["openai/gpt-4o"], "openai/gpt-4o", "no native Windows OS sandbox"),
        ("agy", ["gemini-2.5-pro"], "gemini-2.5-pro", "AppContainer"),
        ("claude", list(CLAUDE_MODEL_ALIASES), "sonnet", ""),
        ("codex", [], CLI_DEFAULT_SENTINEL, "unelevated Windows tokens"),
    ],
)
def test_picker_cli_presets_switch_classify_when_and_warn(
    app_paths,
    config,
    monkeypatch,
    backend: str,
    expected_models: list[str],
    chosen_model: str,
    expected_note_fragment: str,
):
    fake_keyring = _FakeKeyring()
    monkeypatch.setattr("jobscraper.secrets._default_keyring_backend", lambda: fake_keyring)
    config.classify_when = "on_fetch"
    config.ai_backend = "api"
    save_config(app_paths, config)

    seen_model_values: list[str] = []
    select_answers = iter([backend, chosen_model])

    def select_fn(prompt, choices, default=None):
        if "model" in prompt.lower():
            seen_model_values.extend(value for _lbl, value in choices)
        return next(select_answers)

    def runner(argv, **kwargs):
        assert argv[-1] == "models"
        if backend == "opencode":
            assert kwargs["env"]["OPENCODE_DISABLE_MODELS_FETCH"] == "1"
            return CommandResult(0, "\n".join(expected_models), "", False)
        if backend == "agy":
            return CommandResult(0, "\n".join(expected_models), "", False)
        raise AssertionError(f"unexpected subprocess call for {backend}: {argv}")

    lines: list[str] = []
    saved = run_ai_picker(
        app_paths,
        config,
        is_tty=True,
        select_fn=select_fn,
        text_fn=lambda _prompt, default="": "",
        password_fn=lambda _prompt: "",
        print_fn=lines.append,
        binary_resolver=lambda name, _path="": Path(f"C:/bin/{name}.exe"),
        runner=runner,
    )

    assert saved is True
    loaded = load_config(app_paths)
    assert loaded.ai_backend == backend
    assert loaded.ai_model == chosen_model
    assert loaded.classify_when == "manual"
    assert seen_model_values == [CLI_DEFAULT_SENTINEL, *expected_models, MANUAL_MODEL_SENTINEL]

    output = "\n".join(lines)
    assert "classify.when" in output
    assert "manual" in output
    if expected_note_fragment:
        assert expected_note_fragment in output


def test_picker_blocks_missing_cli_binary_without_saving(app_paths, config):
    config.ai_backend = "api"
    config.classify_when = "on_fetch"
    save_config(app_paths, config)

    with pytest.raises(ConfigError, match="ai.binary_path"):
        run_ai_picker(
            app_paths,
            config,
            is_tty=True,
            select_fn=lambda _prompt, _choices, default=None: "opencode",
            binary_resolver=lambda _name, _path="": None,
            print_fn=lambda _msg: None,
        )

    loaded = load_config(app_paths)
    assert loaded.ai_backend == "api"
    assert loaded.classify_when == "on_fetch"


def test_picker_cancel_leaves_config_and_keyring_untouched(app_paths, config, monkeypatch):
    fake_keyring = _FakeKeyring()
    monkeypatch.setattr("jobscraper.secrets._default_keyring_backend", lambda: fake_keyring)
    save_api_key(app_paths, "existing-key", backend=fake_keyring)
    config.ai_backend = "api"
    config.ai_model = "old-model"
    config.classify_when = "on_fetch"
    save_config(app_paths, config)

    # Cancel at Step 1 (None)
    assert (
        run_ai_picker(
            app_paths,
            config,
            is_tty=True,
            select_fn=lambda _prompt, _choices, default=None: None,
            print_fn=lambda _msg: None,
            binary_resolver=lambda _name, _path="": None,
        )
        is False
    )

    # Cancel at Step 2 model selection (KeyboardInterrupt) after entering a new API key
    select_answers = iter(["api"])

    def interrupt_on_second(prompt, choices, default=None):
        try:
            return next(select_answers)
        except StopIteration as exc:
            raise KeyboardInterrupt from exc

    assert (
        run_ai_picker(
            app_paths,
            config,
            is_tty=True,
            select_fn=interrupt_on_second,
            text_fn=lambda _prompt, default="": "http://127.0.0.1:9999/v1",
            password_fn=lambda _prompt: "brand-new-secret",
            print_fn=lambda _msg: None,
            binary_resolver=lambda _name, _path="": None,
            opener=lambda _req, timeout=None: _FakeHTTPResponse('{"data":[{"id":"m1"}]}'),
        )
        is False
    )

    loaded = load_config(app_paths)
    assert loaded.ai_backend == "api"
    assert loaded.ai_model == "old-model"
    assert loaded.ai_base_url == "http://127.0.0.1:11434/v1"
    assert loaded.classify_when == "on_fetch"
    assert get_api_key(app_paths, backend=fake_keyring) == "existing-key"


def test_picker_non_tty_numbered_fallback_codex_manual(app_paths, config, monkeypatch):
    fake_keyring = _FakeKeyring()
    monkeypatch.setattr("jobscraper.secrets._default_keyring_backend", lambda: fake_keyring)
    config.classify_when = "on_fetch"
    save_config(app_paths, config)

    # Backend 3 = codex (1=api, 2=claude, 3=codex, 4=opencode, 5=agy)
    # Model 2 = (enter manually) (1=(CLI default), 2=(enter manually))
    answers = iter(["3", "2", "gpt-5-custom"])
    lines: list[str] = []

    saved = run_ai_picker(
        app_paths,
        config,
        is_tty=False,
        input_fn=lambda _prompt="": next(answers),
        print_fn=lines.append,
        binary_resolver=lambda name, _path="": Path(f"C:/bin/{name}.exe"),
    )

    assert saved is True
    loaded = load_config(app_paths)
    assert loaded.ai_backend == "codex"
    assert loaded.ai_model == "gpt-5-custom"
    assert loaded.classify_when == "manual"
    assert any("1. API (OpenAI-compatible)" in line for line in lines)


def test_js_ai_help(capsys):
    with pytest.raises(SystemExit) as exc_info:
        main(["ai", "--help"])
    assert exc_info.value.code == 0
    out = capsys.readouterr().out
    assert "ai" in out.lower()
    assert "backend" in out.lower() or "model" in out.lower()
