"""Rolling WAL-safe SQLite backups created before classification writes."""

from __future__ import annotations

import os
import sqlite3
import tempfile
from pathlib import Path

from .db import Database
from .paths import AppPaths

PRE_CLASSIFY_BACKUP_NAME = "data.pre-classify.db"


def pre_classify_backup_path(paths: AppPaths) -> Path:
    """Return the path for the single rolling pre-classify SQLite backup."""
    return paths.backups / PRE_CLASSIFY_BACKUP_NAME


def create_pre_classify_backup(paths: AppPaths, db: Database) -> Path | None:
    """Write a WAL-safe rolling backup using SQLite's online backup() API.

    Returns the backup path on success, or `None` when the database file does
    not exist on disk (e.g. an in-memory test database).
    """
    if str(db.path) == ":memory:" or not db.path.exists():
        return None

    paths.backups.mkdir(parents=True, exist_ok=True)
    target = pre_classify_backup_path(paths)
    fd, tmp_name = tempfile.mkstemp(
        prefix=".data.pre-classify.", suffix=".tmp", dir=str(paths.backups)
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        dest = sqlite3.connect(str(tmp_path))
        try:
            with db.connection() as source:
                source.backup(dest)
            dest.commit()
        finally:
            dest.close()
        with tmp_path.open("rb+") as handle:
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
    return target
