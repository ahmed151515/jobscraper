"""SQLite storage. This module never imports the WhatsApp client."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

from .config import normalize_wuzzuf_mode_token
from .hashing import post_hash
from .models import ChannelInfo, Counts, FetchedItem, StatusData

SCHEMA_VERSION = 3
_UNSET: Any = object()
_SQLITE_IN_CHUNK = 500
_TABS = {
    "unreviewed": "c.status = 'matched' AND p.review_outcome IS NULL AND p.reviewed_at IS NULL",
    "applied": "c.status = 'matched' AND p.review_outcome = 'applied'",
    "dismissed": "c.status = 'matched' AND p.review_outcome = 'dismissed'",
    "rejected": "c.status = 'rejected'",
    "failed": "c.status = 'failed'",
    "pending": "c.status = 'pending'",
    "reviewed": "c.status = 'matched' AND (p.review_outcome IS NOT NULL OR p.reviewed_at IS NOT NULL)",
}


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


_SORT_CLAUSES = {
    "first_seen": "p.first_seen_at DESC, p.hash",
    "published": "(p.published_at IS NULL) ASC, p.published_at DESC, p.first_seen_at DESC, p.hash",
}


class DatabaseError(RuntimeError):
    """Unexpected database state or operation."""


def utc_now() -> int:
    return int(time.time())


_ALTER_ADD_COLUMN_RE = re.compile(
    r"^\s*ALTER\s+TABLE\s+(\w+)\s+ADD\s+COLUMN\s+(\w+)\b",
    re.IGNORECASE,
)


def _split_sql_statements(sql: str) -> list[str]:
    statements: list[str] = []
    buffer: list[str] = []
    for line in sql.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        buffer.append(line)
        chunk = "\n".join(buffer)
        if sqlite3.complete_statement(chunk):
            statement = chunk.strip()
            if statement:
                statements.append(statement)
            buffer.clear()
    leftover = "\n".join(buffer).strip()
    if leftover:
        statements.append(leftover)
    return statements


def _execute_sql_statements(connection: sqlite3.Connection, sql: str) -> None:
    for statement in _split_sql_statements(sql):
        connection.execute(statement)


def _apply_migration_idempotent(connection: sqlite3.Connection, sql: str) -> None:
    """Apply a migration SQL script idempotently inside the caller's transaction."""
    columns_cache: dict[str, set[str]] = {}
    for statement in _split_sql_statements(sql):
        match = _ALTER_ADD_COLUMN_RE.match(statement)
        if match:
            table, column = match.group(1), match.group(2)
            if table not in columns_cache:
                columns_cache[table] = {
                    str(row[1])
                    for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
                }
            if column in columns_cache[table]:
                continue
            connection.execute(statement)
            columns_cache[table].add(column)
        else:
            connection.execute(statement)


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(
            str(self.path),
            timeout=5.0,
            isolation_level=None,
        )
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=5000")
            connection.execute("PRAGMA synchronous=NORMAL")
            yield connection
        finally:
            connection.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
            except BaseException:
                connection.execute("ROLLBACK")
                raise
            else:
                connection.execute("COMMIT")

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        migrations_dir = Path(__file__).parent / "migrations"
        initial_sql = (migrations_dir / "001_initial.sql").read_text(encoding="utf-8")
        migration_002 = (migrations_dir / "002_multi_source.sql").read_text(
            encoding="utf-8"
        )
        migration_003 = (
            migrations_dir / "003_review_outcome_and_observability.sql"
        ).read_text(encoding="utf-8")
        with self.connection() as connection:
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version > SCHEMA_VERSION:
                raise DatabaseError(
                    f"database schema version {version} is newer than this program"
                )
        if 0 < version < SCHEMA_VERSION and str(self.path) != ":memory:" and self.path.exists():
            from .backup import create_pre_classify_backup
            from .paths import AppPaths

            create_pre_classify_backup(AppPaths(self.path.parent), self)
        with self.connection() as connection:
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version > SCHEMA_VERSION:
                raise DatabaseError(
                    f"database schema version {version} is newer than this program"
                )
            connection.execute("PRAGMA journal_mode=WAL")
            if version < SCHEMA_VERSION:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    if version == 0:
                        _execute_sql_statements(connection, initial_sql)
                        _apply_migration_idempotent(connection, migration_002)
                        _apply_migration_idempotent(connection, migration_003)
                    elif version == 1:
                        _apply_migration_idempotent(connection, migration_002)
                        _apply_migration_idempotent(connection, migration_003)
                    elif version == 2:
                        _apply_migration_idempotent(connection, migration_003)
                    else:
                        raise DatabaseError(
                            f"unsupported database schema version {version}"
                        )
                    connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                except BaseException:
                    connection.execute("ROLLBACK")
                    raise
                else:
                    connection.execute("COMMIT")

    # Channels ---------------------------------------------------------

    def sync_channels(self, channels: Iterable[ChannelInfo]) -> None:
        now = utc_now()
        with self.transaction() as connection:
            for channel in channels:
                connection.execute(
                    """
                    INSERT INTO channels(jid, name, created_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(jid) DO UPDATE SET name=excluded.name
                    """,
                    (channel.jid, channel.name or channel.jid, now),
                )

    def list_channels(self) -> list[dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM channels ORDER BY name COLLATE NOCASE, jid"
            ).fetchall()
        return [dict(row) for row in rows]

    def enabled_channels(self) -> list[dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM channels WHERE enabled=1 "
                "ORDER BY name COLLATE NOCASE, jid"
            ).fetchall()
        return [dict(row) for row in rows]

    def channel_count(self) -> int:
        with self.connection() as connection:
            return int(connection.execute("SELECT COUNT(*) FROM channels").fetchone()[0])

    def set_channel_enabled(self, jid: str, enabled: bool) -> bool:
        with self.transaction() as connection:
            cursor = connection.execute(
                "UPDATE channels SET enabled=? WHERE jid=?", (1 if enabled else 0, jid)
            )
            return cursor.rowcount > 0

    def set_all_channels_enabled(self, enabled: bool) -> int:
        with self.transaction() as connection:
            cursor = connection.execute(
                "UPDATE channels SET enabled=?", (1 if enabled else 0,)
            )
            return cursor.rowcount

    def set_channel_error(self, jid: str, error: str | None) -> None:
        with self.transaction() as connection:
            connection.execute(
                "UPDATE channels SET last_error=? WHERE jid=?", (error, jid)
            )

    def touch_channel(self, jid: str, *, fetched_at: int | None = None) -> None:
        with self.transaction() as connection:
            connection.execute(
                "UPDATE channels SET last_fetched_at=? WHERE jid=?",
                (fetched_at or utc_now(), jid),
            )

    # Posts and fetching ------------------------------------------------

    def save_page(
        self,
        channel_jid: str,
        items: Iterable[FetchedItem],
        *,
        fetched_at: int | None = None,
        advance_cursor: bool = True,
    ) -> int:
        """Store one fetched page and optionally advance the Channel cursor.

        A transaction holds the whole page, so a crash cannot leave the cursor
        ahead of the Posts. Contentless, duplicate, and already-seen items still
        contribute to the cursor. Callers that fetch multiple pages pass
        ``advance_cursor=False`` and advance the cursor only after every page
        has been stored; this keeps the cursor below pages that were not saved.
        """
        rows = list(items)
        now = fetched_at or utc_now()
        new_posts = 0
        max_server_id = 0
        with self.transaction() as connection:
            existing_channel = connection.execute(
                "SELECT last_server_id FROM channels WHERE jid=?", (channel_jid,)
            ).fetchone()
            if existing_channel is None:
                connection.execute(
                    "INSERT INTO channels(jid, name, created_at) VALUES (?, ?, ?)",
                    (channel_jid, channel_jid, now),
                )
                cursor = 0
            else:
                cursor = int(existing_channel[0] or 0)

            for item in rows:
                server_id = int(item.server_id)
                max_server_id = max(max_server_id, server_id)
                if server_id <= cursor:
                    continue
                text = (item.text or "").strip()
                if not text:
                    continue
                digest = post_hash(text)
                exists = connection.execute(
                    "SELECT 1 FROM posts WHERE hash=?", (digest,)
                ).fetchone()
                if exists is None:
                    connection.execute(
                        "INSERT INTO posts(hash, content, first_seen_at) "
                        "VALUES (?, ?, ?)",
                        (digest, text, now),
                    )
                    connection.execute(
                        "INSERT INTO classifications(post_hash, status) "
                        "VALUES (?, 'pending')",
                        (digest,),
                    )
                    new_posts += 1
                else:
                    connection.execute(
                        "INSERT OR IGNORE INTO classifications(post_hash, status) "
                        "VALUES (?, 'pending')",
                        (digest,),
                    )
                connection.execute(
                    """
                    INSERT OR IGNORE INTO post_channels
                        (post_hash, channel_jid, server_id, first_seen_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (digest, channel_jid, server_id, now),
                )

            if advance_cursor:
                if max_server_id:
                    connection.execute(
                        """
                        UPDATE channels
                        SET last_server_id=MAX(last_server_id, ?),
                            last_fetched_at=?,
                            last_error=NULL
                        WHERE jid=?
                        """,
                        (max_server_id, now, channel_jid),
                    )
                else:
                    connection.execute(
                        "UPDATE channels SET last_fetched_at=?, last_error=NULL "
                        "WHERE jid=?",
                        (now, channel_jid),
                    )
        return new_posts

    def finish_channel_fetch(
        self,
        channel_jid: str,
        server_id: int,
        *,
        fetched_at: int | None = None,
    ) -> None:
        """Mark a Channel fetch complete and advance its cursor."""
        now = fetched_at or utc_now()
        with self.transaction() as connection:
            if server_id > 0:
                connection.execute(
                    """
                    UPDATE channels
                    SET last_server_id=MAX(last_server_id, ?),
                        last_fetched_at=?,
                        last_error=NULL
                    WHERE jid=?
                    """,
                    (int(server_id), now, channel_jid),
                )
            else:
                connection.execute(
                    "UPDATE channels SET last_fetched_at=?, last_error=NULL "
                    "WHERE jid=?",
                    (now, channel_jid),
                )

    # Sources -----------------------------------------------------------
    # ADR-0007: config.json is authoritative for external Source `enabled`
    # state. `sources.enabled` in schema v2 is non-authoritative metadata kept
    # intact to avoid schema churn.

    def upsert_source(
        self,
        source_key: str,
        *,
        name: str,
        kind: str,
        enabled: bool | None = None,
        updated_at: int | None = None,
    ) -> None:
        now = updated_at if updated_at is not None else utc_now()
        with self.transaction() as connection:
            if enabled is None:
                connection.execute(
                    """
                    INSERT INTO sources(source_key, name, kind, enabled, updated_at)
                    VALUES (?, ?, ?, 0, ?)
                    ON CONFLICT(source_key) DO UPDATE SET
                        name=excluded.name,
                        kind=excluded.kind,
                        updated_at=excluded.updated_at
                    """,
                    (source_key, name, kind, now),
                )
            else:
                connection.execute(
                    """
                    INSERT INTO sources(source_key, name, kind, enabled, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(source_key) DO UPDATE SET
                        name=excluded.name,
                        kind=excluded.kind,
                        enabled=excluded.enabled,
                        updated_at=excluded.updated_at
                    """,
                    (source_key, name, kind, 1 if enabled else 0, now),
                )

    def get_source(self, source_key: str) -> dict[str, Any] | None:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT * FROM sources WHERE source_key=?", (source_key,)
            ).fetchone()
        return dict(row) if row else None

    def list_sources(self) -> list[dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM sources ORDER BY name COLLATE NOCASE, source_key"
            ).fetchall()
        return [dict(row) for row in rows]

    def update_source_state(
        self,
        source_key: str,
        *,
        last_fetched_at: int | None = _UNSET,
        last_error: str | None = _UNSET,
        cursor: str | None = _UNSET,
        enabled: bool | None = _UNSET,
        updated_at: int | None = None,
    ) -> bool:
        assignments: list[str] = ["updated_at=?"]
        params: list[Any] = [updated_at if updated_at is not None else utc_now()]
        if last_fetched_at is not _UNSET:
            assignments.append("last_fetched_at=?")
            params.append(last_fetched_at)
        if last_error is not _UNSET:
            assignments.append("last_error=?")
            params.append(last_error)
        if cursor is not _UNSET:
            assignments.append("cursor=?")
            params.append(cursor)
        if enabled is not _UNSET:
            assignments.append("enabled=?")
            params.append(1 if enabled else 0)
        params.append(source_key)
        sql = f"UPDATE sources SET {', '.join(assignments)} WHERE source_key=?"
        with self.transaction() as connection:
            cur = connection.execute(sql, params)
            return cur.rowcount > 0

    def existing_external_ids(
        self, source_key: str, external_ids: Iterable[str] | None = None
    ) -> set[str]:
        with self.connection() as connection:
            if external_ids is None:
                rows = connection.execute(
                    "SELECT external_id FROM post_sources WHERE source_key=?",
                    (source_key,),
                ).fetchall()
                return {str(row[0]) for row in rows}
            candidates = [str(item) for item in external_ids if item is not None]
            if not candidates:
                return set()
            found: set[str] = set()
            for start in range(0, len(candidates), _SQLITE_IN_CHUNK):
                chunk = candidates[start : start + _SQLITE_IN_CHUNK]
                placeholders = ",".join("?" for _ in chunk)
                rows = connection.execute(
                    f"SELECT external_id FROM post_sources "
                    f"WHERE source_key=? AND external_id IN ({placeholders})",
                    [source_key, *chunk],
                ).fetchall()
                found.update(str(row[0]) for row in rows)
            return found

    def save_external_post(
        self,
        source_key: str,
        external_id: str,
        content: str,
        *,
        title: str | None = None,
        company: str | None = None,
        url: str | None = None,
        location: str | None = None,
        work_mode: str | None = None,
        career_level: str | None = None,
        work_type: str | None = None,
        categories: str | None = None,
        published_at: int | None = None,
        expires_at: int | None = None,
        salary: str | None = None,
        fetched_at: int | None = None,
    ) -> bool:
        """Persist one external Source Post with strict (source_key, external_id) dedup.

        Returns True when a new ``posts`` row was inserted, False when the
        External ID was already recorded or an exact ``post_hash`` already existed
        (in which case ``post_sources`` is linked to that existing Post without
        modifying its content or resetting its classification).
        """
        text = (content or "").strip()
        if not text:
            return False
        now = fetched_at if fetched_at is not None else utc_now()
        digest = post_hash(text)
        with self.transaction() as connection:
            seen = connection.execute(
                "SELECT 1 FROM post_sources WHERE source_key=? AND external_id=?",
                (source_key, external_id),
            ).fetchone()
            if seen is not None:
                return False
            exists = connection.execute(
                "SELECT 1 FROM posts WHERE hash=?", (digest,)
            ).fetchone()
            created = False
            if exists is None:
                connection.execute(
                    """
                    INSERT INTO posts(
                        hash, content, first_seen_at,
                        title, company, url, location, work_mode,
                        career_level, work_type, categories,
                        published_at, expires_at, salary
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        digest,
                        text,
                        now,
                        title,
                        company,
                        url,
                        location,
                        work_mode,
                        career_level,
                        work_type,
                        categories,
                        published_at,
                        expires_at,
                        salary,
                    ),
                )
                connection.execute(
                    "INSERT INTO classifications(post_hash, status) "
                    "VALUES (?, 'pending')",
                    (digest,),
                )
                created = True
            else:
                connection.execute(
                    "INSERT OR IGNORE INTO classifications(post_hash, status) "
                    "VALUES (?, 'pending')",
                    (digest,),
                )
            connection.execute(
                """
                INSERT OR IGNORE INTO post_sources
                    (post_hash, source_key, external_id, first_seen_at)
                VALUES (?, ?, ?, ?)
                """,
                (digest, source_key, external_id, now),
            )
            return created

    def observed_source_values(self, source_key: str) -> dict[str, list[str]]:
        """Return distinct observed filter-dimension values stored for a Source."""
        cities: dict[str, str] = {}
        work_modes: dict[str, str] = {}
        career_levels: dict[str, str] = {}
        work_types: dict[str, str] = {}
        work_roles: dict[str, str] = {}

        def _add(bucket: dict[str, str], value: str | None) -> None:
            if not value:
                return
            cleaned = value.strip()
            if cleaned:
                bucket.setdefault(cleaned.casefold(), cleaned)

        with self.connection() as connection:
            rows = connection.execute(
                """
                SELECT DISTINCT p.location, p.work_mode, p.career_level,
                                p.work_type, p.categories
                FROM posts p
                JOIN post_sources ps ON ps.post_hash = p.hash
                WHERE ps.source_key = ?
                """,
                (source_key,),
            ).fetchall()

        for row in rows:
            location = row["location"]
            if location:
                parts = [p.strip() for p in str(location).split(",") if p.strip()]
                if len(parts) >= 2:
                    _add(cities, parts[-2])
            _add(work_modes, row["work_mode"])
            _add(career_levels, row["career_level"])
            if row["work_type"]:
                for part in str(row["work_type"]).split(","):
                    cleaned = part.strip()
                    if cleaned:
                        _add(work_types, normalize_wuzzuf_mode_token(cleaned))
            if row["categories"]:
                for part in str(row["categories"]).split(","):
                    _add(work_roles, part)

        return {
            "cities": sorted(cities.values(), key=str.casefold),
            "work_modes": sorted(work_modes.values(), key=str.casefold),
            "career_levels": sorted(career_levels.values(), key=str.casefold),
            "work_types": sorted(work_types.values(), key=str.casefold),
            "work_roles": sorted(work_roles.values(), key=str.casefold),
        }

    # Runs --------------------------------------------------------------

    def start_fetch_run(self) -> int:
        with self.transaction() as connection:
            cursor = connection.execute(
                "INSERT INTO fetch_runs(started_at, status) VALUES (?, 'running')",
                (utc_now(),),
            )
            return int(cursor.lastrowid)

    def finish_fetch_run(
        self,
        run_id: int,
        *,
        status: str,
        channels_total: int,
        channels_ok: int,
        channels_failed: int,
        new_posts: int,
        error: str | None = None,
        sources_total: int = 0,
        sources_ok: int = 0,
        sources_failed: int = 0,
        sources_json: str | None = None,
    ) -> None:
        with self.transaction() as connection:
            connection.execute(
                """
                UPDATE fetch_runs
                SET finished_at=?, status=?, channels_total=?, channels_ok=?,
                    channels_failed=?, new_posts=?, error=?,
                    sources_total=?, sources_ok=?, sources_failed=?, sources_json=?
                WHERE id=?
                """,
                (
                    utc_now(),
                    status,
                    channels_total,
                    channels_ok,
                    channels_failed,
                    new_posts,
                    error,
                    sources_total,
                    sources_ok,
                    sources_failed,
                    sources_json,
                    run_id,
                ),
            )

    def reset_source_cursor(self, source_key: str) -> bool:
        """Clear the stored watermark cursor for an external Source."""
        return self.update_source_state(source_key, cursor=None)

    def start_classify_run(
        self,
        *,
        backend: str | None = None,
        model: str | None = None,
    ) -> int:
        with self.transaction() as connection:
            cursor = connection.execute(
                "INSERT INTO classify_runs(started_at, status, backend, model) "
                "VALUES (?, 'running', ?, ?)",
                (utc_now(), backend, model),
            )
            return int(cursor.lastrowid)

    def finish_classify_run(
        self,
        run_id: int,
        *,
        status: str,
        total: int,
        matched: int,
        rejected: int,
        failed: int,
        error: str | None = None,
        backend: str | None = _UNSET,
        model: str | None = _UNSET,
    ) -> None:
        assignments = [
            "finished_at=?",
            "status=?",
            "total=?",
            "matched=?",
            "rejected=?",
            "failed=?",
            "error=?",
        ]
        params: list[Any] = [utc_now(), status, total, matched, rejected, failed, error]
        if backend is not _UNSET:
            assignments.append("backend=?")
            params.append(backend)
        if model is not _UNSET:
            assignments.append("model=?")
            params.append(model)
        params.append(run_id)
        with self.transaction() as connection:
            connection.execute(
                f"UPDATE classify_runs SET {', '.join(assignments)} WHERE id=?",
                params,
            )

    # Classification ---------------------------------------------------

    def counts(self) -> Counts:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT status, COUNT(*) AS amount FROM classifications GROUP BY status"
            ).fetchall()
            review_rows = connection.execute(
                """
                SELECT
                    SUM(CASE WHEN p.review_outcome = 'applied'
                              OR (p.review_outcome IS NULL AND p.reviewed_at IS NOT NULL)
                             THEN 1 ELSE 0 END) AS applied,
                    SUM(CASE WHEN p.review_outcome = 'dismissed'
                             THEN 1 ELSE 0 END) AS dismissed,
                    SUM(CASE WHEN p.review_outcome IS NULL AND p.reviewed_at IS NULL
                             THEN 1 ELSE 0 END) AS unreviewed
                FROM classifications c
                JOIN posts p ON p.hash=c.post_hash
                WHERE c.status='matched'
                """
            ).fetchone()
        by_status = {str(row["status"]): int(row["amount"]) for row in rows}
        applied = int(review_rows["applied"] or 0) if review_rows else 0
        dismissed = int(review_rows["dismissed"] or 0) if review_rows else 0
        unreviewed = int(review_rows["unreviewed"] or 0) if review_rows else 0
        return Counts(
            pending=by_status.get("pending", 0),
            unreviewed=unreviewed,
            applied=applied,
            dismissed=dismissed,
            rejected=by_status.get("rejected", 0),
            failed=by_status.get("failed", 0),
            reviewed=applied + dismissed,
        )

    def pending_posts(self, limit: int | None = None) -> list[dict[str, Any]]:
        sql = """
            SELECT p.hash, p.content, p.first_seen_at, c.status, c.attempts
            FROM classifications c
            JOIN posts p ON p.hash=c.post_hash
            WHERE c.status IN ('pending', 'failed')
            ORDER BY p.first_seen_at DESC, p.hash
        """
        parameters: tuple[Any, ...] = ()
        if limit is not None:
            sql += " LIMIT ?"
            parameters = (max(1, int(limit)),)
        with self.connection() as connection:
            rows = connection.execute(sql, parameters).fetchall()
        return [dict(row) for row in rows]

    def update_classification(
        self,
        digest: str,
        *,
        status: str,
        reason: str | None,
        mode: str | None,
        model: str | None,
        filter_version: int,
        error: str | None = None,
        attempts: int = 0,
        ai_backend: str | None = None,
    ) -> None:
        if status not in {"matched", "rejected", "failed"}:
            raise DatabaseError(f"invalid classification status {status}")
        with self.transaction() as connection:
            connection.execute(
                """
                UPDATE classifications
                SET status=?, reason=?, mode=?, model=?, filter_version=?,
                    error=?, attempts=?, classified_at=?, ai_backend=?
                WHERE post_hash=?
                """,
                (
                    status,
                    reason,
                    mode,
                    model,
                    filter_version,
                    error,
                    attempts,
                    utc_now(),
                    ai_backend,
                    digest,
                ),
            )

    def list_posts(
        self,
        tab: str,
        page: int = 1,
        per_page: int = 50,
        *,
        search: str | None = None,
        source: str | None = None,
        work_mode: str | None = None,
        sort: str = "first_seen",
    ) -> dict[str, Any]:
        if tab not in _TABS:
            raise DatabaseError(f"unknown tab {tab!r}")
        if sort not in _SORT_CLAUSES:
            raise DatabaseError(f"unknown sort {sort!r}")
        page = max(1, int(page))
        per_page = max(1, min(200, int(per_page)))
        conditions = [_TABS[tab]]
        params: list[Any] = []
        if search is not None:
            needle = search.strip()
            if needle:
                pattern = f"%{_escape_like(needle)}%"
                conditions.append(
                    "("
                    "COALESCE(p.title, '') LIKE ? ESCAPE '\\' "
                    "OR COALESCE(p.company, '') LIKE ? ESCAPE '\\' "
                    "OR COALESCE(p.location, '') LIKE ? ESCAPE '\\' "
                    "OR p.content LIKE ? ESCAPE '\\'"
                    ")"
                )
                params.extend((pattern, pattern, pattern, pattern))
        if source is not None:
            src = source.strip()
            if src and src.casefold() != "all":
                if src == "whatsapp":
                    conditions.append(
                        "EXISTS (SELECT 1 FROM post_channels pc "
                        "WHERE pc.post_hash = p.hash)"
                    )
                else:
                    conditions.append(
                        "("
                        "EXISTS (SELECT 1 FROM post_channels pc "
                        "WHERE pc.post_hash = p.hash AND pc.channel_jid = ?) "
                        "OR EXISTS (SELECT 1 FROM post_sources ps "
                        "WHERE ps.post_hash = p.hash AND ps.source_key = ?)"
                        ")"
                    )
                    params.extend((src, src))
        if work_mode is not None:
            wm = work_mode.strip()
            if wm and wm.casefold() != "all":
                conditions.append(
                    "LOWER(REPLACE(REPLACE(COALESCE(p.work_mode, ''), '-', '_'), ' ', '_')) = ?"
                )
                params.append(normalize_wuzzuf_mode_token(wm))
        where = " AND ".join(conditions)
        order_by = _SORT_CLAUSES[sort]
        with self.connection() as connection:
            total = int(
                connection.execute(
                    f"""
                    SELECT COUNT(*)
                    FROM classifications c
                    JOIN posts p ON p.hash=c.post_hash
                    WHERE {where}
                    """,
                    params,
                ).fetchone()[0]
            )
            rows = connection.execute(
                f"""
                SELECT p.hash, p.content, p.first_seen_at, p.reviewed_at, p.review_outcome,
                       p.title, p.company, p.url, p.location, p.work_mode,
                       p.career_level, p.work_type, p.categories,
                       p.published_at, p.expires_at, p.salary,
                       c.status, c.reason, c.error, c.mode, c.model,
                       c.ai_backend, c.filter_version, c.classified_at, c.attempts
                FROM classifications c
                JOIN posts p ON p.hash=c.post_hash
                WHERE {where}
                ORDER BY {order_by}
                LIMIT ? OFFSET ?
                """,
                [*params, per_page, (page - 1) * per_page],
            ).fetchall()
            posts = []
            for row in rows:
                channels = connection.execute(
                    """
                    SELECT DISTINCT pc.channel_jid, ch.name
                    FROM post_channels pc
                    JOIN channels ch ON ch.jid=pc.channel_jid
                    WHERE pc.post_hash=?
                    ORDER BY ch.name COLLATE NOCASE, pc.channel_jid
                    """,
                    (row["hash"],),
                ).fetchall()
                external_sources = connection.execute(
                    """
                    SELECT DISTINCT ps.source_key, s.name, s.kind
                    FROM post_sources ps
                    JOIN sources s ON s.source_key=ps.source_key
                    WHERE ps.post_hash=?
                    ORDER BY s.name COLLATE NOCASE, ps.source_key
                    """,
                    (row["hash"],),
                ).fetchall()
                sources = [
                    {
                        "kind": "whatsapp",
                        "key": item["channel_jid"],
                        "name": item["name"],
                    }
                    for item in channels
                ] + [
                    {
                        "kind": item["kind"],
                        "key": item["source_key"],
                        "name": item["name"],
                    }
                    for item in external_sources
                ]
                sources.sort(
                    key=lambda item: (item["name"].lower(), item["kind"], item["key"])
                )
                posts.append(
                    {
                        **dict(row),
                        "channels": [
                            {"jid": item["channel_jid"], "name": item["name"]}
                            for item in channels
                        ],
                        "sources": sources,
                    }
                )
        pages = max(1, (total + per_page - 1) // per_page)
        return {
            "tab": tab,
            "page": page,
            "per_page": per_page,
            "pages": pages,
            "total": total,
            "posts": posts,
        }

    def review_post(
        self, digest: str, outcome: str | bool | None
    ) -> tuple[bool, str]:
        if isinstance(outcome, bool):
            target: str | None = "applied" if outcome else None
        elif outcome is None:
            target = None
        elif outcome in {"applied", "dismissed"}:
            target = outcome
        else:
            raise DatabaseError(f"invalid review outcome {outcome!r}")
        with self.transaction() as connection:
            row = connection.execute(
                """
                SELECT c.status, p.reviewed_at, p.review_outcome
                FROM classifications c
                JOIN posts p ON p.hash=c.post_hash
                WHERE p.hash=?
                """,
                (digest,),
            ).fetchone()
            if row is None:
                return False, "Post not found"
            if row["status"] != "matched":
                return False, "Only Matched Posts can be reviewed"
            current_reviewed_at = row["reviewed_at"]
            current_outcome = row["review_outcome"]
            if current_outcome is None and current_reviewed_at is not None:
                current_outcome = "applied"
            if target is not None:
                if current_outcome == target and current_reviewed_at is not None:
                    return False, f"Post is already {target}"
                connection.execute(
                    "UPDATE posts SET reviewed_at=?, review_outcome=? WHERE hash=?",
                    (utc_now(), target, digest),
                )
                return True, "Applied" if target == "applied" else "Dismissed"
            if current_outcome is None and current_reviewed_at is None:
                return False, "Post is not reviewed"
            connection.execute(
                "UPDATE posts SET reviewed_at=NULL, review_outcome=NULL WHERE hash=?",
                (digest,),
            )
            return True, "Review undone"

    # Status ------------------------------------------------------------

    def latest_fetch_run(self) -> dict[str, Any] | None:
        runs = self.list_fetch_runs(limit=1)
        return runs[0] if runs else None

    def list_fetch_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM fetch_runs ORDER BY started_at DESC, id DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            raw_json = item.get("sources_json")
            if raw_json:
                try:
                    item["sources"] = json.loads(raw_json)
                except (TypeError, ValueError):
                    item["sources"] = None
            else:
                item["sources"] = None
            results.append(item)
        return results

    def latest_classify_run(self) -> dict[str, Any] | None:
        runs = self.list_classify_runs(limit=1)
        return runs[0] if runs else None

    def list_classify_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM classify_runs ORDER BY started_at DESC, id DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        return [dict(row) for row in rows]

    def failed_errors(self, limit: int = 5) -> list[dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                """
                SELECT p.content, c.error, c.attempts
                FROM classifications c
                JOIN posts p ON p.hash=c.post_hash
                WHERE c.status='failed'
                ORDER BY c.classified_at DESC, p.hash
                LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()
        return [dict(row) for row in rows]

    def channel_post_counts(self) -> dict[str, int]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT channel_jid, COUNT(*) AS amount FROM post_channels "
                "GROUP BY channel_jid"
            ).fetchall()
        return {str(row["channel_jid"]): int(row["amount"]) for row in rows}

    def source_post_counts(self) -> dict[str, int]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT source_key, COUNT(*) AS amount FROM post_sources "
                "GROUP BY source_key"
            ).fetchall()
        return {str(row["source_key"]): int(row["amount"]) for row in rows}

    def status_data(self) -> StatusData:
        return StatusData(
            counts=self.counts(),
            channels=self.list_channels(),
            last_fetch=self.latest_fetch_run(),
            last_classify=self.latest_classify_run(),
        )

    def get_app_state(self, key: str) -> str | None:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT value FROM app_state WHERE key=?", (key,)
            ).fetchone()
        return str(row["value"]) if row else None

    def set_app_state(self, key: str, value: str) -> None:
        with self.transaction() as connection:
            connection.execute(
                """
                INSERT INTO app_state(key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
                """,
                (key, value),
            )
