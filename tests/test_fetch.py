from __future__ import annotations

import json
import sys
import threading

import pytest
from filelock import FileLock

from jobscraper.errors import FetchLocked, SourceError, WhatsAppError
from jobscraper.fetch import _collect_pages, run_fetch
from jobscraper.models import ChannelInfo, FetchedItem
from jobscraper.wuzzuf import WuzzufFetchSummary


def _items(start: int, end: int, channel: str = "a@newsletter") -> list[FetchedItem]:
    return [
        FetchedItem(channel, number, f"Post {number}", True)
        for number in range(start, end + 1)
    ]


class FakeSession:
    def __init__(self, pages: dict[int, list[FetchedItem]]):
        self.pages = pages
        self.calls: list[int] = []
        self.started = False
        self.stopped = False
        self.fatal = threading.Event()
        self.is_connected = True

    def start(self):
        self.started = True
        return self

    def stop(self):
        self.stopped = True

    def fetch_page(self, channel_jid: str, count: int, before: int):
        self.calls.append(before)
        return self.pages.get(before, [])[:count]


def test_collect_initial_page_only():
    session = FakeSession({0: _items(101, 110)})
    assert len(_collect_pages(session, "a@newsletter", 0)) == 10
    assert session.calls == [0]


def test_collect_until_cursor():
    session = FakeSession(
        {
            0: _items(106, 155),
            106: list(reversed(_items(56, 105))),
        }
    )
    collected = _collect_pages(session, "a@newsletter", 100)
    assert collected[0].server_id == 106
    assert collected[-1].server_id == 56
    assert session.calls == [0, 106]


def test_collect_pages_refuses_to_skip_an_endless_backlog():
    class Endless:
        def __init__(self):
            self.calls = 0

        def fetch_page(self, channel_jid, count, before):
            self.calls += 1
            high = 100_000 - self.calls * count
            return [
                FetchedItem(channel_jid, high - offset, f"Post {high - offset}", True)
                for offset in range(count)
            ]

    with pytest.raises(WhatsAppError, match="cursor not advanced"):
        _collect_pages(Endless(), "a@newsletter", 1)


def test_run_fetch_persists_and_stops(app_paths, config, db):
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.set_channel_enabled("a@newsletter", True)
    fake = FakeSession({0: _items(1, 2)})
    result = run_fetch(
        app_paths,
        config,
        db,
        session_factory=lambda *args, **kwargs: fake,
    )
    assert result.channels_ok == 1
    assert result.new_posts == 2
    assert fake.started and fake.stopped
    assert db.counts().pending == 2
    assert db.list_channels()[0]["last_server_id"] == 2


