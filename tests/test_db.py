from __future__ import annotations

import sqlite3
from pathlib import Path

from jobscraper.db import SCHEMA_VERSION, Database
from jobscraper.hashing import post_hash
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


def _create_v1_database(path: Path) -> None:
    sql_path = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "jobscraper"
        / "migrations"
        / "001_initial.sql"
    )
    schema = sql_path.read_text(encoding="utf-8")
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(schema)
        conn.execute(
            "INSERT INTO channels(jid, name, enabled, last_server_id, last_fetched_at, last_error, created_at) "
            "VALUES ('a@newsletter', 'Tech Jobs', 1, 42, 1700000010, NULL, 1700000000)"
        )
        digest = post_hash("Senior Python Engineer")
        conn.execute(
            "INSERT INTO posts(hash, content, first_seen_at, reviewed_at) "
            "VALUES (?, 'Senior Python Engineer', 1700000005, 1700000020)",
            (digest,),
        )
        conn.execute(
            "INSERT INTO post_channels(post_hash, channel_jid, server_id, first_seen_at) "
            "VALUES (?, 'a@newsletter', 42, 1700000005)",
            (digest,),
        )
        conn.execute(
            "INSERT INTO classifications(post_hash, status, reason, mode, model, filter_version, error, attempts, classified_at) "
            "VALUES (?, 'matched', 'matched: python', 'keywords', NULL, 1, NULL, 1, 1700000015)",
            (digest,),
        )
        conn.execute(
            "INSERT INTO fetch_runs(started_at, finished_at, status, channels_total, channels_ok, channels_failed, new_posts, error) "
            "VALUES (1700000000, 1700000010, 'ok', 1, 1, 0, 1, NULL)"
        )
        conn.execute(
            "INSERT INTO classify_runs(started_at, finished_at, status, total, matched, rejected, failed, error) "
            "VALUES (1700000011, 1700000015, 'ok', 1, 1, 0, 0, NULL)"
        )
        conn.execute("PRAGMA user_version=1")
        conn.commit()
    finally:
        conn.close()


def test_upgrade_v1_to_v2_preserves_whatsapp_data_and_is_idempotent(tmp_path):
    db_path = tmp_path / "data.db"
    _create_v1_database(db_path)

    database = Database(db_path)
    database.initialize()
    database.initialize()  # idempotent repeat startup

    assert SCHEMA_VERSION == 3
    with database.connection() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 3
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        channel = dict(conn.execute("SELECT * FROM channels").fetchone())
        assert channel["jid"] == "a@newsletter"
        assert channel["last_server_id"] == 42

        post = dict(conn.execute("SELECT * FROM posts").fetchone())
        assert post["content"] == "Senior Python Engineer"
        assert post["reviewed_at"] == 1700000020
        assert post["review_outcome"] == "applied"
        for col in (
            "title",
            "company",
            "url",
            "location",
            "work_mode",
            "career_level",
            "work_type",
            "categories",
            "published_at",
            "expires_at",
            "salary",
        ):
            assert col in post
            assert post[col] is None

        assert conn.execute("SELECT COUNT(*) FROM post_channels").fetchone()[0] == 1
        cls_row = dict(conn.execute("SELECT * FROM classifications").fetchone())
        assert cls_row["status"] == "matched"
        assert cls_row["reason"] == "matched: python"

        fetch_run = dict(conn.execute("SELECT * FROM fetch_runs").fetchone())
        assert fetch_run["channels_ok"] == 1
        assert fetch_run["sources_total"] == 0
        assert fetch_run["sources_ok"] == 0
        assert fetch_run["sources_failed"] == 0
        assert fetch_run["sources_json"] is None

        assert conn.execute("SELECT COUNT(*) FROM classify_runs").fetchone()[0] == 1

        indexes = {
            row["name"]
            for row in conn.execute("PRAGMA index_list(post_sources)").fetchall()
        }
        assert "idx_post_sources_post_hash" in indexes
        pk_cols = [
            row["name"]
            for row in sorted(
                conn.execute("PRAGMA table_info(post_sources)").fetchall(),
                key=lambda r: r["pk"],
            )
            if row["pk"] > 0
        ]
        assert pk_cols == ["source_key", "external_id"]


