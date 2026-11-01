from __future__ import annotations

from jobscraper.models import ChannelInfo, FetchedItem


def test_dedup_cursor_and_counts(db):
    db.sync_channels(
        [ChannelInfo("a@newsletter", "A"), ChannelInfo("b@newsletter", "B")]
    )
    db.save_page(
        "a@newsletter",
        [
            FetchedItem("a@newsletter", 10, "Backend Developer", True),
            FetchedItem("a@newsletter", 11, "Other", True),
        ],
    )
    db.save_page(
        "b@newsletter",
        [FetchedItem("b@newsletter", 20, "backend developer", True)],
    )
    channel = [item for item in db.list_channels() if item["jid"] == "a@newsletter"][0]
    assert channel["last_server_id"] == 11
    counts = db.counts()
    assert counts.pending == 2
    assert counts.unreviewed == 0


def test_contentless_advances_cursor_and_review(db):
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.save_page(
        "a@newsletter",
        [
            FetchedItem("a@newsletter", 5, "", False),
            FetchedItem("a@newsletter", 6, "Java role", True),
        ],
    )
    channel = db.list_channels()[0]
    assert channel["last_server_id"] == 6
    digest = db.pending_posts()[0]["hash"]
    db.update_classification(
        digest,
        status="matched",
        reason="matched: java",
        mode="keywords",
        model=None,
        filter_version=1,
        attempts=1,
    )
    assert db.counts().unreviewed == 1
    ok, _ = db.review_post(digest, True)
    assert ok
    assert db.counts().reviewed == 1
    ok, _ = db.review_post(digest, False)
    assert ok
    assert db.counts().unreviewed == 1


def test_rejected_cannot_be_reviewed(db):
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.save_page("a@newsletter", [FetchedItem("a@newsletter", 1, "Other", True)])
    digest = db.pending_posts()[0]["hash"]
    db.update_classification(
        digest,
        status="rejected",
        reason="no include keyword matched",
        mode="keywords",
        model=None,
        filter_version=1,
        attempts=1,
    )
    ok, message = db.review_post(digest, True)
    assert not ok
    assert "Matched" in message


def test_list_posts_tabs(db):
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.save_page("a@newsletter", [FetchedItem("a@newsletter", 1, "Java role", True)])
    digest = db.pending_posts()[0]["hash"]
    db.update_classification(
        digest,
        status="matched",
        reason="matched: java",
        mode="keywords",
        model=None,
        filter_version=1,
        attempts=1,
    )
    assert db.list_posts("unreviewed")["total"] == 1
    assert db.list_posts("reviewed")["total"] == 0
    assert db.list_posts("rejected")["total"] == 0
