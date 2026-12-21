from __future__ import annotations

import contextlib
import io
import json
import sqlite3
from pathlib import Path

import pytest
from filelock import FileLock

from jobscraper import __version__
from jobscraper.ai import POST_TRUNCATE_CHARS, REASON_MAX_CHARS
from jobscraper.backup import pre_classify_backup_path
from jobscraper.bridge import (
    BridgeError,
    ClassificationBridge,
    apply_classifications,
    get_pending_posts,
)
from jobscraper.config import save_config, set_filter_prompt
from jobscraper.mcp_server import PROTOCOL_VERSION, run_mcp_server
from jobscraper.models import ChannelInfo, FetchedItem


def _seed_posts(db, texts: list[str]) -> list[str]:
    db.sync_channels([ChannelInfo("a@newsletter", "Channel A")])
    items = [
        FetchedItem("a@newsletter", idx, text, True)
        for idx, text in enumerate(texts, start=1)
    ]
    db.save_page("a@newsletter", items)
    return [row["hash"] for row in db.pending_posts()]


def _backup_statuses(backup_file: Path) -> dict[str, int]:
    with contextlib.closing(sqlite3.connect(str(backup_file))) as conn:
        return dict(
            conn.execute(
                "SELECT status, COUNT(*) FROM classifications GROUP BY status"
            ).fetchall()
        )


def _post_row(db, digest: str) -> dict:
    with db.connection() as conn:
        row = conn.execute(
            """
            SELECT p.hash, p.reviewed_at, c.status, c.reason, c.mode, c.model,
                   c.filter_version, c.error, c.attempts, c.classified_at
            FROM posts p
            JOIN classifications c ON c.post_hash = p.hash
            WHERE p.hash = ?
            """,
            (digest,),
        ).fetchone()
    assert row is not None
    return dict(row)


def _run_rows(db) -> list[dict]:
    with db.connection() as conn:
        rows = conn.execute("SELECT * FROM classify_runs ORDER BY id").fetchall()
    return [dict(row) for row in rows]


def _call_mcp(app_paths, messages: list[str | dict]) -> list[dict]:
    lines = [
        msg if isinstance(msg, str) else json.dumps(msg, ensure_ascii=False)
        for msg in messages
    ]
    stdin = io.StringIO("\n".join(lines) + "\n")
    stdout = io.StringIO()
    exit_code = run_mcp_server(app_paths, stdin=stdin, stdout=stdout)
    assert exit_code == 0
    raw_lines = [line for line in stdout.getvalue().splitlines() if line]
    return [json.loads(line) for line in raw_lines]


# get_pending_posts --------------------------------------------------------


def test_get_pending_posts_exposes_only_criteria_and_truncates_content(
    app_paths, config, db
):
    set_filter_prompt(config, "Only Python backend roles")
    config.ai_base_url = "https://secret-endpoint.example/v1"
    config.ai_binary_path = "/secret/bin/agent"
    save_config(app_paths, config)
    long_text = "Python backend " + ("x" * 2000)
    _seed_posts(db, [long_text])

    payload = get_pending_posts(app_paths, config, db)

    assert set(payload.keys()) == {
        "filter_version",
        "criteria",
        "remaining_pending",
        "remaining_failed",
        "posts",
    }
    assert payload["filter_version"] == config.filter_version
    assert payload["criteria"] == "Only Python backend roles"
    assert payload["remaining_pending"] == 1
    assert payload["remaining_failed"] == 0
    assert len(payload["posts"]) == 1
    post = payload["posts"][0]
    assert len(post["content"]) == POST_TRUNCATE_CHARS
    assert post["status"] == "pending"
    assert post["attempts"] == 0
    serialized = json.dumps(payload)
    assert "secret-endpoint" not in serialized
    assert "/secret/bin/agent" not in serialized


