from __future__ import annotations

import contextlib
import sqlite3
import threading

import pytest
from filelock import FileLock

from jobscraper.ai import AIError, AIFatalError, AITimeoutError
from jobscraper.backup import pre_classify_backup_path
from jobscraper.classify import run_classify
from jobscraper.config import save_config, set_filter_keywords, set_filter_mode, set_filter_prompt
from jobscraper.models import AIResult, ChannelInfo, FetchedItem


@pytest.fixture(autouse=True)
def _fake_keyring(monkeypatch):
    store: dict[tuple[str, str], str] = {}

    class FakeKeyring:
        def get_password(self, service_name: str, username: str) -> str | None:
            return store.get((service_name, username))

        def set_password(self, service_name: str, username: str, password: str) -> None:
            store[(service_name, username)] = password

        def delete_password(self, service_name: str, username: str) -> None:
            store.pop((service_name, username), None)

    monkeypatch.delenv("JOBSCRAPER_AI_API_KEY", raising=False)
    monkeypatch.setattr("jobscraper.secrets._default_keyring_backend", lambda: FakeKeyring())


def _seed(db):
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.save_page(
        "a@newsletter",
        [
            FetchedItem("a@newsletter", 1, "Backend developer", True),
            FetchedItem("a@newsletter", 2, "Frontend developer", True),
        ],
    )


def test_keyword_classification(app_paths, config, db):
    _seed(db)
    set_filter_keywords(config, ["backend"])
    save_config(app_paths, config)
    result = run_classify(app_paths, config, db)
    assert result.total == 2
    assert result.matched == 1
    assert result.rejected == 1
    assert db.counts().unreviewed == 1


def test_keyword_classification_reports_progress(app_paths, config, db):
    _seed(db)
    set_filter_keywords(config, ["backend"])
    save_config(app_paths, config)
    updates = []

    def progress(done, total, note, result):
        updates.append((done, total, note, result.matched, result.rejected))

    run_classify(app_paths, config, db, progress=progress)

    assert updates[0][:3] == (0, 2, "")
    assert updates[-1] == (2, 2, "", 1, 1)


def test_ai_classification_reports_batch_progress(app_paths, config, db):
    _seed(db)
    set_filter_prompt(config, "Only backend jobs")
    config.ai_model = "fake"
    set_filter_mode(config, "ai")
    save_config(app_paths, config)

    class FakeClient:
        def __init__(self, ai_config):
            pass

        def classify_batch(self, posts):
            return [AIResult("Backend" in item["content"], "fake") for item in posts]

    updates = []

    def progress(done, total, note, result):
        updates.append((done, total, note))

    run_classify(
        app_paths,
        config,
        db,
        ai_client_factory=FakeClient,
        progress=progress,
    )

    assert updates[0] == (0, 2, "")
    assert (0, 2, "AI request 1/1") in updates
    assert updates[-1] == (2, 2, "")


def test_ai_success(app_paths, config, db):
    _seed(db)
    set_filter_prompt(config, "Only backend jobs")
    config.ai_model = "fake"
    set_filter_mode(config, "ai")
    save_config(app_paths, config)

    class FakeClient:
        def __init__(self, ai_config):
            assert ai_config.criteria == "Only backend jobs"

        def classify_batch(self, posts):
            return [AIResult("Backend" in item["content"], "fake") for item in posts]

    result = run_classify(app_paths, config, db, ai_client_factory=FakeClient)
    assert result.matched == 1
    assert result.rejected == 1


def test_ai_classification_uses_configured_timeout(app_paths, config, db):
    _seed(db)
    set_filter_prompt(config, "Only backend jobs")
    config.ai_model = "fake"
    config.ai_timeout_seconds = 240
    set_filter_mode(config, "ai")
    save_config(app_paths, config)
    seen = []

    class FakeClient:
        def __init__(self, ai_config):
            seen.append(ai_config)

        def classify_batch(self, posts):
            return [AIResult(False, "fake") for _ in posts]

    run_classify(app_paths, config, db, ai_client_factory=FakeClient)

    assert seen[0].timeout == 240


