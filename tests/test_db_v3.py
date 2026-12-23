from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from jobscraper.db import SCHEMA_VERSION, Database, DatabaseError
from jobscraper.hashing import post_hash
from jobscraper.models import ChannelInfo, FetchedItem


def _create_v2_database(path: Path) -> dict[str, str]:
    migrations_dir = (
        Path(__file__).resolve().parents[1] / "src" / "jobscraper" / "migrations"
    )
    sql_001 = (migrations_dir / "001_initial.sql").read_text(encoding="utf-8")
    sql_002 = (migrations_dir / "002_multi_source.sql").read_text(encoding="utf-8")

    reviewed_hash = post_hash("Senior Backend Engineer")
    unreviewed_hash = post_hash("Python Automation Engineer")
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(sql_001)
        conn.executescript(sql_002)
        conn.execute(
            "INSERT INTO channels(jid, name, enabled, last_server_id, last_fetched_at, last_error, created_at) "
            "VALUES ('a@newsletter', 'Tech Jobs', 1, 10, 1700000010, NULL, 1700000000)"
        )
        conn.execute(
            "INSERT INTO posts(hash, content, first_seen_at, reviewed_at) "
            "VALUES (?, 'Senior Backend Engineer', 1700000001, 1700000050)",
            (reviewed_hash,),
        )
        conn.execute(
            "INSERT INTO posts(hash, content, first_seen_at, reviewed_at) "
            "VALUES (?, 'Python Automation Engineer', 1700000002, NULL)",
            (unreviewed_hash,),
        )
        conn.execute(
            "INSERT INTO classifications(post_hash, status, reason, mode, model, filter_version, error, attempts, classified_at) "
            "VALUES (?, 'matched', 'matched: backend', 'ai', 'gpt-4o-mini', 1, NULL, 1, 1700000015)",
            (reviewed_hash,),
        )
        conn.execute(
            "INSERT INTO classifications(post_hash, status, reason, mode, model, filter_version, error, attempts, classified_at) "
            "VALUES (?, 'matched', 'matched: python', 'keywords', NULL, 1, NULL, 1, 1700000016)",
            (unreviewed_hash,),
        )
        conn.execute(
            "INSERT INTO classify_runs(started_at, finished_at, status, total, matched, rejected, failed, error) "
            "VALUES (1700000011, 1700000016, 'ok', 2, 2, 0, 0, NULL)"
        )
        conn.execute("PRAGMA user_version=2")
        conn.commit()
    finally:
        conn.close()
    return {"reviewed": reviewed_hash, "unreviewed": unreviewed_hash}


def test_upgrade_v2_to_v3_backfills_applied_creates_backup_and_is_idempotent(tmp_path):
    db_path = tmp_path / "data.db"
    hashes = _create_v2_database(db_path)

    database = Database(db_path)
    database.initialize()

    backup_path = tmp_path / "backups" / "data.pre-classify.db"
    assert backup_path.exists()
    with sqlite3.connect(str(backup_path)) as backup_conn:
        assert backup_conn.execute("PRAGMA user_version").fetchone()[0] == 2

    # Idempotent repeat initialize
    database.initialize()

    assert SCHEMA_VERSION == 3
    with database.connection() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 3
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        reviewed_row = dict(
            conn.execute(
                "SELECT reviewed_at, review_outcome FROM posts WHERE hash=?",
                (hashes["reviewed"],),
            ).fetchone()
        )
        assert reviewed_row["reviewed_at"] == 1700000050
        assert reviewed_row["review_outcome"] == "applied"

        unreviewed_row = dict(
            conn.execute(
                "SELECT reviewed_at, review_outcome FROM posts WHERE hash=?",
                (hashes["unreviewed"],),
            ).fetchone()
        )
        assert unreviewed_row["reviewed_at"] is None
        assert unreviewed_row["review_outcome"] is None

        cls_row = dict(
            conn.execute(
                "SELECT ai_backend, model FROM classifications WHERE post_hash=?",
                (hashes["reviewed"],),
            ).fetchone()
        )
        assert cls_row["ai_backend"] is None
        assert cls_row["model"] == "gpt-4o-mini"

        run_row = dict(conn.execute("SELECT backend, model FROM classify_runs").fetchone())
        assert run_row["backend"] is None
        assert run_row["model"] is None

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE posts SET review_outcome='invalid' WHERE hash=?",
                (hashes["unreviewed"],),
            )