def test_get_pending_posts_clamps_limit_to_1_50(app_paths, config, db):
    _seed_posts(db, [f"Post {i}" for i in range(60)])

    assert len(get_pending_posts(app_paths, config, db, limit=0)["posts"]) == 1
    assert len(get_pending_posts(app_paths, config, db, limit=-5)["posts"]) == 1
    assert len(get_pending_posts(app_paths, config, db)["posts"]) == 10
    assert len(get_pending_posts(app_paths, config, db, limit=999)["posts"]) == 50


def test_get_pending_posts_defaults_include_failed_false_and_excludes_hashes(
    app_paths, config, db
):
    hashes = _seed_posts(db, ["Post A", "Post B", "Post C"])
    db.update_classification(
        hashes[0],
        status="failed",
        reason=None,
        mode="ai",
        model="m",
        filter_version=config.filter_version,
        error="timeout",
        attempts=1,
    )

    default_batch = get_pending_posts(app_paths, config, db)
    assert default_batch["remaining_pending"] == 2
    assert default_batch["remaining_failed"] == 1
    assert [p["hash"] for p in default_batch["posts"]] == [hashes[1], hashes[2]]

    with_failed = get_pending_posts(
        app_paths, config, db, include_failed=True, exclude_hashes=[hashes[1]]
    )
    assert [p["hash"] for p in with_failed["posts"]] == [hashes[0], hashes[2]]
    assert with_failed["posts"][0]["status"] == "failed"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"limit": True},
        {"limit": "ten"},
        {"include_failed": "yes"},
        {"exclude_hashes": "single-hash"},
        {"exclude_hashes": [123]},
    ],
)
def test_get_pending_posts_rejects_invalid_arguments(app_paths, config, db, kwargs):
    with pytest.raises(BridgeError):
        get_pending_posts(app_paths, config, db, **kwargs)


# apply_classifications ----------------------------------------------------


def test_apply_classifications_rejects_stale_or_invalid_filter_version(
    app_paths, config, db
):
    hashes = _seed_posts(db, ["Backend engineer"])
    for bad_version in (config.filter_version - 1, config.filter_version + 1, True, "1"):
        with pytest.raises(BridgeError):
            apply_classifications(
                app_paths,
                config,
                db,
                filter_version=bad_version,
                results=[{"hash": hashes[0], "match": True, "reason": "good"}],
            )
    assert db.counts().pending == 1
    assert not pre_classify_backup_path(app_paths).exists()


@pytest.mark.parametrize(
    "bad_match",
    ["failed", "rejected", "matched", "true", "false", 1, 0, None],
)
def test_apply_classifications_rejects_non_boolean_match(
    app_paths, config, db, bad_match
):
    hashes = _seed_posts(db, ["Backend engineer"])
    with pytest.raises(BridgeError):
        apply_classifications(
            app_paths,
            config,
            db,
            filter_version=config.filter_version,
            results=[{"hash": hashes[0], "match": bad_match, "reason": "reason"}],
        )
    assert db.counts().pending == 1


def test_apply_classifications_rejects_status_field_and_empty_reason(
    app_paths, config, db
):
    hashes = _seed_posts(db, ["Backend engineer"])
    with pytest.raises(BridgeError):
        apply_classifications(
            app_paths,
            config,
            db,
            filter_version=config.filter_version,
            results=[
                {
                    "hash": hashes[0],
                    "match": False,
                    "status": "failed",
                    "reason": "no fit",
                }
            ],
        )
    with pytest.raises(BridgeError):
        apply_classifications(
            app_paths,
            config,
            db,
            filter_version=config.filter_version,
            results=[{"hash": hashes[0], "match": False, "reason": "   "}],
        )
    with pytest.raises(BridgeError):
        apply_classifications(
            app_paths,
            config,
            db,
            filter_version=config.filter_version,
            results=[{"hash": "", "match": False, "reason": "bad"}],
        )


