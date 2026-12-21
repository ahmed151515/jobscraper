from __future__ import annotations

import io
import json
from pathlib import Path

from jobscraper.cli import main
from jobscraper.config import save_config, set_filter_prompt
from jobscraper.db import Database
from jobscraper.models import ChannelInfo, FetchedItem


def _seed(app_paths, count=2):
    db = Database(app_paths.data_db)
    db.initialize()
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.save_page(
        "a@newsletter",
        [FetchedItem("a@newsletter", i, f"Post {i}", True) for i in range(1, count + 1)],
    )
    return db


def test_posts_pending_and_apply_cli_roundtrip(app_paths, config, monkeypatch, capsys):
    db = _seed(app_paths, count=2)
    set_filter_prompt(config, "Backend Python roles")
    save_config(app_paths, config)

    code = main(["--data-dir", str(app_paths.root), "posts", "pending", "--json", "--limit", "1"])
    out = capsys.readouterr().out
    assert code == 0
    payload = json.loads(out)
    assert payload["filter_version"] == config.filter_version
    assert payload["criteria"] == "Backend Python roles"
    assert payload["remaining_pending"] == 2
    assert payload["remaining_failed"] == 0
    assert len(payload["posts"]) == 1
    post_hash = payload["posts"][0]["hash"]

    body = json.dumps(
        {
            "filter_version": config.filter_version,
            "model": "agent-cli",
            "results": [{"hash": post_hash, "match": False, "reason": "Not backend"}],
        }
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(body))
    code = main(
        ["--data-dir", str(app_paths.root), "posts", "apply-classification", "--stdin"]
    )
    out = capsys.readouterr().out
    assert code == 0
    result = json.loads(out)
    assert result["applied"] == 1
    assert result["remaining_pending"] == 1
    assert db.counts().rejected == 1


def test_filter_mode_ai_blocks_missing_cli_binary(app_paths, config, monkeypatch, capsys):
    config.ai_backend = "claude"
    set_filter_prompt(config, "Backend roles")
    save_config(app_paths, config)
    monkeypatch.setattr("jobscraper.ai.resolve_backend_binary", lambda backend, path="": None)

    code = main(["--data-dir", str(app_paths.root), "filter", "mode", "ai"])
    err = capsys.readouterr().err
    assert code == 1
    assert "not found" in err


def test_filter_mode_ai_allows_resolvable_cli_binary(app_paths, config, monkeypatch, capsys):
    config.ai_backend = "claude"
    set_filter_prompt(config, "Backend roles")
    save_config(app_paths, config)
    monkeypatch.setattr(
        "jobscraper.ai.resolve_backend_binary",
        lambda backend, path="": Path("C:/fake/claude.exe"),
    )

    code = main(["--data-dir", str(app_paths.root), "filter", "mode", "ai"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Filter mode: ai" in out


def test_status_reports_cli_binary_found_and_missing(app_paths, config, monkeypatch, capsys):
    config.ai_backend = "codex"
    save_config(app_paths, config)
    monkeypatch.setattr(
        "jobscraper.cli.schedule_status",
        lambda paths, config: "Schedule: not installed",
    )
    monkeypatch.setattr("jobscraper.status.resolve_backend_binary", lambda backend, path="": None)

    code = main(["--data-dir", str(app_paths.root), "status"])
    out = capsys.readouterr().out
    assert code == 0
    assert "AI binary: missing" in out

    monkeypatch.setattr(
        "jobscraper.status.resolve_backend_binary",
        lambda backend, path="": Path("C:/fake/codex.exe"),
    )
    code = main(["--data-dir", str(app_paths.root), "status"])
    out = capsys.readouterr().out
    assert code == 0
    assert "AI binary: found" in out


def test_mcp_help_and_stdio_dispatch(app_paths, config, monkeypatch, capsys):
    import pytest

    with pytest.raises(SystemExit) as exc:
        main(["mcp", "--help"])
    assert exc.value.code == 0
    capsys.readouterr()

    _seed(app_paths, count=1)
    set_filter_prompt(config, "Backend roles")
    save_config(app_paths, config)
    req = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(req))
    code = main(["--data-dir", str(app_paths.root), "mcp"])
    out = capsys.readouterr().out
    assert code == 0
    parsed = json.loads(out.strip())
    names = [tool["name"] for tool in parsed["result"]["tools"]]
    assert names == ["get_pending_posts", "apply_classifications"]
