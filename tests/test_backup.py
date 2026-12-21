from __future__ import annotations

import contextlib
import sqlite3

from jobscraper.backup import (
    PRE_CLASSIFY_BACKUP_NAME,
    create_pre_classify_backup,
    pre_classify_backup_path,
)
from jobscraper.db import Database
from jobscraper.models import ChannelInfo, FetchedItem


def test_create_pre_classify_backup_captures_wal_state_and_replaces(app_paths, db):
    db.sync_channels([ChannelInfo("a@newsletter", "A")])
    db.save_page("a@newsletter", [FetchedItem("a@newsletter", 1, "First post", True)])

    expected_path = pre_classify_backup_path(app_paths)
    assert expected_path == app_paths.backups / PRE_CLASSIFY_BACKUP_NAME

    # Keep a WAL reader/writer connection open to confirm online backup safety.
    with db.connection() as live:
        live.execute("SELECT COUNT(*) FROM posts").fetchone()
        created = create_pre_classify_backup(app_paths, db)

    assert created == expected_path
    assert created.exists()
    with contextlib.closing(sqlite3.connect(str(created))) as conn:
        rows = conn.execute("SELECT content FROM posts ORDER BY content").fetchall()
    assert [row[0] for row in rows] == ["First post"]

    # Mutate live DB and re-run backup: rolling file is replaced, no extra files left.
    db.save_page("a@newsletter", [FetchedItem("a@newsletter", 2, "Second post", True)])
    created2 = create_pre_classify_backup(app_paths, db)
    assert created2 == expected_path
    with contextlib.closing(sqlite3.connect(str(created2))) as conn:
        rows2 = conn.execute("SELECT content FROM posts ORDER BY content").fetchall()
    assert [row[0] for row in rows2] == ["First post", "Second post"]
    assert list(app_paths.backups.iterdir()) == [expected_path]


def test_create_pre_classify_backup_skips_missing_or_memory_db(app_paths):
    mem_db = Database(":memory:")
    assert create_pre_classify_backup(app_paths, mem_db) is None

    missing_db = Database(app_paths.root / "missing.db")
    assert create_pre_classify_backup(app_paths, missing_db) is None
    assert not pre_classify_backup_path(app_paths).exists()