def _seed_post(
    db: Database,
    text: str,
    *,
    status: str = "matched",
    channel_jid: str = "a@newsletter",
    channel_name: str = "Tech Channel",
    server_id: int = 1,
    fetched_at: int = 1700000000,
    model: str | None = None,
    ai_backend: str | None = None,
    mode: str = "keywords",
) -> str:
    db.sync_channels([ChannelInfo(channel_jid, channel_name)])
    db.save_page(
        channel_jid,
        [FetchedItem(channel_jid, server_id, text, True)],
        fetched_at=fetched_at,
    )
    digest = post_hash(text)
    if status != "pending":
        db.update_classification(
            digest,
            status=status,
            reason=f"status: {status}" if status != "failed" else None,
            mode=mode,
            model=model,
            filter_version=1,
            error="boom" if status == "failed" else None,
            attempts=1,
            ai_backend=ai_backend,
        )
    return digest


def test_review_outcomes_transitions_conflicts_and_counts(db):
    p_matched = _seed_post(db, "Matched role 1", status="matched", server_id=1)
    p_matched_2 = _seed_post(db, "Matched role 2", status="matched", server_id=2)
    p_rejected = _seed_post(db, "Rejected role", status="rejected", server_id=3)
    p_failed = _seed_post(db, "Failed role", status="failed", server_id=4)
    p_pending = _seed_post(db, "Pending role", status="pending", server_id=5)

    # Initial counts
    counts = db.counts()
    assert counts.unreviewed == 2
    assert counts.applied == 0
    assert counts.dismissed == 0
    assert counts.reviewed == 0
    assert counts.rejected == 1
    assert counts.failed == 1
    assert counts.pending == 1
    assert counts.as_dict() == {
        "pending": 1,
        "unreviewed": 2,
        "applied": 0,
        "dismissed": 0,
        "rejected": 1,
        "failed": 1,
        "reviewed": 0,
    }

    # Non-matched posts cannot be reviewed
    for digest in (p_rejected, p_failed, p_pending):
        for outcome in ("applied", "dismissed", None, True, False):
            ok, msg = db.review_post(digest, outcome)
            assert not ok
            assert "Matched" in msg

    # Missing post
    ok, msg = db.review_post("0" * 64, "applied")
    assert not ok
    assert "not found" in msg.lower()

    # Invalid outcome rejected
    with pytest.raises(DatabaseError):
        db.review_post(p_matched, "archived")  # type: ignore[arg-type]

    # Unreviewed -> applied -> conflict -> dismissed -> conflict -> undo -> conflict
    ok, _ = db.review_post(p_matched, "applied")
    assert ok
    ok, msg = db.review_post(p_matched, "applied")
    assert not ok
    assert "applied" in msg.lower()

    c = db.counts()
    assert (c.unreviewed, c.applied, c.dismissed, c.reviewed) == (1, 1, 0, 1)
    assert db.list_posts("applied")["total"] == 1
    assert db.list_posts("dismissed")["total"] == 0
    assert db.list_posts("reviewed")["total"] == 1
    assert db.list_posts("applied")["posts"][0]["review_outcome"] == "applied"

    # Switch applied -> dismissed
    ok, _ = db.review_post(p_matched, "dismissed")
    assert ok
    ok, msg = db.review_post(p_matched, "dismissed")
    assert not ok
    assert "dismissed" in msg.lower()

    # Also mark second via legacy bool True -> applied
    ok, _ = db.review_post(p_matched_2, True)
    assert ok

    c = db.counts()
    assert (c.unreviewed, c.applied, c.dismissed, c.reviewed) == (0, 1, 1, 2)
    assert db.list_posts("applied")["total"] == 1
    assert db.list_posts("dismissed")["total"] == 1
    assert db.list_posts("reviewed")["total"] == 2
    assert db.list_posts("pending")["total"] == 1

    # Undo dismissed via None
    ok, _ = db.review_post(p_matched, None)
    assert ok
    with db.connection() as conn:
        row = dict(
            conn.execute(
                "SELECT reviewed_at, review_outcome FROM posts WHERE hash=?",
                (p_matched,),
            ).fetchone()
        )
        assert row["reviewed_at"] is None
        assert row["review_outcome"] is None

    # Undo again fails
    ok, msg = db.review_post(p_matched, None)
    assert not ok
    assert "not reviewed" in msg.lower()

    # Legacy bool False -> None clears applied
    ok, _ = db.review_post(p_matched_2, False)
    assert ok
    c = db.counts()
    assert (c.unreviewed, c.applied, c.dismissed, c.reviewed) == (2, 0, 0, 0)