def test_run_fetch_keeps_first_page_when_second_page_save_fails(
    app_paths, config, db, monkeypatch
):
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.set_channel_enabled("a@newsletter", True)
    db.save_page(
        "a@newsletter",
        [
            FetchedItem("a@newsletter", number, "", False)
            for number in range(1, 6)
        ],
        fetched_at=123,
    )
    assert db.list_channels()[0]["last_server_id"] == 5

    fake = FakeSession({0: _items(6, 55), 6: _items(1, 50)})
    real_save = db.save_page
    calls = 0

    def fail_second(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("disk full")
        return real_save(*args, **kwargs)

    monkeypatch.setattr(db, "save_page", fail_second)

    result = run_fetch(
        app_paths,
        config,
        db,
        session_factory=lambda *args, **kwargs: fake,
    )

    assert result.channels_failed == 1
    assert result.new_posts == 50
    assert db.counts().pending == 50
    channel = db.list_channels()[0]
    assert channel["last_server_id"] == 5
    assert channel["last_fetched_at"] == 123
    assert "disk full" in (channel["last_error"] or "")


def test_run_fetch_persists_all_pages_and_advances_cursor(
    app_paths, config, db
):
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.set_channel_enabled("a@newsletter", True)
    db.save_page(
        "a@newsletter",
        [
            FetchedItem("a@newsletter", number, "", False)
            for number in range(1, 6)
        ],
    )

    fake = FakeSession({0: _items(6, 55), 6: _items(1, 50)})
    result = run_fetch(
        app_paths,
        config,
        db,
        session_factory=lambda *args, **kwargs: fake,
    )

    assert result.channels_ok == 1
    assert result.channels_failed == 0
    assert result.new_posts == 50
    assert db.counts().pending == 50
    assert db.list_channels()[0]["last_server_id"] == 55


def test_run_fetch_ignores_posts_at_or_below_cursor(app_paths, config, db):
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.set_channel_enabled("a@newsletter", True)

    # Contentless items advance the cursor without creating Posts.
    db.save_page(
        "a@newsletter",
        [
            FetchedItem("a@newsletter", number, "", False)
            for number in range(98, 101)
        ],
    )
    assert db.list_channels()[0]["last_server_id"] == 100

    fake = FakeSession({0: _items(98, 102)})
    result = run_fetch(
        app_paths,
        config,
        db,
        session_factory=lambda *args, **kwargs: fake,
    )

    assert result.new_posts == 2
    assert db.counts().pending == 2
    assert db.list_channels()[0]["last_server_id"] == 102


def test_run_fetch_skips_when_fetch_lock_is_held(app_paths, config, db):
    fake = FakeSession({})
    with FileLock(str(app_paths.lock("fetch.lock"))):
        result = run_fetch(
            app_paths,
            config,
            db,
            session_factory=lambda *args, **kwargs: fake,
        )

    assert result.skipped is True
    assert "already running" in result.message
    assert fake.started is False


def test_run_fetch_raises_when_whatsapp_lock_is_held(app_paths, config, db):
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.set_channel_enabled("a@newsletter", True)
    fake = FakeSession({})
    with FileLock(str(app_paths.lock("whatsapp.lock"))):
        try:
            run_fetch(
                app_paths,
                config,
                db,
                session_factory=lambda *args, **kwargs: fake,
            )
        except FetchLocked as exc:
            assert "WhatsApp is busy" in str(exc)
        else:
            raise AssertionError("FetchLocked was not raised")

    assert fake.started is False
    assert not FileLock(str(app_paths.lock("fetch.lock"))).is_locked


def test_run_fetch_skips_whatsapp_lock_when_no_enabled_channels(
    app_paths, config, db, monkeypatch
):
    monkeypatch.delitem(sys.modules, "jobscraper.whatsapp", raising=False)
    monkeypatch.delitem(sys.modules, "neonize", raising=False)
    config.wuzzuf.enabled = False

    def forbid_whatsapp(*args, **kwargs):
        raise AssertionError("WhatsApp session_factory must not be called")

    with FileLock(str(app_paths.lock("whatsapp.lock"))):
        result = run_fetch(
            app_paths,
            config,
            db,
            session_factory=forbid_whatsapp,
        )

    assert result.skipped is False
    assert result.channels_total == 0
    assert result.sources_total == 0
    assert "No enabled Channels" in result.message
    assert "jobscraper.whatsapp" not in sys.modules
    assert "neonize" not in sys.modules


def test_run_fetch_source_wuzzuf_skips_whatsapp_lock_and_import(
    app_paths, config, db, monkeypatch
):
    monkeypatch.delitem(sys.modules, "jobscraper.whatsapp", raising=False)
    monkeypatch.delitem(sys.modules, "neonize", raising=False)

    def forbid_whatsapp(*args, **kwargs):
        raise AssertionError("WhatsApp session_factory must not be called")

    def fake_wuzzuf(database, wuzzuf_cfg):
        return WuzzufFetchSummary(
            new_posts=3, skipped_seen=4, fetched=7, completed=True, truncated=False
        )

    # Holding whatsapp.lock must NOT block --source wuzzuf
    with FileLock(str(app_paths.lock("whatsapp.lock"))):
        result = run_fetch(
            app_paths,
            config,
            db,
            source="wuzzuf",
            session_factory=forbid_whatsapp,
            wuzzuf_runner=fake_wuzzuf,
        )

    assert "jobscraper.whatsapp" not in sys.modules
    assert "neonize" not in sys.modules
    assert result.new_posts == 3
    assert result.sources_total == 1
    assert result.sources_ok == 1
    assert result.sources_failed == 0
    assert result.sources["wuzzuf"]["new"] == 3
    assert result.sources["wuzzuf"]["skipped_seen"] == 4
    assert result.sources["wuzzuf"]["fetched"] == 7

    run = db.latest_fetch_run()
    assert run["status"] == "ok"
    assert run["sources_total"] == 1
    assert run["sources_ok"] == 1
    assert run["sources_failed"] == 0
    assert json.loads(run["sources_json"])["wuzzuf"]["new"] == 3


def test_run_fetch_skips_disabled_wuzzuf_on_combined_run(app_paths, config, db):
    config.wuzzuf.enabled = False
    called = False

    def fake_wuzzuf(database, wuzzuf_cfg):
        nonlocal called
        called = True
        return WuzzufFetchSummary()

    fake = FakeSession({})
    result = run_fetch(
        app_paths,
        config,
        db,
        session_factory=lambda *args, **kwargs: fake,
        wuzzuf_runner=fake_wuzzuf,
    )
    assert called is False
    assert result.sources_total == 0


def test_run_fetch_combined_isolates_wuzzuf_failure_from_whatsapp(
    app_paths, config, db
):
    config.wuzzuf.enabled = True
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.set_channel_enabled("a@newsletter", True)
    fake = FakeSession({0: _items(1, 2)})

    def failing_wuzzuf(database, wuzzuf_cfg):
        raise SourceError("Wuzzuf blocked or rate-limited request (HTTP 403)")

    result = run_fetch(
        app_paths,
        config,
        db,
        session_factory=lambda *args, **kwargs: fake,
        wuzzuf_runner=failing_wuzzuf,
    )

    assert result.channels_ok == 1
    assert result.new_posts == 2
    assert result.sources_total == 2
    assert result.sources_ok == 1
    assert result.sources_failed == 1
    assert any("403" in err for err in result.errors)
    assert db.latest_fetch_run()["sources_failed"] == 1
    assert db.latest_fetch_run()["status"] == "ok"


def test_run_fetch_combined_isolates_whatsapp_failure_from_wuzzuf(
    app_paths, config, db
):
    config.wuzzuf.enabled = True
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.set_channel_enabled("a@newsletter", True)

    class BrokenSession(FakeSession):
        def start(self):
            raise WhatsAppError("WhatsApp disconnected")

    def fake_wuzzuf(database, wuzzuf_cfg):
        return WuzzufFetchSummary(new_posts=3, skipped_seen=1, fetched=4, completed=True)

    result = run_fetch(
        app_paths,
        config,
        db,
        session_factory=lambda *args, **kwargs: BrokenSession({}),
        wuzzuf_runner=fake_wuzzuf,
    )

    assert result.new_posts == 3
    assert result.sources_total == 2
    assert result.sources_ok == 1
    assert result.sources_failed == 1
    assert any("WhatsApp disconnected" in err for err in result.errors)
    assert db.latest_fetch_run()["sources_ok"] == 1
    assert db.latest_fetch_run()["sources_failed"] == 1


def test_run_fetch_rejects_unknown_source(app_paths, config, db):
    with pytest.raises(ValueError, match="Unknown source"):
        run_fetch(app_paths, config, db, source="linkedin")


def _probe_lock_held(path) -> bool:
    lock = FileLock(str(path))
    try:
        lock.acquire(timeout=0)
    except Exception:
        return True
    lock.release()
    return False


def test_run_fetch_combined_runs_sequentially_and_releases_locks(
    app_paths, config, db
):
    config.wuzzuf.enabled = True
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.set_channel_enabled("a@newsletter", True)
    events: list[str] = []
    wa_lock_during_wuzzuf: list[bool] = []
    fetch_lock_during_wuzzuf: list[bool] = []

    class TracingSession(FakeSession):
        def start(self):
            events.append("wa_start")
            assert _probe_lock_held(app_paths.lock("fetch.lock")) is True
            assert _probe_lock_held(app_paths.lock("whatsapp.lock")) is True
            return super().start()

        def stop(self):
            events.append("wa_stop")
            super().stop()

    def tracing_wuzzuf(database, wuzzuf_cfg):
        events.append("wuzzuf")
        wa_lock_during_wuzzuf.append(
            _probe_lock_held(app_paths.lock("whatsapp.lock"))
        )
        fetch_lock_during_wuzzuf.append(
            _probe_lock_held(app_paths.lock("fetch.lock"))
        )
        return WuzzufFetchSummary(
            new_posts=3, skipped_seen=2, fetched=5, completed=True
        )

    result = run_fetch(
        app_paths,
        config,
        db,
        session_factory=lambda *args, **kwargs: TracingSession({0: _items(1, 2)}),
        wuzzuf_runner=tracing_wuzzuf,
    )

    assert events == ["wa_start", "wa_stop", "wuzzuf"]
    assert wa_lock_during_wuzzuf == [False]
    assert fetch_lock_during_wuzzuf == [True]
    assert _probe_lock_held(app_paths.lock("whatsapp.lock")) is False
    assert _probe_lock_held(app_paths.lock("fetch.lock")) is False

    assert result.new_posts == 5
    assert result.sources_total == 2
    assert result.sources_ok == 2
    assert result.sources_failed == 0
    assert result.sources["whatsapp"]["new"] == 2
    assert result.sources["wuzzuf"]["new"] == 3

    wuzzuf_row = db.get_source("wuzzuf")
    assert wuzzuf_row is not None
    assert wuzzuf_row["last_fetched_at"] is not None
    assert wuzzuf_row["last_error"] is None

    run = db.latest_fetch_run()
    assert run["status"] == "ok"
    assert run["sources_total"] == 2
    assert run["sources_ok"] == 2
    assert run["sources_failed"] == 0
    parsed = json.loads(run["sources_json"])
    assert parsed["whatsapp"]["ok"] is True
    assert parsed["whatsapp"]["new"] == 2
    assert parsed["wuzzuf"]["ok"] is True
    assert parsed["wuzzuf"]["new"] == 3


def test_run_fetch_combined_persists_state_on_wuzzuf_failure(
    app_paths, config, db
):
    config.wuzzuf.enabled = True
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.set_channel_enabled("a@newsletter", True)
    fake = FakeSession({0: _items(1, 2)})

    def failing_wuzzuf(database, wuzzuf_cfg):
        raise SourceError("Wuzzuf blocked (HTTP 403)")

    result = run_fetch(
        app_paths,
        config,
        db,
        session_factory=lambda *args, **kwargs: fake,
        wuzzuf_runner=failing_wuzzuf,
    )

    assert result.channels_ok == 1
    assert result.new_posts == 2
    channel = db.list_channels()[0]
    assert channel["last_fetched_at"] is not None
    assert channel["last_error"] is None
    wuzzuf_row = db.get_source("wuzzuf")
    assert wuzzuf_row is not None
    assert "403" in (wuzzuf_row["last_error"] or "")

    run = db.latest_fetch_run()
    assert run["status"] == "ok"
    assert run["sources_total"] == 2
    assert run["sources_ok"] == 1
    assert run["sources_failed"] == 1
    assert "403" in (run["error"] or "")
    parsed = json.loads(run["sources_json"])
    assert parsed["whatsapp"]["ok"] is True
    assert parsed["wuzzuf"]["ok"] is False
    assert "403" in parsed["wuzzuf"]["error"]


def test_run_fetch_combined_persists_state_on_whatsapp_failure(
    app_paths, config, db
):
    config.wuzzuf.enabled = True
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.set_channel_enabled("a@newsletter", True)

    class BrokenSession(FakeSession):
        def start(self):
            raise WhatsAppError("WhatsApp disconnected")

    def fake_wuzzuf(database, wuzzuf_cfg):
        return WuzzufFetchSummary(new_posts=3, skipped_seen=1, fetched=4, completed=True)

    result = run_fetch(
        app_paths,
        config,
        db,
        session_factory=lambda *args, **kwargs: BrokenSession({}),
        wuzzuf_runner=fake_wuzzuf,
    )

    assert result.new_posts == 3
    channel = db.list_channels()[0]
    assert "WhatsApp disconnected" in (channel["last_error"] or "")
    wuzzuf_row = db.get_source("wuzzuf")
    assert wuzzuf_row is not None
    assert wuzzuf_row["last_fetched_at"] is not None
    assert wuzzuf_row["last_error"] is None

    run = db.latest_fetch_run()
    assert run["status"] == "ok"
    assert run["sources_total"] == 2
    assert run["sources_ok"] == 1
    assert run["sources_failed"] == 1
    assert "WhatsApp disconnected" in (run["error"] or "")
    parsed = json.loads(run["sources_json"])
    assert parsed["whatsapp"]["ok"] is False
    assert parsed["wuzzuf"]["ok"] is True


def test_run_fetch_combined_all_sources_fail_sets_error_status(
    app_paths, config, db
):
    config.wuzzuf.enabled = True
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.set_channel_enabled("a@newsletter", True)

    class BrokenSession(FakeSession):
        def start(self):
            raise WhatsAppError("WhatsApp offline")

    def failing_wuzzuf(database, wuzzuf_cfg):
        raise SourceError("Wuzzuf timeout")

    result = run_fetch(
        app_paths,
        config,
        db,
        session_factory=lambda *args, **kwargs: BrokenSession({}),
        wuzzuf_runner=failing_wuzzuf,
    )

    assert result.sources_total == 2
    assert result.sources_ok == 0
    assert result.sources_failed == 2
    assert "WhatsApp offline" in (db.list_channels()[0]["last_error"] or "")
    assert "Wuzzuf timeout" in (db.get_source("wuzzuf")["last_error"] or "")
    run = db.latest_fetch_run()
    assert run["status"] == "error"
    assert run["sources_failed"] == 2


def test_run_fetch_lock_overlap_skips_whatsapp_and_wuzzuf(
    app_paths, config, db
):
    config.wuzzuf.enabled = True
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.set_channel_enabled("a@newsletter", True)
    fake = FakeSession({})
    wuzzuf_called = False

    def fake_wuzzuf(database, wuzzuf_cfg):
        nonlocal wuzzuf_called
        wuzzuf_called = True
        return WuzzufFetchSummary()

    with FileLock(str(app_paths.lock("fetch.lock"))):
        result = run_fetch(
            app_paths,
            config,
            db,
            session_factory=lambda *args, **kwargs: fake,
            wuzzuf_runner=fake_wuzzuf,
        )

    assert result.skipped is True
    assert "already running" in result.message
    assert fake.started is False
    assert wuzzuf_called is False


def test_run_fetch_forwards_filtered_out_count_from_summary(
    app_paths, config, db
):
    summary = WuzzufFetchSummary(
        new_posts=2, skipped_seen=3, filtered_out=5, fetched=10, completed=True
    )

    result = run_fetch(
        app_paths,
        config,
        db,
        source="wuzzuf",
        wuzzuf_runner=lambda _db, _cfg: summary,
    )

    assert result.sources["wuzzuf"]["filtered_out"] == 5
    assert "filtered" not in result.sources["wuzzuf"]
    parsed = json.loads(db.latest_fetch_run()["sources_json"])
    assert parsed["wuzzuf"]["filtered_out"] == 5
    assert "filtered" not in parsed["wuzzuf"]


def test_run_fetch_emits_structured_events_for_whatsapp_and_wuzzuf(
    app_paths, config, db
):
    config.wuzzuf.enabled = True
    db.sync_channels([ChannelInfo("a@newsletter", "Channel A")])
    db.set_channel_enabled("a@newsletter", True)
    fake = FakeSession({0: _items(1, 2)})
    events: list[dict] = []

    def fake_wuzzuf(database, wuzzuf_cfg):
        return WuzzufFetchSummary(
            new_posts=3, skipped_seen=4, filtered_out=5, fetched=12, completed=True
        )

    result = run_fetch(
        app_paths,
        config,
        db,
        session_factory=lambda *args, **kwargs: fake,
        wuzzuf_runner=fake_wuzzuf,
        on_event=events.append,
    )

    assert result.new_posts == 5
    for event in events:
        assert set(event.keys()) == {"kind", "phase", "message", "data"}
        assert event["kind"] == "fetch"
        assert event["phase"] in {"start", "source", "channel", "error", "cancelled", "done"}
        assert isinstance(event["message"], str)
        assert isinstance(event["data"], dict)

    assert events[0]["phase"] == "start"
    assert events[-1]["phase"] == "done"

    channel_done = [
        e for e in events if e["phase"] == "channel" and e["data"].get("status") == "done"
    ]
    assert len(channel_done) == 1
    assert channel_done[0]["data"]["jid"] == "a@newsletter"
    assert channel_done[0]["data"]["name"] == "Channel A"
    assert channel_done[0]["data"]["new"] == 2
    assert channel_done[0]["data"]["fetched"] == 2

    wuzzuf_done = [
        e
        for e in events
        if e["phase"] == "source"
        and e["data"].get("source") == "wuzzuf"
        and e["data"].get("status") == "done"
    ]
    assert len(wuzzuf_done) == 1
    assert wuzzuf_done[0]["data"]["new"] == 3
    assert wuzzuf_done[0]["data"]["skipped_seen"] == 4
    assert wuzzuf_done[0]["data"]["filtered_out"] == 5


def test_run_fetch_emits_error_events_on_source_failure(app_paths, config, db):
    config.wuzzuf.enabled = True
    db.sync_channels([ChannelInfo("a@newsletter", "Channel A")])
    db.set_channel_enabled("a@newsletter", True)
    fake = FakeSession({0: _items(1, 1)})
    events: list[dict] = []

    def failing_wuzzuf(database, wuzzuf_cfg):
        raise SourceError("HTTP 429 rate limited")

    run_fetch(
        app_paths,
        config,
        db,
        session_factory=lambda *args, **kwargs: fake,
        wuzzuf_runner=failing_wuzzuf,
        on_event=events.append,
    )

    errors = [e for e in events if e["phase"] == "error"]
    assert len(errors) == 1
    assert errors[0]["data"]["source"] == "wuzzuf"
    assert "429" in errors[0]["message"]


def test_run_fetch_cancel_between_pages_preserves_saved_posts_and_cursor(
    app_paths, config, db
):
    config.wuzzuf.enabled = False
    db.sync_channels([ChannelInfo("a@newsletter", "Channel A")])
    db.set_channel_enabled("a@newsletter", True)
    db.save_page(
        "a@newsletter",
        [FetchedItem("a@newsletter", number, "", False) for number in range(1, 6)],
        fetched_at=123,
    )
    cancel = threading.Event()
    events: list[dict] = []

    class CancellingSession(FakeSession):
        def fetch_page(self, channel_jid: str, count: int, before: int):
            page = super().fetch_page(channel_jid, count, before)
            if before == 0:
                cancel.set()
            return page

    fake = CancellingSession({0: _items(6, 55), 6: _items(1, 50)})
    result = run_fetch(
        app_paths,
        config,
        db,
        session_factory=lambda *args, **kwargs: fake,
        on_event=events.append,
        cancel_event=cancel,
    )

    assert fake.calls == [0]
    assert result.new_posts == 50
    assert result.message == "Cancelled by user"
    assert db.counts().pending == 50
    # Cursor must NOT advance ahead of unfetched older page!
    channel = db.list_channels()[0]
    assert channel["last_server_id"] == 5
    run = db.latest_fetch_run()
    assert run["status"] == "error"
    assert run["error"] == "Cancelled by user"
    assert events[-1]["phase"] == "cancelled"
    assert events[-1]["message"] == "Cancelled by user"


def test_run_fetch_cancel_between_channels_skips_remaining_and_wuzzuf(
    app_paths, config, db
):
    config.wuzzuf.enabled = True
    db.sync_channels(
        [
            ChannelInfo("a@newsletter", "Channel A"),
            ChannelInfo("b@newsletter", "Channel B"),
        ]
    )
    db.set_channel_enabled("a@newsletter", True)
    db.set_channel_enabled("b@newsletter", True)
    cancel = threading.Event()
    wuzzuf_called = False
    channels_fetched: list[str] = []
    events: list[dict] = []

    class ChannelCancelSession(FakeSession):
        def fetch_page(self, channel_jid: str, count: int, before: int):
            channels_fetched.append(channel_jid)
            return super().fetch_page(channel_jid, count, before)

    def on_event(event: dict):
        events.append(event)
        if (
            event["phase"] == "channel"
            and event["data"].get("status") == "done"
            and event["data"].get("jid") == "a@newsletter"
        ):
            cancel.set()

    def fake_wuzzuf(database, wuzzuf_cfg):
        nonlocal wuzzuf_called
        wuzzuf_called = True
        return WuzzufFetchSummary()

    fake = ChannelCancelSession({0: _items(1, 2)})
    result = run_fetch(
        app_paths,
        config,
        db,
        session_factory=lambda *args, **kwargs: fake,
        wuzzuf_runner=fake_wuzzuf,
        on_event=on_event,
        cancel_event=cancel,
    )

    assert channels_fetched == ["a@newsletter"]
    assert wuzzuf_called is False
    assert result.channels_ok == 1
    assert result.message == "Cancelled by user"
    assert db.latest_fetch_run()["status"] == "error"
    assert db.latest_fetch_run()["error"] == "Cancelled by user"
    assert events[-1]["phase"] == "cancelled"


def test_run_fetch_omitting_on_event_keeps_stdout_unchanged(
    app_paths, config, db, capsys
):
    db.sync_channels([ChannelInfo("a@newsletter", "Channel A")])
    db.set_channel_enabled("a@newsletter", True)
    fake = FakeSession({0: _items(1, 2)})

    run_fetch(
        app_paths,
        config,
        db,
        session_factory=lambda *args, **kwargs: fake,
    )

    captured = capsys.readouterr()
    assert captured.out == "[1/1] Channel A: 2 new, 2 fetched\n"