def test_source_state_and_external_id_helpers(db):
    db.upsert_source("wuzzuf", name="Wuzzuf", kind="wuzzuf", enabled=True)
    source = db.get_source("wuzzuf")
    assert source is not None
    assert source["name"] == "Wuzzuf"
    assert source["enabled"] == 1
    assert source["cursor"] is None

    db.update_source_state(
        "wuzzuf",
        cursor="1766346935",
        last_fetched_at=1766347000,
        last_error="HTTP 429",
    )
    # Re-upserting metadata must not clobber cursor/error/last_fetched_at
    db.upsert_source("wuzzuf", name="Wuzzuf Egypt", kind="wuzzuf")
    updated = db.get_source("wuzzuf")
    assert updated["name"] == "Wuzzuf Egypt"
    assert updated["enabled"] == 1
    assert updated["cursor"] == "1766346935"
    assert updated["last_fetched_at"] == 1766347000
    assert updated["last_error"] == "HTTP 429"

    db.update_source_state("wuzzuf", last_error=None)
    assert db.get_source("wuzzuf")["last_error"] is None
    assert db.get_source("wuzzuf")["cursor"] == "1766346935"
    assert len(db.list_sources()) == 1


def test_save_external_post_dedup_and_hash_collision_safety(db):
    db.upsert_source("wuzzuf", name="Wuzzuf", kind="wuzzuf", enabled=True)

    created = db.save_external_post(
        "wuzzuf",
        "uuid-1",
        "Title: Backend Engineer\n\nBuild APIs.",
        title="Backend Engineer",
        company="Acme Corp",
        url="https://wuzzuf.net/jobs/p/abc-backend-engineer",
        location="Cairo, Egypt",
        work_mode="hybrid",
        career_level="Experienced",
        work_type="Full Time",
        categories="IT/Software Development",
        published_at=1766346935,
        expires_at=1768938935,
        salary="30000-50000 EGP/month",
        fetched_at=1766347000,
    )
    assert created is True
    assert db.existing_external_ids("wuzzuf", ["uuid-1", "uuid-2"]) == {"uuid-1"}

    digest = db.pending_posts()[0]["hash"]
    db.update_classification(
        digest,
        status="matched",
        reason="matched: backend",
        mode="keywords",
        model=None,
        filter_version=1,
        attempts=1,
    )

    # Re-inserting same (source_key, external_id) with modified text must not duplicate or reset
    created_again = db.save_external_post(
        "wuzzuf",
        "uuid-1",
        "Title: Backend Engineer (Edited)\n\nDifferent description.",
        title="Backend Engineer (Edited)",
        company="Acme Corp",
        url="https://wuzzuf.net/jobs/p/abc-backend-engineer",
    )
    assert created_again is False
    assert db.counts().pending == 0
    assert db.counts().unreviewed == 1

    # Different external_id with same URL is NOT deduplicated (no URL/fuzzy matching)
    created_same_url = db.save_external_post(
        "wuzzuf",
        "uuid-2",
        "Title: Another Role\n\nDifferent text same URL.",
        title="Another Role",
        url="https://wuzzuf.net/jobs/p/abc-backend-engineer",
    )
    assert created_same_url is True
    assert db.counts().pending == 1

    # Exact post_hash collision with WhatsApp post attaches post_sources without error or reset
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.save_page(
        "a@newsletter",
        [FetchedItem("a@newsletter", 1, "Shared Job Post Text", True)],
    )
    wa_hash = post_hash("Shared Job Post Text")
    db.update_classification(
        wa_hash,
        status="rejected",
        reason="nope",
        mode="keywords",
        model=None,
        filter_version=1,
        attempts=1,
    )
    collided = db.save_external_post(
        "wuzzuf",
        "uuid-3",
        "shared job post text",
        title="Shared",
        url="https://wuzzuf.net/jobs/p/shared",
    )
    assert collided is False
    assert db.existing_external_ids("wuzzuf", ["uuid-3"]) == {"uuid-3"}
    with db.connection() as conn:
        link = conn.execute(
            "SELECT post_hash FROM post_sources WHERE source_key='wuzzuf' AND external_id='uuid-3'"
        ).fetchone()
        assert link["post_hash"] == wa_hash
        cls_status = conn.execute(
            "SELECT status FROM classifications WHERE post_hash=?", (wa_hash,)
        ).fetchone()["status"]
        assert cls_status == "rejected"
        post_row = dict(
            conn.execute("SELECT * FROM posts WHERE hash=?", (wa_hash,)).fetchone()
        )
        assert post_row["content"] == "Shared Job Post Text"


