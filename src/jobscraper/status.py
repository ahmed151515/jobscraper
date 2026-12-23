"""Human-readable `js status` output."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from filelock import FileLock, Timeout as FileLockTimeout

from .ai import resolve_backend_binary
from .config import (
    AI_BACKENDS,
    EXTERNAL_SOURCES,
    Config,
    effective_keywords,
    legacy_secrets_warning,
)
from .db import Database
from .paths import AppPaths

LOCK_NAMES: tuple[str, ...] = ("fetch.lock", "classify.lock", "whatsapp.lock")


def is_lock_held(path: Path) -> bool:
    """Return True if ``path`` is currently held by another lock holder.

    Non-blocking and never creates a lock file when ``path`` does not exist.
    """
    if not path.exists():
        return False
    lock = FileLock(str(path))
    try:
        lock.acquire(timeout=0)
    except FileLockTimeout:
        return True
    except OSError:
        return True
    else:
        lock.release()
        return False


def active_locks(paths: AppPaths) -> dict[str, bool]:
    """Return held status for ``fetch.lock``, ``classify.lock``, and ``whatsapp.lock``."""
    return {name: is_lock_held(paths.lock(name)) for name in LOCK_NAMES}


def read_log_tail(
    path: Path,
    lines: int = 200,
    max_bytes: int = 262_144,
) -> str:
    """Return up to the last ``lines`` lines of ``path`` using bounded memory."""
    if lines <= 0 or max_bytes <= 0 or not path.is_file():
        return ""
    try:
        with path.open("rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            offset = max(0, size - max_bytes)
            handle.seek(offset)
            raw = handle.read(max_bytes)
    except FileNotFoundError:
        return ""
    text = raw.decode("utf-8", errors="replace")
    if offset > 0:
        newline_index = text.find("\n")
        if newline_index != -1:
            text = text[newline_index + 1 :]
    split_lines = text.splitlines()
    return "\n".join(split_lines[-lines:])


def _when(value: int | None) -> str:
    if not value:
        return "never"
    return datetime.fromtimestamp(int(value)).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def render_status(
    paths: AppPaths,
    config: Config,
    db: Database,
    *,
    schedule: str | None = None,
) -> str:
    data = db.status_data()
    counts = data.counts
    lines = [
        f"Data directory: {paths.root}",
        f"Config: {paths.config}",
        f"Filter: {config.filter_mode} (version {config.filter_version})",
    ]
    if config.filter_mode == "keywords":
        keywords = effective_keywords(config)
        lines.append(
            "Keywords: " + (", ".join(keywords) if keywords else "(not configured)")
        )
    else:
        prompt = config.filter_ai_prompt.strip()
        lines.append(
            "AI prompt: " + (prompt if prompt else "(not configured)")
        )

    isolation = AI_BACKENDS.get(config.ai_backend, "unknown")
    lines.append(f"AI backend: {config.ai_backend} ({isolation})")
    if config.ai_backend == "api":
        lines.append(
            f"AI: {config.ai_base_url or '(not configured)'} / "
            f"{config.ai_model or '(not configured)'}"
        )
    else:
        lines.append(f"AI model: {config.ai_model or '(default)'}")
        binary = resolve_backend_binary(config.ai_backend, config.ai_binary_path)
        if binary is not None:
            lines.append(f"AI binary: found ({binary})")
        else:
            lines.append("AI binary: missing")
    lines.extend(
        [
            f"Classify when: {config.classify_when}",
            f"Schedule interval: {config.fetch_interval_minutes} minutes",
        ]
    )
    if schedule:
        lines.extend(["", schedule])
    lines.extend(
        [
            "",
            f"Pending: {counts.pending}",
            f"Unreviewed: {counts.unreviewed}",
            f"Rejected: {counts.rejected}",
            f"Failed: {counts.failed}",
            f"Reviewed: {counts.reviewed}",
        ]
    )

    if counts.pending:
        lines.append(
            f"Warning: {counts.pending} Posts are waiting for classification. "
            "Run `js classify`."
        )

    legacy_warning = legacy_secrets_warning(paths)
    if legacy_warning:
        lines.append(legacy_warning)

    failed = db.failed_errors()
    if failed:
        lines.append("")
        lines.append("Failed classifications:")
        for item in failed:
            preview = " ".join(str(item["content"]).split())[:100]
            lines.append(
                f"  - {preview} (attempts {item['attempts']}): {item['error']}"
            )

    fetch = data.last_fetch
    if fetch:
        lines.extend(
            [
                "",
                f"Last fetch: {_when(fetch.get('started_at'))} "
                f"({fetch.get('status')})",
                f"  Channels: {fetch.get('channels_ok', 0)} ok, "
                f"{fetch.get('channels_failed', 0)} failed; "
                f"{fetch.get('new_posts', 0)} new Posts",
            ]
        )
        if fetch.get("sources_total", 0):
            lines.append(
                f"  Fetch sources: {fetch.get('sources_ok', 0)} ok, "
                f"{fetch.get('sources_failed', 0)} failed"
            )
        if fetch.get("error"):
            lines.append(f"  Error: {fetch['error']}")
    else:
        lines.extend(["", "Last fetch: never"])

    classify = data.last_classify
    if classify:
        lines.extend(
            [
                f"Last classify: {_when(classify.get('started_at'))} "
                f"({classify.get('status')})",
                f"  {classify.get('total', 0)} total, "
                f"{classify.get('matched', 0)} matched, "
                f"{classify.get('rejected', 0)} rejected, "
                f"{classify.get('failed', 0)} failed",
            ]
        )
        if classify.get("error"):
            lines.append(f"  Error: {classify['error']}")
    else:
        lines.append("Last classify: never")

    if data.channels:
        channel_counts = db.channel_post_counts()
        lines.extend(["", "Channels:"])
        for channel in data.channels:
            state = "enabled" if channel["enabled"] else "disabled"
            count = channel_counts.get(str(channel["jid"]), 0)
            posts_label = "post" if count == 1 else "posts"
            line = (
                f"  [{'x' if channel['enabled'] else ' '}] {channel['name']} "
                f"({channel['jid']}) {state}; "
                f"last server id {channel['last_server_id']}; "
                f"fetched {_when(channel['last_fetched_at'])}; "
                f"{count} {posts_label}"
            )
            if channel.get("last_error"):
                line += f"; error: {channel['last_error']}"
            lines.append(line)
    else:
        lines.extend(["", "Channels: none. Run `js channels`."])

    # ADR-0007: config.json is authoritative for external Source `enabled`
    # state; `sources.enabled` in schema v2 is non-authoritative metadata.
    source_counts = db.source_post_counts()
    db_sources = {str(row["source_key"]): row for row in db.list_sources()}
    source_entries: list[tuple[str, str, bool, dict | None]] = [
        (
            "wuzzuf",
            EXTERNAL_SOURCES["wuzzuf"],
            bool(config.wuzzuf.enabled),
            db_sources.pop("wuzzuf", None),
        )
    ]
    for key in sorted(db_sources):
        row = db_sources[key]
        source_entries.append((key, str(row["name"]), bool(row["enabled"]), row))
    lines.extend(["", "External Sources:"])
    for key, name, enabled, row in source_entries:
        state = "enabled" if enabled else "disabled"
        last_fetched = _when(row.get("last_fetched_at") if row else None)
        count = source_counts.get(key, 0)
        posts_label = "post" if count == 1 else "posts"
        line = (
            f"  [{'x' if enabled else ' '}] {name} ({key}) {state}; "
            f"fetched {last_fetched}; {count} {posts_label}"
        )
        if row and row.get("last_error"):
            line += f"; error: {row['last_error']}"
        lines.append(line)

    return "\n".join(lines)
