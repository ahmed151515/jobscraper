from __future__ import annotations

import threading

import pytest
from filelock import FileLock

from jobscraper.errors import FetchLocked, WhatsAppError
from jobscraper.fetch import _collect_pages, run_fetch
from jobscraper.models import ChannelInfo, FetchedItem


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