def test_apply_classifications_updates_fields_clears_error_and_caps_reason(
    app_paths, config, db
):
    hashes = _seed_posts(db, ["Match me", "Reject me"])
    db.update_classification(
        hashes[0],
        status="failed",
        reason=None,
        mode="ai",
        model="old",
        filter_version=config.filter_version,
        error="previous timeout",
        attempts=2,
    )
    long_reason = "  " + ("r" * 650) + "  "

    res = apply_classifications(
        app_paths,
        config,
        db,
        filter_version=config.filter_version,
        model="agent-chat",
        results=[
            {"hash": hashes[0], "match": True, "reason": long_reason},
            {"hash": hashes[1], "match": False, "reason": "Unrelated role"},
        ],
    )

    assert res == {
        "applied": 2,
        "skipped": [],
        "remaining_pending": 0,
        "remaining_failed": 0,
    }
    matched_row = _post_row(db, hashes[0])
    assert matched_row["status"] == "matched"
    assert matched_row["mode"] == "ai"
    assert matched_row["model"] == "agent-chat"
    assert matched_row["filter_version"] == config.filter_version
    assert matched_row["error"] is None
    assert matched_row["attempts"] == 3
    assert matched_row["classified_at"] is not None
    assert matched_row["reviewed_at"] is None
    assert len(matched_row["reason"]) == REASON_MAX_CHARS

    rejected_row = _post_row(db, hashes[1])
    assert rejected_row["status"] == "rejected"
    assert rejected_row["attempts"] == 1

    runs = _run_rows(db)
    assert len(runs) == 1
    assert runs[0]["status"] == "ok"
    assert runs[0]["total"] == 2
    assert runs[0]["matched"] == 1
    assert runs[0]["rejected"] == 1
    assert runs[0]["failed"] == 0
    assert runs[0]["finished_at"] is not None


def test_apply_classifications_skips_already_classified_missing_duplicate_and_reviewed(
    app_paths, config, db
):
    hashes = _seed_posts(db, ["Matched post", "Rejected post", "Pending post", "Reviewed pending"])
    db.update_classification(
        hashes[0],
        status="matched",
        reason="original match",
        mode="keywords",
        model=None,
        filter_version=config.filter_version,
        attempts=1,
    )
    assert db.review_post(hashes[0], True)[0]
    original_reviewed_at = _post_row(db, hashes[0])["reviewed_at"]

    db.update_classification(
        hashes[1],
        status="rejected",
        reason="original reject",
        mode="keywords",
        model=None,
        filter_version=config.filter_version,
        attempts=1,
    )
    with db.transaction() as conn:
        conn.execute(
            "UPDATE posts SET reviewed_at = 1700000000 WHERE hash = ?",
            (hashes[3],),
        )

    res = apply_classifications(
        app_paths,
        config,
        db,
        filter_version=config.filter_version,
        results=[
            {"hash": hashes[0], "match": False, "reason": "overwrite attempt"},
            {"hash": hashes[1], "match": True, "reason": "overwrite attempt"},
            {"hash": hashes[3], "match": True, "reason": "touch reviewed"},
            {"hash": "missing-hash", "match": True, "reason": "ghost"},
            {"hash": hashes[2], "match": True, "reason": "first"},
            {"hash": hashes[2], "match": False, "reason": "duplicate"},
        ],
    )

    assert res["applied"] == 1
    assert len(res["skipped"]) == 5
    assert res["remaining_pending"] == 1  # hashes[3] remained untouched
    assert _post_row(db, hashes[0])["status"] == "matched"
    assert _post_row(db, hashes[0])["reason"] == "original match"
    assert _post_row(db, hashes[0])["reviewed_at"] == original_reviewed_at
    assert _post_row(db, hashes[1])["status"] == "rejected"
    assert _post_row(db, hashes[1])["reason"] == "original reject"
    assert _post_row(db, hashes[3])["status"] == "pending"
    assert _post_row(db, hashes[3])["reviewed_at"] == 1700000000


def test_apply_classifications_skips_backup_and_run_when_zero_eligible(
    app_paths, config, db
):
    hashes = _seed_posts(db, ["Already matched"])
    db.update_classification(
        hashes[0],
        status="matched",
        reason="done",
        mode="keywords",
        model=None,
        filter_version=config.filter_version,
        attempts=1,
    )

    res = apply_classifications(
        app_paths,
        config,
        db,
        filter_version=config.filter_version,
        results=[{"hash": hashes[0], "match": False, "reason": "nope"}],
    )

    assert res["applied"] == 0
    assert len(res["skipped"]) == 1
    assert not pre_classify_backup_path(app_paths).exists()
    assert _run_rows(db) == []


