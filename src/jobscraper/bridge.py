"""Shared single-writer bridge for interactive post classification.

This module never imports the WhatsApp adapter, never reads ``secrets.json``,
never accesses the OS keyring, and never exposes raw SQL.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from filelock import FileLock, Timeout as FileLockTimeout

from .ai import POST_TRUNCATE_CHARS, REASON_MAX_CHARS
from .backup import create_pre_classify_backup
from .config import Config
from .db import Database, utc_now
from .paths import AppPaths

MIN_LIMIT = 1
MAX_LIMIT = 50
DEFAULT_LIMIT = 10
_MODEL_MAX_CHARS = 200
_ELIGIBLE_STATUSES = ("pending", "failed")


class BridgeError(RuntimeError):
    """Invalid input, stale filter version, or lock contention in the bridge."""


def _clamp_limit(limit: Any) -> int:
    if isinstance(limit, bool):
        raise BridgeError("limit must be an integer.")
    try:
        value = int(limit)
    except (TypeError, ValueError) as exc:
        raise BridgeError("limit must be an integer.") from exc
    return max(MIN_LIMIT, min(MAX_LIMIT, value))


def _normalize_exclude_hashes(exclude_hashes: Iterable[str] | None) -> set[str]:
    if exclude_hashes is None:
        return set()
    if isinstance(exclude_hashes, (str, bytes, dict)):
        raise BridgeError("exclude_hashes must be a list of strings.")
    try:
        items = list(exclude_hashes)
    except TypeError as exc:
        raise BridgeError("exclude_hashes must be a list of strings.") from exc
    result: set[str] = set()
    for item in items:
        if not isinstance(item, str):
            raise BridgeError("exclude_hashes must contain only strings.")
        cleaned = item.strip()
        if cleaned:
            result.add(cleaned)
    return result


def _validate_results(results: Any) -> list[tuple[str, bool, str]]:
    if not isinstance(results, list):
        raise BridgeError("results must be a list of classification objects.")
    validated: list[tuple[str, bool, str]] = []
    for index, item in enumerate(results):
        if not isinstance(item, dict):
            raise BridgeError(f"results[{index}] must be an object.")
        if "status" in item:
            raise BridgeError(
                f"results[{index}] must use boolean 'match' instead of 'status'; "
                "non-matching posts must never be marked as failed."
            )
        raw_hash = item.get("hash")
        if not isinstance(raw_hash, str) or not raw_hash.strip():
            raise BridgeError(f"results[{index}].hash must be a non-empty string.")
        match = item.get("match")
        if not isinstance(match, bool):
            raise BridgeError(
                f"results[{index}].match must be a boolean "
                "(true for matched, false for rejected; never 'failed')."
            )
        raw_reason = item.get("reason")
        if not isinstance(raw_reason, str) or not raw_reason.strip():
            raise BridgeError(f"results[{index}].reason must be a non-empty string.")
        validated.append(
            (raw_hash.strip(), match, raw_reason.strip()[:REASON_MAX_CHARS])
        )
    return validated


def _normalize_model(model: Any, default: str) -> str:
    if model is None:
        return default
    if not isinstance(model, str):
        raise BridgeError("model must be a string.")
    cleaned = model.strip()[:_MODEL_MAX_CHARS]
    return cleaned or default


def _queue_counts(connection: Any) -> tuple[int, int]:
    rows = connection.execute(
        "SELECT status, COUNT(*) AS amount FROM classifications "
        "WHERE status IN ('pending', 'failed') GROUP BY status"
    ).fetchall()
    by_status = {str(row["status"]): int(row["amount"]) for row in rows}
    return by_status.get("pending", 0), by_status.get("failed", 0)


class ClassificationBridge:
    """Stateful session helper tracking rolling backup and run boundary."""

    def __init__(self) -> None:
        self._backup_taken: bool = False
        self._active_run_id: int | None = None

    def reset(self) -> None:
        """Reset active run and rolling backup tracking for the next run."""
        self._backup_taken = False
        self._active_run_id = None

    def get_pending_posts(
        self,
        paths: AppPaths,
        config: Config,
        db: Database,
        *,
        limit: int = DEFAULT_LIMIT,
        include_failed: bool = False,
        exclude_hashes: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        return get_pending_posts(
            paths,
            config,
            db,
            limit=limit,
            include_failed=include_failed,
            exclude_hashes=exclude_hashes,
        )

    def apply_classifications(
        self,
        paths: AppPaths,
        config: Config,
        db: Database,
        *,
        filter_version: int,
        results: list[dict[str, Any]],
        model: str = "cli",
    ) -> dict[str, Any]:
        return apply_classifications(
            paths,
            config,
            db,
            filter_version=filter_version,
            results=results,
            model=model,
            bridge_state=self,
        )


def get_pending_posts(
    paths: AppPaths,
    config: Config,
    db: Database,
    *,
    limit: int = DEFAULT_LIMIT,
    include_failed: bool = False,
    exclude_hashes: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Return a bounded batch of pending (and optionally failed) posts."""
    del paths  # Intentionally unused: never read config/secrets/session files here.
    if not isinstance(include_failed, bool):
        raise BridgeError("include_failed must be a boolean.")
    clamped_limit = _clamp_limit(limit)
    excluded = _normalize_exclude_hashes(exclude_hashes)

    if include_failed:
        status_sql = "c.status IN ('pending', 'failed')"
    else:
        status_sql = "c.status = 'pending'"

    sql = (
        "SELECT p.hash, p.content, p.first_seen_at, c.status, c.attempts "
        "FROM classifications c "
        "JOIN posts p ON p.hash = c.post_hash "
        f"WHERE {status_sql} "
        "ORDER BY p.first_seen_at DESC, p.hash"
    )

    posts: list[dict[str, Any]] = []
    with db.connection() as connection:
        remaining_pending, remaining_failed = _queue_counts(connection)
        for row in connection.execute(sql):
            digest = str(row["hash"])
            if digest in excluded:
                continue
            posts.append(
                {
                    "hash": digest,
                    "content": str(row["content"])[:POST_TRUNCATE_CHARS],
                    "first_seen_at": int(row["first_seen_at"]),
                    "status": str(row["status"]),
                    "attempts": int(row["attempts"]),
                }
            )
            if len(posts) >= clamped_limit:
                break

    return {
        "filter_version": config.filter_version,
        "criteria": config.filter_ai_prompt,
        "remaining_pending": remaining_pending,
        "remaining_failed": remaining_failed,
        "posts": posts,
    }


