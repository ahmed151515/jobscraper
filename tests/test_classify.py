from __future__ import annotations

from filelock import FileLock

from jobscraper.ai import AIError
from jobscraper.classify import run_classify
from jobscraper.config import save_config, set_filter_keywords, set_filter_mode, set_filter_prompt
from jobscraper.models import AIResult, ChannelInfo, FetchedItem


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
