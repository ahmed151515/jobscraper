from __future__ import annotations

import json

import pytest

from jobscraper.config import (
    AI_BACKENDS,
    Config,
    ConfigError,
    load_config,
    save_config,
    set_config_value,
    set_filter_keywords,
    set_filter_mode,
    set_filter_prompt,
    validate_config,
)


def test_init_and_reload(app_paths):
    config = load_config(app_paths, create=True)
    assert config.fetch_interval_minutes == 15
    assert config.classify_when == "on_fetch"
    assert app_paths.config.exists()
    assert load_config(app_paths).filter_version == config.filter_version


def test_keyword_change_increments_version(app_paths):
    config = load_config(app_paths, create=True)
    before = config.filter_version
    set_filter_keywords(config, ["backend"])
    save_config(app_paths, config)
    loaded = load_config(app_paths)
    assert loaded.filter_keywords == ["backend"]
    assert loaded.filter_version == before + 1


def test_manual_fingerprint_change_increments_version(app_paths):
    config = load_config(app_paths, create=True)
    set_filter_keywords(config, ["backend"])
    save_config(app_paths, config)
    data = json.loads(app_paths.config.read_text(encoding="utf-8"))
    data["filter"]["keywords"] = ["laravel"]
    app_paths.config.write_text(json.dumps(data), encoding="utf-8")
    loaded = load_config(app_paths)
    assert loaded.filter_keywords == ["laravel"]
    assert loaded.filter_version == config.filter_version + 1
    assert loaded.filter_fingerprint == loaded.current_filter_fingerprint()


def test_ai_mode_requires_prompt_and_endpoint(app_paths):
    config = load_config(app_paths, create=True)
    with pytest.raises(ConfigError):
        set_filter_mode(config, "ai")
    set_filter_prompt(config, "Only backend jobs")
    with pytest.raises(ConfigError):
        set_filter_mode(config, "ai")
    set_config_value(config, "ai.model", "test-model")
    set_filter_mode(config, "ai")
    assert config.filter_mode == "ai"


def test_invalid_interval_rejected(app_paths):
    config = load_config(app_paths, create=True)
    with pytest.raises(ConfigError):
        set_config_value(config, "fetch.interval_minutes", "1")


def test_ai_timeout_defaults_and_round_trips(app_paths):
    config = load_config(app_paths, create=True)
    assert config.ai_timeout_seconds == 180
    assert config.to_dict()["ai"]["timeout_seconds"] == 180

    set_config_value(config, "ai.timeout_seconds", "240")
    save_config(app_paths, config)

    loaded = load_config(app_paths)
    assert loaded.ai_timeout_seconds == 240
    assert loaded.to_dict()["ai"]["timeout_seconds"] == 240


def test_ai_timeout_must_be_between_5_and_600(app_paths):
    config = load_config(app_paths, create=True)
    for value in ("4", "601", "soon"):
        with pytest.raises(ConfigError):
            set_config_value(config, "ai.timeout_seconds", value)


def test_supported_ai_backends_and_isolation_tags():
    assert AI_BACKENDS == {
        "api": "zero-tool",
        "claude": "zero-tool",
        "codex": "best-effort",
        "opencode": "best-effort, no Windows OS sandbox",
        "agy": "best-effort",
    }
    assert "gemini" not in AI_BACKENDS


def test_legacy_config_omitting_new_ai_fields_loads_defaults(app_paths):
    legacy = {
        "schema_version": 1,
        "fetch": {"interval_minutes": 15},
        "classify": {"when": "on_fetch"},
        "filter": {
            "mode": "keywords",
            "keywords": ["python"],
            "ai_prompt": "",
            "version": 1,
            "fingerprint": "",
        },
        "ai": {
            "base_url": "http://127.0.0.1:11434/v1",
            "model": "qwen2.5:7b",
            "timeout_seconds": 120,
        },
        "web": {"host": "127.0.0.1", "port": 8765},
    }
    app_paths.root.mkdir(parents=True, exist_ok=True)
    app_paths.config.write_text(json.dumps(legacy), encoding="utf-8")

    loaded = load_config(app_paths)

    assert loaded.ai_backend == "api"
    assert loaded.ai_binary_path == ""
    assert loaded.ai_batch_size == 10
    assert loaded.ai_timeout_seconds == 120
    assert loaded.classify_when == "on_fetch"
    ai_dict = loaded.to_dict()["ai"]
    assert ai_dict["backend"] == "api"
    assert ai_dict["binary_path"] == ""
    assert ai_dict["batch_size"] == 10