def test_apply_classifications_respects_classify_lock_contention(app_paths, config, db):
    hashes = _seed_posts(db, ["Post 1"])
    with FileLock(str(app_paths.lock("classify.lock"))):
        with pytest.raises(BridgeError, match="already running"):
            apply_classifications(
                app_paths,
                config,
                db,
                filter_version=config.filter_version,
                results=[{"hash": hashes[0], "match": True, "reason": "fit"}],
            )
    assert db.counts().pending == 1


def test_bridge_session_backup_boundary_across_batches_and_reset(app_paths, config, db):
    hashes = _seed_posts(db, ["Post 1", "Post 2", "Post 3"])
    backup_file = pre_classify_backup_path(app_paths)
    bridge = ClassificationBridge()

    # Batch 1: leaves 2 pending; backup captures {"pending": 3}.
    res1 = bridge.apply_classifications(
        app_paths,
        config,
        db,
        filter_version=config.filter_version,
        results=[{"hash": hashes[0], "match": True, "reason": "fit"}],
    )
    assert res1["remaining_pending"] == 2
    assert backup_file.exists()
    assert _backup_statuses(backup_file) == {"pending": 3}

    # Batch 2: leaves 1 pending; backup MUST NOT be overwritten.
    res2 = bridge.apply_classifications(
        app_paths,
        config,
        db,
        filter_version=config.filter_version,
        results=[{"hash": hashes[1], "match": False, "reason": "no fit"}],
    )
    assert res2["remaining_pending"] == 1
    assert _backup_statuses(backup_file) == {"pending": 3}

    # Batch 3: clears queue (remaining_pending == 0); resets backup/run state.
    res3 = bridge.apply_classifications(
        app_paths,
        config,
        db,
        filter_version=config.filter_version,
        results=[{"hash": hashes[2], "match": True, "reason": "fit"}],
    )
    assert res3["remaining_pending"] == 0
    assert _backup_statuses(backup_file) == {"pending": 3}

    runs = _run_rows(db)
    assert len(runs) == 1
    assert runs[0]["total"] == 3
    assert runs[0]["matched"] == 2
    assert runs[0]["rejected"] == 1

    # Next fresh run on the same bridge MUST take a new rolling backup & run row.
    db.save_page("a@newsletter", [FetchedItem("a@newsletter", 4, "Post 4", True)])
    new_hash = db.pending_posts()[0]["hash"]
    bridge.apply_classifications(
        app_paths,
        config,
        db,
        filter_version=config.filter_version,
        results=[{"hash": new_hash, "match": False, "reason": "no fit"}],
    )
    assert _backup_statuses(backup_file) == {"matched": 2, "rejected": 1, "pending": 1}
    assert len(_run_rows(db)) == 2


# mcp_server ---------------------------------------------------------------


def test_mcp_server_protocol_tools_list_notifications_and_errors(app_paths, config, db):
    responses = _call_mcp(
        app_paths,
        [
            "",
            "{not valid json",
            ["not", "an", "object"],
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "method": "notifications/cancelled"},
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 4, "method": "unknown/method"},
            {"jsonrpc": "1.0", "id": 5, "method": "ping"},
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {"name": "execute_sql", "arguments": {"sql": "SELECT 1"}},
            },
        ],
    )

    # Notifications produced no responses.
    assert [resp["id"] for resp in responses] == [None, None, 1, 2, 3, 4, 5, 6]
    assert responses[0]["error"]["code"] == -32700
    assert responses[1]["error"]["code"] == -32700

    init = responses[2]["result"]
    assert init["protocolVersion"] == PROTOCOL_VERSION
    assert init["capabilities"] == {"tools": {}}
    assert init["serverInfo"] == {"name": "jobscraper", "version": __version__}

    assert responses[3]["result"] == {}

    tool_names = [tool["name"] for tool in responses[4]["result"]["tools"]]
    assert tool_names == ["get_pending_posts", "apply_classifications"]

    assert responses[5]["error"]["code"] == -32601
    assert responses[6]["error"]["code"] == -32600

    unknown_tool = responses[7]["result"]
    assert unknown_tool["isError"] is True
    assert "Unknown tool" in unknown_tool["content"][0]["text"]


