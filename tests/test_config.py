from __future__ import annotations

import json

import pytest

from jobscraper.config import (
    ConfigError,
    load_config,
    save_config,
    set_config_value,
    set_filter_keywords,
    set_filter_mode,
    set_filter_prompt,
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
