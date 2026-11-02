from __future__ import annotations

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