def test_ai_classification_uses_configured_batch_size(app_paths, config, db):
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.save_page(
        "a@newsletter",
        [FetchedItem("a@newsletter", i, f"Post {i}", True) for i in range(1, 8)],
    )
    set_filter_prompt(config, "Only backend jobs")
    config.ai_model = "fake"
    config.ai_batch_size = 3
    set_filter_mode(config, "ai")
    save_config(app_paths, config)

    batch_sizes = []

    class FakeClient:
        def __init__(self, ai_config):
            pass

        def classify_batch(self, posts):
            batch_sizes.append(len(posts))
            return [AIResult(False, "fake") for _ in posts]

    notes = []

    def progress(done, total, note, result):
        if note:
            notes.append(note)

    run_classify(
        app_paths, config, db, ai_client_factory=FakeClient, progress=progress
    )

    assert batch_sizes == [3, 3, 1]
    assert notes == ["AI request 1/3", "AI request 2/3", "AI request 3/3"]


def test_ai_failure_retries(app_paths, config, db):
    _seed(db)
    set_filter_prompt(config, "Only backend jobs")
    config.ai_model = "fake"
    set_filter_mode(config, "ai")
    save_config(app_paths, config)

    class BrokenClient:
        def __init__(self, ai_config):
            pass

        def classify_batch(self, posts):
            raise AIError("down")

    result = run_classify(app_paths, config, db, ai_client_factory=BrokenClient)
    assert result.failed == 2
    assert db.counts().failed == 2
    assert all(post["attempts"] == 1 for post in db.pending_posts())


def test_classify_skips_when_lock_is_held(app_paths, config, db):
    _seed(db)
    set_filter_keywords(config, ["backend"])
    save_config(app_paths, config)

    with FileLock(str(app_paths.lock("classify.lock"))):
        result = run_classify(app_paths, config, db)

    assert result.skipped is True
    assert "already running" in result.message
    assert db.counts().pending == 2


def _seed_many(db, count: int):
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.save_page(
        "a@newsletter",
        [FetchedItem("a@newsletter", i, f"Post {i}", True) for i in range(1, count + 1)],
    )


def test_ai_fatal_error_on_first_batch_aborts_without_writes_or_backup(app_paths, config, db):
    _seed_many(db, 4)
    set_filter_prompt(config, "Only backend jobs")
    config.ai_model = "fake"
    config.ai_batch_size = 2
    set_filter_mode(config, "ai")
    save_config(app_paths, config)

    calls = 0

    class FatalFirstClient:
        def __init__(self, ai_config):
            pass

        def classify_batch(self, posts):
            nonlocal calls
            calls += 1
            raise AIFatalError("quota exhausted")

    with pytest.raises(AIFatalError, match="quota exhausted"):
        run_classify(app_paths, config, db, ai_client_factory=FatalFirstClient)

    assert calls == 1
    assert db.counts().pending == 4
    assert db.counts().failed == 0
    assert all(post["attempts"] == 0 for post in db.pending_posts())
    assert not pre_classify_backup_path(app_paths).exists()

    latest = db.latest_classify_run()
    assert latest is not None
    assert latest["status"] == "error"
    assert "quota exhausted" in latest["error"]


def test_ai_fatal_error_mid_run_leaves_current_and_remaining_pending(app_paths, config, db):
    _seed_many(db, 6)
    set_filter_prompt(config, "Only backend jobs")
    config.ai_model = "fake"
    config.ai_batch_size = 2
    set_filter_mode(config, "ai")
    save_config(app_paths, config)

    calls = 0

    class FatalSecondClient:
        def __init__(self, ai_config):
            pass

        def classify_batch(self, posts):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise AIFatalError("auth expired")
            return [AIResult(True, "ok") for _ in posts]

    with pytest.raises(AIFatalError, match="auth expired"):
        run_classify(app_paths, config, db, ai_client_factory=FatalSecondClient)

    assert calls == 2
    assert db.counts().unreviewed == 2
    assert db.counts().pending == 4
    assert db.counts().failed == 0
    assert all(post["attempts"] == 0 for post in db.pending_posts())

    backup_file = pre_classify_backup_path(app_paths)
    assert backup_file.exists()
    with contextlib.closing(sqlite3.connect(str(backup_file))) as conn:
        statuses = dict(
            conn.execute(
                "SELECT status, COUNT(*) FROM classifications GROUP BY status"
            ).fetchall()
        )
    assert statuses == {"pending": 6}

    latest = db.latest_classify_run()
    assert latest is not None
    assert latest["status"] == "error"
    assert latest["matched"] == 2
    assert latest["failed"] == 0
    assert "auth expired" in latest["error"]