def test_finish_fetch_run_supports_optional_per_source_fields(db):
    run_id = db.start_fetch_run()
    db.finish_fetch_run(
        run_id,
        status="ok",
        channels_total=1,
        channels_ok=1,
        channels_failed=0,
        new_posts=3,
        error=None,
        sources_total=1,
        sources_ok=1,
        sources_failed=0,
        sources_json='{"wuzzuf":{"new":2,"skipped_seen":5,"fetched":7}}',
    )
    latest = db.latest_fetch_run()
    assert latest["sources_total"] == 1
    assert latest["sources_ok"] == 1
    assert latest["sources_failed"] == 0
    assert "wuzzuf" in latest["sources_json"]

    # Backwards-compatible call without per-source kwargs
    run_id_2 = db.start_fetch_run()
    db.finish_fetch_run(
        run_id_2,
        status="ok",
        channels_total=0,
        channels_ok=0,
        channels_failed=0,
        new_posts=0,
    )
    latest_2 = db.latest_fetch_run()
    assert latest_2["sources_total"] == 0
    assert latest_2["sources_json"] is None


def test_observed_source_values_returns_distinct_values_scoped_to_source(db):
    db.upsert_source("wuzzuf", name="Wuzzuf", kind="wuzzuf", enabled=True)
    db.upsert_source("other", name="Other", kind="other", enabled=True)
    db.save_external_post(
        "wuzzuf",
        "w1",
        "Job 1",
        location="Maadi, Cairo, Egypt",
        work_mode="hybrid",
        career_level="Experienced",
        work_type="Full Time, Part Time",
        categories="IT/Software Development, Engineering - Telecom/Technology",
    )
    db.save_external_post(
        "wuzzuf",
        "w2",
        "Job 2",
        location="Alexandria, Egypt",
        work_mode="remote",
        career_level="Entry Level",
        work_type="Full Time",
        categories="Accounting/Finance, IT/Software Development",
    )
    db.save_external_post(
        "other",
        "o1",
        "Other source job",
        location="Riyadh, Saudi Arabia",
        work_mode="on_site",
        career_level="Manager",
        work_type="Freelance",
        categories="Sales/Retail",
    )

    observed = db.observed_source_values("wuzzuf")
    assert observed == {
        "cities": ["Alexandria", "Cairo"],
        "work_modes": ["hybrid", "remote"],
        "career_levels": ["Entry Level", "Experienced"],
        "work_types": ["full_time", "part_time"],
        "work_roles": [
            "Accounting/Finance",
            "Engineering - Telecom/Technology",
            "IT/Software Development",
        ],
    }


_METADATA_COLUMNS = (
    "title",
    "company",
    "url",
    "location",
    "work_mode",
    "career_level",
    "work_type",
    "categories",
    "published_at",
    "expires_at",
    "salary",
)


def test_list_posts_whatsapp_only_includes_null_metadata_and_unified_sources(db):
    db.sync_channels([ChannelInfo("a@newsletter", "Tech Channel")])
    db.save_page(
        "a@newsletter",
        [FetchedItem("a@newsletter", 1, "Python role in Cairo", True)],
    )
    digest = db.pending_posts()[0]["hash"]
    db.update_classification(
        digest,
        status="matched",
        reason="matched: python",
        mode="keywords",
        model=None,
        filter_version=1,
        attempts=1,
    )

    result = db.list_posts("unreviewed")
    assert result["total"] == 1
    post = result["posts"][0]
    assert post["channels"] == [{"jid": "a@newsletter", "name": "Tech Channel"}]
    assert post["sources"] == [
        {"kind": "whatsapp", "key": "a@newsletter", "name": "Tech Channel"}
    ]
    for col in _METADATA_COLUMNS:
        assert col in post
        assert post[col] is None


