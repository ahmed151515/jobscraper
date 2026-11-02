from __future__ import annotations

import io

from jobscraper.cli import main
from jobscraper.config import load_secrets, save_config
from jobscraper.models import FetchResult


def test_fetch_manual_without_filter_warns(app_paths, config, monkeypatch, capsys):
    config.classify_when = "manual"
    save_config(app_paths, config)
    monkeypatch.setattr(
        "jobscraper.fetch.run_fetch",
        lambda paths, cfg, db: FetchResult(
            channels_total=1,
            channels_ok=1,
            new_posts=1,
        ),
    )

    code = main(["--data-dir", str(app_paths.root), "fetch"])
    out = capsys.readouterr().out

    assert code == 0
    assert "no complete Filter" in out
    assert "Pending" in out
    assert "Classification: manual" in out


def test_config_set_api_key_uses_environment(app_paths, config, monkeypatch):
    monkeypatch.setenv("JOBSCRAPER_AI_API_KEY", "env-key")
    monkeypatch.setattr("sys.stdin", io.StringIO(""))

    code = main(
        ["--data-dir", str(app_paths.root), "config", "set", "ai.api_key", "-"]
    )

    assert code == 0
    assert load_secrets(app_paths)["ai_api_key"] == "env-key"