def test_list_posts_search_filters_sort_and_pagination(db):
    db.upsert_source("wuzzuf", name="Wuzzuf", kind="wuzzuf", enabled=True)
    db.sync_channels(
        [
            ChannelInfo("ch1@newsletter", "Cairo Devs"),
            ChannelInfo("ch2@newsletter", "Alex Jobs"),
        ]
    )

    # Wuzzuf remote job with earliest first_seen but newest published_at
    db.save_external_post(
        "wuzzuf",
        "wz-1",
        "Full stack role using React and Python",
        title="Senior Backend Engineer",
        company="Nile Cloud",
        location="Maadi, Cairo, Egypt",
        work_mode="remote",
        published_at=1700005000,
        fetched_at=1700000100,
    )
    h_wz_1 = post_hash("Full stack role using React and Python")

    # Wuzzuf hybrid job with Arabic text and middle published_at
    db.save_external_post(
        "wuzzuf",
        "wz-2",
        "مطلوب مهندس برمجيات بايثون للعمل في القاهرة 100%",
        title="مهندس برمجيات",
        company="Delta Tech",
        location="Alexandria, Egypt",
        work_mode="hybrid",
        published_at=1700003000,
        fetched_at=1700000200,
    )
    h_wz_2 = post_hash("مطلوب مهندس برمجيات بايثون للعمل في القاهرة 100%")

    # WhatsApp channel 1 job with newest first_seen and no published_at
    db.save_page(
        "ch1@newsletter",
        [FetchedItem("ch1@newsletter", 1, "مطلوب مطور Flutter عن بعد", True)],
        fetched_at=1700000300,
    )
    h_wa_1 = post_hash("مطلوب مطور Flutter عن بعد")

    # WhatsApp channel 2 job with middle first_seen
    db.save_page(
        "ch2@newsletter",
        [FetchedItem("ch2@newsletter", 1, "DevOps Engineer needed in Giza", True)],
        fetched_at=1700000250,
    )
    h_wa_2 = post_hash("DevOps Engineer needed in Giza")

    for digest in (h_wz_1, h_wz_2, h_wa_1, h_wa_2):
        db.update_classification(
            digest,
            status="matched",
            reason="ok",
            mode="ai",
            model="claude-sonnet-4",
            filter_version=2,
            attempts=1,
            ai_backend="claude",
        )

    # Default sort is first_seen DESC
    all_seen = db.list_posts("unreviewed")
    assert [p["hash"] for p in all_seen["posts"]] == [h_wa_1, h_wa_2, h_wz_2, h_wz_1]

    # Observability fields returned on listed posts
    sample = all_seen["posts"][0]
    assert sample["ai_backend"] == "claude"
    assert sample["model"] == "claude-sonnet-4"
    assert sample["filter_version"] == 2

    # Sort by published DESC (NULL published_at last, ordered by first_seen DESC)
    by_pub = db.list_posts("unreviewed", sort="published")
    assert [p["hash"] for p in by_pub["posts"]] == [h_wz_1, h_wz_2, h_wa_1, h_wa_2]

    # Invalid sort raises
    with pytest.raises(DatabaseError):
        db.list_posts("unreviewed", sort="random")

    # Search English across title/company/location/content (case-insensitive)
    assert [p["hash"] for p in db.list_posts("unreviewed", search="nile cloud")["posts"]] == [h_wz_1]
    assert [p["hash"] for p in db.list_posts("unreviewed", search="SENIOR BACKEND")["posts"]] == [h_wz_1]
    assert [p["hash"] for p in db.list_posts("unreviewed", search="maadi")["posts"]] == [h_wz_1]
    assert [p["hash"] for p in db.list_posts("unreviewed", search="devops")["posts"]] == [h_wa_2]

    # Search Arabic
    assert [p["hash"] for p in db.list_posts("unreviewed", search="بايثون")["posts"]] == [h_wz_2]
    assert [p["hash"] for p in db.list_posts("unreviewed", search="مطور")["posts"]] == [h_wa_1]

    # Search escapes LIKE wildcards and resists SQL injection
    assert db.list_posts("unreviewed", search="100%")["total"] == 1
    assert db.list_posts("unreviewed", search="%' OR 1=1 --")["total"] == 0

    # Source filters: wuzzuf, whatsapp, specific channel JID
    assert {p["hash"] for p in db.list_posts("unreviewed", source="wuzzuf")["posts"]} == {h_wz_1, h_wz_2}
    assert {p["hash"] for p in db.list_posts("unreviewed", source="whatsapp")["posts"]} == {h_wa_1, h_wa_2}
    assert [p["hash"] for p in db.list_posts("unreviewed", source="ch1@newsletter")["posts"]] == [h_wa_1]
    assert [p["hash"] for p in db.list_posts("unreviewed", source="ch2@newsletter")["posts"]] == [h_wa_2]

    # Work mode filter (normalizes case/hyphens)
    assert [p["hash"] for p in db.list_posts("unreviewed", work_mode="remote")["posts"]] == [h_wz_1]
    assert [p["hash"] for p in db.list_posts("unreviewed", work_mode="HYBRID")["posts"]] == [h_wz_2]

    # Combined filter + pagination
    page_1 = db.list_posts("unreviewed", page=1, per_page=2)
    page_2 = db.list_posts("unreviewed", page=2, per_page=2)
    assert page_1["total"] == 4
    assert page_1["pages"] == 2
    assert [p["hash"] for p in page_1["posts"]] == [h_wa_1, h_wa_2]
    assert [p["hash"] for p in page_2["posts"]] == [h_wz_2, h_wz_1]