def test_list_posts_wuzzuf_and_shared_post_sources(db):
    db.upsert_source("wuzzuf", name="Wuzzuf", kind="wuzzuf", enabled=True)
    db.sync_channels([ChannelInfo("a@newsletter", "Alpha Jobs")])

    db.save_external_post(
        "wuzzuf",
        "wz-1",
        "Title: Senior Python Engineer\n\nBuild backend APIs.",
        title="Senior Python Engineer",
        company="Acme Egypt",
        url="https://wuzzuf.net/jobs/p/123-senior-python-engineer",
        location="Cairo, Egypt",
        work_mode="hybrid",
        career_level="Experienced",
        work_type="Full Time",
        categories="IT/Software Development",
        published_at=1766346935,
        expires_at=1768938935,
        salary="30000-50000 EGP/month",
        fetched_at=1766347000,
    )
    wz_hash = post_hash("Title: Senior Python Engineer\n\nBuild backend APIs.")
    db.update_classification(
        wz_hash,
        status="matched",
        reason="matched: python",
        mode="keywords",
        model=None,
        filter_version=1,
        attempts=1,
    )

    # Exact-hash shared post (WhatsApp + Wuzzuf) plus a second Wuzzuf external_id with same hash
    db.save_page(
        "a@newsletter",
        [FetchedItem("a@newsletter", 1, "Shared Python Listing", True)],
        fetched_at=1766346900,
    )
    shared_hash = post_hash("Shared Python Listing")
    db.save_external_post(
        "wuzzuf",
        "wz-shared-1",
        "shared python listing",
        title="Shared Title",
        fetched_at=1766346950,
    )
    db.save_external_post(
        "wuzzuf",
        "wz-shared-2",
        "Shared Python Listing",
        fetched_at=1766346960,
    )
    db.update_classification(
        shared_hash,
        status="matched",
        reason="matched: python",
        mode="keywords",
        model=None,
        filter_version=1,
        attempts=1,
    )

    result = db.list_posts("unreviewed")
    assert result["total"] == 2
    by_hash = {post["hash"]: post for post in result["posts"]}

    wuzzuf_post = by_hash[wz_hash]
    assert wuzzuf_post["channels"] == []
    assert wuzzuf_post["sources"] == [
        {"kind": "wuzzuf", "key": "wuzzuf", "name": "Wuzzuf"}
    ]
    assert wuzzuf_post["title"] == "Senior Python Engineer"
    assert wuzzuf_post["company"] == "Acme Egypt"
    assert wuzzuf_post["url"] == "https://wuzzuf.net/jobs/p/123-senior-python-engineer"
    assert wuzzuf_post["location"] == "Cairo, Egypt"
    assert wuzzuf_post["work_mode"] == "hybrid"
    assert wuzzuf_post["career_level"] == "Experienced"
    assert wuzzuf_post["work_type"] == "Full Time"
    assert wuzzuf_post["categories"] == "IT/Software Development"
    assert wuzzuf_post["published_at"] == 1766346935
    assert wuzzuf_post["expires_at"] == 1768938935
    assert wuzzuf_post["salary"] == "30000-50000 EGP/month"

    shared_post = by_hash[shared_hash]
    assert shared_post["channels"] == [{"jid": "a@newsletter", "name": "Alpha Jobs"}]
    assert shared_post["sources"] == [
        {"kind": "whatsapp", "key": "a@newsletter", "name": "Alpha Jobs"},
        {"kind": "wuzzuf", "key": "wuzzuf", "name": "Wuzzuf"},
    ]
    for col in _METADATA_COLUMNS:
        assert shared_post[col] is None


def test_channel_and_source_post_counts(db):
    db.sync_channels(
        [
            ChannelInfo("a@newsletter", "Alpha"),
            ChannelInfo("b@newsletter", "Beta"),
        ]
    )
    db.save_page(
        "a@newsletter",
        [
            FetchedItem("a@newsletter", 1, "Post 1", True),
            FetchedItem("a@newsletter", 2, "Post 2", True),
        ],
    )
    db.upsert_source("wuzzuf", name="Wuzzuf", kind="wuzzuf", enabled=True)
    db.save_external_post("wuzzuf", "wz-1", "Wuzzuf post 1")
    db.save_external_post("wuzzuf", "wz-2", "Wuzzuf post 2")
    db.save_external_post("wuzzuf", "wz-3", "Wuzzuf post 3")

    assert db.channel_post_counts() == {"a@newsletter": 2}
    assert db.source_post_counts() == {"wuzzuf": 3}