def apply_classifications(
    paths: AppPaths,
    config: Config,
    db: Database,
    *,
    filter_version: int,
    results: list[dict[str, Any]],
    model: str = "cli",
    bridge_state: ClassificationBridge | None = None,
) -> dict[str, Any]:
    """Validate and atomically apply AI classifications under ``classify.lock``."""
    state = bridge_state if bridge_state is not None else ClassificationBridge()

    paths.locks.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(paths.lock("classify.lock")))
    try:
        lock.acquire(timeout=0)
    except FileLockTimeout as exc:
        raise BridgeError("Classification is already running.") from exc

    try:
        if isinstance(filter_version, bool) or not isinstance(filter_version, int):
            raise BridgeError("filter_version must be an integer.")
        if filter_version != config.filter_version:
            raise BridgeError(
                f"Stale filter_version {filter_version}; current filter_version is "
                f"{config.filter_version}. Re-fetch pending posts."
            )
        normalized_model = _normalize_model(model, default="cli")
        validated = _validate_results(results)

        skipped: list[dict[str, str]] = []
        applied = 0
        matched_count = 0
        rejected_count = 0

        backup_taken_now = False
        new_run_id = state._active_run_id

        # Check eligibility and write rolling backup before taking the write lock.
        if not state._backup_taken and validated:
            candidate_hashes = list(dict.fromkeys(digest for digest, _, _ in validated))
            with db.connection() as read_conn:
                placeholders = ",".join("?" for _ in candidate_hashes)
                has_eligible = (
                    read_conn.execute(
                        f"""
                        SELECT 1
                        FROM classifications c
                        JOIN posts p ON p.hash = c.post_hash
                        WHERE p.hash IN ({placeholders})
                          AND p.reviewed_at IS NULL
                          AND c.status IN ('pending', 'failed')
                        LIMIT 1
                        """,
                        candidate_hashes,
                    ).fetchone()
                    is not None
                )
            if has_eligible:
                create_pre_classify_backup(paths, db)
                backup_taken_now = True

        with db.transaction() as connection:
            eligible: list[tuple[str, str, str, int]] = []
            seen_hashes: set[str] = set()

            for digest, match, reason in validated:
                if digest in seen_hashes:
                    skipped.append(
                        {"hash": digest, "reason": "duplicate hash in batch"}
                    )
                    continue
                seen_hashes.add(digest)

                row = connection.execute(
                    """
                    SELECT c.status, c.attempts, p.reviewed_at
                    FROM classifications c
                    JOIN posts p ON p.hash = c.post_hash
                    WHERE p.hash = ?
                    """,
                    (digest,),
                ).fetchone()
                if row is None:
                    skipped.append({"hash": digest, "reason": "post not found"})
                    continue
                if row["reviewed_at"] is not None:
                    skipped.append(
                        {"hash": digest, "reason": "post is already reviewed"}
                    )
                    continue
                current_status = str(row["status"])
                if current_status not in _ELIGIBLE_STATUSES:
                    skipped.append(
                        {
                            "hash": digest,
                            "reason": f"post status is already '{current_status}'",
                        }
                    )
                    continue
                status = "matched" if match else "rejected"
                eligible.append((digest, status, reason, int(row["attempts"]) + 1))

            if eligible:
                now = utc_now()
                for digest, status, reason, next_attempts in eligible:
                    connection.execute(
                        """
                        UPDATE classifications
                        SET status = ?,
                            reason = ?,
                            mode = 'ai',
                            model = ?,
                            filter_version = ?,
                            error = NULL,
                            attempts = ?,
                            classified_at = ?
                        WHERE post_hash = ?
                        """,
                        (
                            status,
                            reason,
                            normalized_model,
                            config.filter_version,
                            next_attempts,
                            now,
                            digest,
                        ),
                    )
                    if status == "matched":
                        matched_count += 1
                    else:
                        rejected_count += 1
                applied = len(eligible)

                updated_run = False
                if state._active_run_id is not None:
                    cursor = connection.execute(
                        """
                        UPDATE classify_runs
                        SET finished_at = ?,
                            status = 'ok',
                            total = total + ?,
                            matched = matched + ?,
                            rejected = rejected + ?,
                            failed = failed + 0,
                            error = NULL
                        WHERE id = ?
                        """,
                        (now, applied, matched_count, rejected_count, state._active_run_id),
                    )
                    updated_run = cursor.rowcount > 0

                if not updated_run:
                    cursor = connection.execute(
                        """
                        INSERT INTO classify_runs(
                            started_at, finished_at, status, total, matched, rejected, failed, error
                        )
                        VALUES (?, ?, 'ok', ?, ?, ?, 0, NULL)
                        """,
                        (now, now, applied, matched_count, rejected_count),
                    )
                    new_run_id = int(cursor.lastrowid)

            remaining_pending, remaining_failed = _queue_counts(connection)

        if applied > 0:
            if backup_taken_now:
                state._backup_taken = True
            state._active_run_id = new_run_id
            if remaining_pending == 0:
                state.reset()

        return {
            "applied": applied,
            "skipped": skipped,
            "remaining_pending": remaining_pending,
            "remaining_failed": remaining_failed,
        }
    finally:
        if lock.is_locked:
            lock.release()