def test_run_history_observability_and_reset_source_cursor(db):
    # Fetch runs history with parsed per-source JSON summary
    f1 = db.start_fetch_run()
    db.finish_fetch_run(
        f1,
        status="ok",
        channels_total=2,
        channels_ok=2,
        channels_failed=0,
        new_posts=5,
        sources_total=1,
        sources_ok=1,
        sources_failed=0,
        sources_json='{"wuzzuf":{"new":3,"skipped_seen":4,"filtered_out":1}}',
    )
    f2 = db.start_fetch_run()
    db.finish_fetch_run(
        f2,
        status="error",
        channels_total=1,
        channels_ok=0,
        channels_failed=1,
        new_posts=0,
        error="timeout",
    )

    fetch_runs = db.list_fetch_runs(limit=10)
    assert len(fetch_runs) == 2
    assert fetch_runs[0]["id"] == f2
    assert fetch_runs[0]["error"] == "timeout"
    assert fetch_runs[0]["sources"] is None
    assert fetch_runs[1]["id"] == f1
    assert fetch_runs[1]["sources"] == {
        "wuzzuf": {"new": 3, "skipped_seen": 4, "filtered_out": 1}
    }
    assert len(db.list_fetch_runs(limit=1)) == 1

    # Classify runs observability (backend & model preserved across finish)
    c1 = db.start_classify_run(backend="claude", model="claude-sonnet-4")
    db.finish_classify_run(c1, status="ok", total=5, matched=2, rejected=3, failed=0)

    c2 = db.start_classify_run()
    db.finish_classify_run(
        c2,
        status="error",
        total=3,
        matched=1,
        rejected=1,
        failed=1,
        error="quota exceeded",
        backend="api",
        model="gpt-4o-mini",
    )

    classify_runs = db.list_classify_runs(limit=10)
    assert len(classify_runs) == 2
    assert classify_runs[0]["id"] == c2
    assert classify_runs[0]["backend"] == "api"
    assert classify_runs[0]["model"] == "gpt-4o-mini"
    assert classify_runs[1]["id"] == c1
    assert classify_runs[1]["backend"] == "claude"
    assert classify_runs[1]["model"] == "claude-sonnet-4"

    # Reset source cursor
    assert db.reset_source_cursor("missing") is False
    db.upsert_source("wuzzuf", name="Wuzzuf", kind="wuzzuf", enabled=True)
    db.update_source_state("wuzzuf", cursor="1766346935")
    assert db.get_source("wuzzuf")["cursor"] == "1766346935"
    assert db.reset_source_cursor("wuzzuf") is True
    assert db.get_source("wuzzuf")["cursor"] is None


def test_observed_source_values_normalizes_work_type_tokens(db):
    db.upsert_source("wuzzuf", name="Wuzzuf", kind="wuzzuf", enabled=True)
    db.save_external_post(
        "wuzzuf",
        "w1",
        "Job 1",
        work_type="Full Time, Part-Time, Work From Home",
    )
    db.save_external_post(
        "wuzzuf",
        "w2",
        "Job 2",
        work_type="full_time, Internship",
    )
    observed = db.observed_source_values("wuzzuf")
    assert observed["work_types"] == ["full_time", "internship", "part_time", "work_from_home"]