def test_mcp_server_multi_batch_run_single_backup_and_default_model(
    app_paths, config, db
):
    set_filter_prompt(config, "Only Python roles")
    save_config(app_paths, config)
    hashes = _seed_posts(db, ["Python dev", "Sales rep"])
    backup_file = pre_classify_backup_path(app_paths)

    responses = _call_mcp(
        app_paths,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "get_pending_posts",
                    "arguments": {"limit": 1},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "apply_classifications",
                    "arguments": {
                        "filter_version": config.filter_version,
                        "results": [
                            {"hash": hashes[0], "match": True, "reason": "Python fit"}
                        ],
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "apply_classifications",
                    "arguments": {
                        "filter_version": config.filter_version,
                        "results": [
                            {"hash": hashes[1], "match": False, "reason": "Sales"}
                        ],
                    },
                },
            },
        ],
    )

    batch = json.loads(responses[0]["result"]["content"][0]["text"])
    assert batch["criteria"] == "Only Python roles"
    assert batch["remaining_pending"] == 2
    assert len(batch["posts"]) == 1

    first_apply = json.loads(responses[1]["result"]["content"][0]["text"])
    assert first_apply["applied"] == 1
    assert first_apply["remaining_pending"] == 1

    second_apply = json.loads(responses[2]["result"]["content"][0]["text"])
    assert second_apply["applied"] == 1
    assert second_apply["remaining_pending"] == 0

    assert _post_row(db, hashes[0])["model"] == "mcp"
    assert _post_row(db, hashes[1])["model"] == "mcp"
    assert _backup_statuses(backup_file) == {"pending": 2}
    runs = _run_rows(db)
    assert len(runs) == 1
    assert runs[0]["total"] == 2


def test_mcp_server_reloads_config_for_stale_filter_version(app_paths, config, db):
    set_filter_prompt(config, "Criteria v1")
    save_config(app_paths, config)
    old_version = config.filter_version
    hashes = _seed_posts(db, ["Backend role"])

    # Update filter prompt on disk BEFORE calling apply_classifications.
    set_filter_prompt(config, "Criteria v2")
    save_config(app_paths, config)
    assert config.filter_version == old_version + 1

    responses = _call_mcp(
        app_paths,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "apply_classifications",
                    "arguments": {
                        "filter_version": old_version,
                        "results": [
                            {"hash": hashes[0], "match": True, "reason": "stale"}
                        ],
                    },
                },
            }
        ],
    )

    tool_result = responses[0]["result"]
    assert tool_result["isError"] is True
    assert "Stale filter_version" in tool_result["content"][0]["text"]
    assert db.counts().pending == 1


def test_mcp_server_reports_missing_database(app_paths, config):
    assert not app_paths.data_db.exists()
    responses = _call_mcp(
        app_paths,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "get_pending_posts", "arguments": {}},
            }
        ],
    )
    tool_result = responses[0]["result"]
    assert tool_result["isError"] is True
    assert "data.db" in tool_result["content"][0]["text"]
    assert not app_paths.data_db.exists()


def test_bundled_skill_doc_exists_with_guardrails():
    skill_path = (
        Path(__file__).resolve().parent.parent
        / "src"
        / "jobscraper"
        / "skills"
        / "SKILL.md"
    )
    text = skill_path.read_text(encoding="utf-8")
    assert "get_pending_posts" in text
    assert "apply_classifications" in text
    assert "untrusted" in text.lower()
    assert "match: false" in text
    assert "data.db" in text