def test_ai_transient_timeout_marks_only_that_batch_failed_and_continues(app_paths, config, db):
    _seed_many(db, 4)
    set_filter_prompt(config, "Only backend jobs")
    config.ai_model = "fake"
    config.ai_batch_size = 2
    set_filter_mode(config, "ai")
    save_config(app_paths, config)

    calls = 0

    class FlakyClient:
        def __init__(self, ai_config):
            pass

        def classify_batch(self, posts):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise AITimeoutError("timed out")
            return [AIResult(True, "ok") for _ in posts]

    result = run_classify(app_paths, config, db, ai_client_factory=FlakyClient)
    assert calls == 2
    assert result.failed == 2
    assert result.matched == 2
    assert db.counts().failed == 2
    assert db.counts().unreviewed == 2
    assert all(post["attempts"] == 1 for post in db.pending_posts())
    assert pre_classify_backup_path(app_paths).exists()


def test_classify_skips_backup_when_no_posts_and_replaces_on_next_run(app_paths, config, db):
    set_filter_keywords(config, ["backend"])
    save_config(app_paths, config)

    backup_file = pre_classify_backup_path(app_paths)
    empty_result = run_classify(app_paths, config, db)
    assert empty_result.total == 0
    assert not backup_file.exists()

    _seed(db)
    run_classify(app_paths, config, db)
    assert backup_file.exists()
    with contextlib.closing(sqlite3.connect(str(backup_file))) as conn:
        statuses = dict(
            conn.execute(
                "SELECT status, COUNT(*) FROM classifications GROUP BY status"
            ).fetchall()
        )
    assert statuses == {"pending": 2}

    # Add a third pending post and run again: backup should reflect the new pre-run state.
    db.save_page("a@newsletter", [FetchedItem("a@newsletter", 3, "Backend lead", True)])
    run_classify(app_paths, config, db)
    with contextlib.closing(sqlite3.connect(str(backup_file))) as conn:
        statuses2 = dict(
            conn.execute(
                "SELECT status, COUNT(*) FROM classifications GROUP BY status"
            ).fetchall()
        )
    assert statuses2 == {"matched": 1, "rejected": 1, "pending": 1}


def test_classify_default_factory_uses_backend_registry(app_paths, config, db, monkeypatch):
    _seed(db)
    set_filter_prompt(config, "Only backend jobs")
    config.ai_backend = "codex"
    config.ai_binary_path = "/custom/codex"
    set_filter_mode(config, "ai")
    save_config(app_paths, config)

    from jobscraper import ai

    seen = []

    class FakeRegisteredClient:
        def __init__(self, ai_config):
            seen.append(ai_config)

        def classify_batch(self, posts):
            return [AIResult("Backend" in p["content"], "ok") for p in posts]

    monkeypatch.setattr(ai, "_BACKEND_FACTORIES", dict(ai._BACKEND_FACTORIES))
    ai.register_backend("codex", FakeRegisteredClient)

    result = run_classify(app_paths, config, db)
    assert result.matched == 1
    assert result.rejected == 1
    assert len(seen) == 1
    assert seen[0].backend == "codex"
    assert seen[0].binary_path == "/custom/codex"