def test_loading_cli_backend_never_rewrites_classify_when(app_paths):
    raw = {
        "schema_version": 1,
        "fetch": {"interval_minutes": 15},
        "classify": {"when": "on_fetch"},
        "filter": {
            "mode": "ai",
            "keywords": [],
            "ai_prompt": "Backend roles",
            "version": 1,
            "fingerprint": "",
        },
        "ai": {
            "backend": "claude",
            "base_url": "",
            "model": "",
            "binary_path": "",
            "timeout_seconds": 180,
            "batch_size": 10,
        },
        "web": {"host": "127.0.0.1", "port": 8765},
    }
    app_paths.root.mkdir(parents=True, exist_ok=True)
    app_paths.config.write_text(json.dumps(raw), encoding="utf-8")

    loaded = load_config(app_paths)

    assert loaded.ai_backend == "claude"
    assert loaded.classify_when == "on_fetch"


@pytest.mark.parametrize("backend", ["gemini", "http", "unknown", ""])
def test_unsupported_ai_backend_rejected(app_paths, backend):
    config = load_config(app_paths, create=True)
    with pytest.raises(ConfigError):
        set_config_value(config, "ai.backend", backend)
    assert config.ai_backend == "api"
    assert config.classify_when == "on_fetch"

    bad = Config(ai_backend=backend)
    with pytest.raises(ConfigError):
        validate_config(bad)


def test_ai_batch_size_defaults_round_trips_and_validates(app_paths):
    config = load_config(app_paths, create=True)
    assert config.ai_batch_size == 10

    set_config_value(config, "ai.batch_size", "25")
    save_config(app_paths, config)
    loaded = load_config(app_paths)
    assert loaded.ai_batch_size == 25
    assert loaded.to_dict()["ai"]["batch_size"] == 25

    for value in ("0", "51", "-1", "many"):
        with pytest.raises(ConfigError):
            set_config_value(config, "ai.batch_size", value)

    for bad_val in (0, 51, True, False):
        with pytest.raises(ConfigError):
            validate_config(Config(ai_batch_size=bad_val))


def test_ai_timeout_rejects_bool():
    with pytest.raises(ConfigError):
        validate_config(Config(ai_timeout_seconds=True))


def test_ai_binary_path_set_and_round_trip(app_paths):
    config = load_config(app_paths, create=True)
    set_config_value(config, "ai.binary_path", r"C:\tools\claude.exe")
    save_config(app_paths, config)

    loaded = load_config(app_paths)
    assert loaded.ai_binary_path == r"C:\tools\claude.exe"
    assert loaded.to_dict()["ai"]["binary_path"] == r"C:\tools\claude.exe"


@pytest.mark.parametrize("preset", ["claude", "codex", "opencode", "agy"])
def test_cli_preset_allows_empty_model_and_ignores_base_url(app_paths, preset):
    config = load_config(app_paths, create=True)
    config.ai_backend = preset
    config.ai_base_url = ""
    config.ai_model = ""

    with pytest.raises(ConfigError):
        set_filter_mode(config, "ai")

    set_filter_prompt(config, "Only backend jobs")
    set_filter_mode(config, "ai")
    validate_config(config, require_filter=True)
    assert config.filter_mode == "ai"


def test_api_backend_requires_base_url_and_model_for_ai_mode(app_paths):
    config = load_config(app_paths, create=True)
    set_filter_prompt(config, "Only backend jobs")
    config.ai_backend = "api"
    config.ai_base_url = ""
    config.ai_model = "gpt-test"
    with pytest.raises(ConfigError):
        set_filter_mode(config, "ai")

    config.filter_mode = "ai"
    with pytest.raises(ConfigError):
        validate_config(config, require_filter=True)

    config.ai_base_url = "http://127.0.0.1:11434/v1"
    config.ai_model = ""
    with pytest.raises(ConfigError):
        validate_config(config, require_filter=True)


@pytest.mark.parametrize("preset", ["claude", "codex", "opencode", "agy"])
def test_setting_cli_backend_switches_classify_when_to_manual_with_warning(
    app_paths, preset
):
    config = load_config(app_paths, create=True)
    assert config.classify_when == "on_fetch"

    warning = set_config_value(config, "ai.backend", preset)

    assert config.ai_backend == preset
    assert config.classify_when == "manual"
    assert warning is not None
    assert "manual" in warning
    assert "js config set classify.when on_fetch" in warning


def test_setting_cli_backend_when_already_manual_returns_no_warning(app_paths):
    config = load_config(app_paths, create=True)
    set_config_value(config, "classify.when", "manual")

    warning = set_config_value(config, "ai.backend", "claude")

    assert config.ai_backend == "claude"
    assert config.classify_when == "manual"
    assert warning is None