def test_keyword_classification_emits_structured_events(app_paths, config, db):
    _seed(db)
    set_filter_keywords(config, ["backend"])
    save_config(app_paths, config)
    events: list[dict] = []

    run_classify(app_paths, config, db, on_event=events.append)

    for event in events:
        assert set(event.keys()) == {"kind", "phase", "message", "data"}
        assert event["kind"] == "classify"
        assert event["phase"] in {"start", "batch", "post", "error", "cancelled", "done"}
        assert isinstance(event["message"], str)
        assert isinstance(event["data"], dict)

    assert events[0]["phase"] == "start"
    assert events[-1]["phase"] == "done"
    post_events = [e for e in events if e["phase"] == "post"]
    assert len(post_events) == 2
    assert {e["data"]["status"] for e in post_events} == {"matched", "rejected"}


def test_ai_classification_emits_batch_post_and_error_events(app_paths, config, db):
    _seed_many(db, 4)
    set_filter_prompt(config, "Only backend jobs")
    config.ai_model = "fake-model"
    config.ai_batch_size = 2
    set_filter_mode(config, "ai")
    save_config(app_paths, config)
    events: list[dict] = []
    calls = 0

    class FlakyClient:
        def __init__(self, ai_config):
            pass

        def classify_batch(self, posts):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise AIError("temporary error")
            return [AIResult(True, "great fit") for _ in posts]

    run_classify(
        app_paths,
        config,
        db,
        ai_client_factory=FlakyClient,
        on_event=events.append,
    )

    assert events[0]["phase"] == "start"
    assert events[-1]["phase"] == "done"
    batch_starts = [
        e for e in events if e["phase"] == "batch" and e["data"].get("status") == "start"
    ]
    assert len(batch_starts) == 2
    errors = [e for e in events if e["phase"] == "error"]
    assert len(errors) == 1
    assert "temporary error" in errors[0]["message"]
    post_events = [e for e in events if e["phase"] == "post"]
    assert len(post_events) == 4
    assert [e["data"]["status"] for e in post_events] == [
        "failed",
        "failed",
        "matched",
        "matched",
    ]


def test_ai_classification_cancel_between_batches_records_cancelled_run(
    app_paths, config, db
):
    _seed_many(db, 6)
    set_filter_prompt(config, "Only backend jobs")
    config.ai_model = "fake-model"
    config.ai_batch_size = 2
    set_filter_mode(config, "ai")
    save_config(app_paths, config)
    cancel = threading.Event()
    events: list[dict] = []
    calls = 0

    class CancellingClient:
        def __init__(self, ai_config):
            pass

        def classify_batch(self, posts):
            nonlocal calls
            calls += 1
            if calls == 2:
                cancel.set()
                raise AIError("aborted due to cancel")
            return [AIResult(True, "fit") for _ in posts]

    result = run_classify(
        app_paths,
        config,
        db,
        ai_client_factory=CancellingClient,
        on_event=events.append,
        cancel_event=cancel,
    )

    assert calls == 2
    assert result.matched == 2
    assert result.failed == 0
    assert result.message == "Cancelled by user"
    assert db.counts().unreviewed == 2
    assert db.counts().pending == 4
    assert db.counts().failed == 0
    latest = db.latest_classify_run()
    assert latest["status"] == "error"
    assert latest["error"] == "Cancelled by user"
    assert events[-1]["phase"] == "cancelled"
    assert events[-1]["message"] == "Cancelled by user"


def test_ai_classification_forwards_cancel_event_to_cli_runner(
    app_paths, config, db
):
    from jobscraper.cli_runner import get_cancel_event

    _seed_many(db, 2)
    set_filter_prompt(config, "Only backend jobs")
    config.ai_model = "fake-model"
    set_filter_mode(config, "ai")
    save_config(app_paths, config)
    cancel = threading.Event()
    seen_cancel: list[threading.Event | None] = []

    class InspectingClient:
        def __init__(self, ai_config):
            pass

        def classify_batch(self, posts):
            seen_cancel.append(get_cancel_event())
            return [AIResult(True, "fit") for _ in posts]

    run_classify(
        app_paths,
        config,
        db,
        ai_client_factory=InspectingClient,
        cancel_event=cancel,
    )

    assert seen_cancel == [cancel]
    assert get_cancel_event() is None