def test_setting_api_backend_keeps_classify_when_on_fetch(app_paths):
    config = load_config(app_paths, create=True)
    warning = set_config_value(config, "ai.backend", "api")

    assert config.ai_backend == "api"
    assert config.classify_when == "on_fetch"
    assert warning is None


def test_from_dict_rejects_bool_batch_size():
    raw = {
        "schema_version": 1,
        "ai": {"batch_size": True},
    }
    with pytest.raises(ConfigError):
        Config.from_dict(raw)


def test_from_dict_rejects_non_string_backend():
    raw = {
        "schema_version": 1,
        "ai": {"backend": 123},
    }
    with pytest.raises(ConfigError):
        Config.from_dict(raw)


def test_legacy_config_omitting_sources_loads_wuzzuf_defaults(app_paths):
    legacy = {
        "schema_version": 1,
        "fetch": {"interval_minutes": 15},
        "classify": {"when": "on_fetch"},
        "filter": {
            "mode": "keywords",
            "keywords": ["python"],
            "ai_prompt": "",
            "version": 1,
            "fingerprint": "",
        },
        "ai": {
            "backend": "api",
            "base_url": "http://127.0.0.1:11434/v1",
            "model": "qwen2.5:7b",
            "timeout_seconds": 120,
            "batch_size": 10,
        },
        "web": {"host": "127.0.0.1", "port": 8765},
    }
    app_paths.root.mkdir(parents=True, exist_ok=True)
    app_paths.config.write_text(json.dumps(legacy), encoding="utf-8")

    loaded = load_config(app_paths)

    assert loaded.schema_version == 1
    assert loaded.wuzzuf.enabled is False
    assert loaded.wuzzuf.max_new_per_run == 200
    assert loaded.wuzzuf.page_size == 25
    assert loaded.wuzzuf.request_delay_seconds == 1.0
    assert loaded.to_dict()["sources"]["wuzzuf"] == {
        "enabled": False,
        "max_new_per_run": 200,
        "page_size": 25,
        "request_delay_seconds": 1.0,
    }


def test_sources_wuzzuf_round_trips(app_paths):
    config = load_config(app_paths, create=True)
    config.wuzzuf.enabled = True
    config.wuzzuf.max_new_per_run = 100
    config.wuzzuf.page_size = 40
    config.wuzzuf.request_delay_seconds = 1.5
    save_config(app_paths, config)

    loaded = load_config(app_paths)
    assert loaded.schema_version == 1
    assert loaded.wuzzuf.enabled is True
    assert loaded.wuzzuf.max_new_per_run == 100
    assert loaded.wuzzuf.page_size == 40
    assert loaded.wuzzuf.request_delay_seconds == 1.5


@pytest.mark.parametrize(
    "bad_sources",
    [
        "not-an-object",
        [],
        None,
        {"wuzzuf": "not-an-object"},
        {"wuzzuf": []},
        {"wuzzuf": None},
        {"wuzzuf": {"enabled": "true"}},
        {"wuzzuf": {"enabled": 1}},
        {"wuzzuf": {"max_new_per_run": 0}},
        {"wuzzuf": {"max_new_per_run": 1001}},
        {"wuzzuf": {"max_new_per_run": True}},
        {"wuzzuf": {"max_new_per_run": 25.5}},
        {"wuzzuf": {"page_size": 9}},
        {"wuzzuf": {"page_size": 51}},
        {"wuzzuf": {"page_size": False}},
        {"wuzzuf": {"request_delay_seconds": -0.5}},
        {"wuzzuf": {"request_delay_seconds": True}},
        {"wuzzuf": {"request_delay_seconds": "slow"}},
    ],
)
def test_invalid_sources_rejected_without_overwriting_config(app_paths, bad_sources):
    valid = load_config(app_paths, create=True)
    original_text = app_paths.config.read_text(encoding="utf-8")

    with pytest.raises(ConfigError):
        raw = valid.to_dict()
        raw["sources"] = bad_sources
        parsed = Config.from_dict(raw)
        validate_config(parsed)

    assert app_paths.config.read_text(encoding="utf-8") == original_text


@pytest.mark.parametrize("bad_delay", [float("nan"), float("inf"), float("-inf"), -1.0])
def test_validate_config_rejects_non_finite_or_negative_delay(bad_delay):
    cfg = Config()
    cfg.wuzzuf.request_delay_seconds = bad_delay
    with pytest.raises(ConfigError):
        validate_config(cfg)
