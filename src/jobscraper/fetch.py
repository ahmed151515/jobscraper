"""Fetch orchestration: WhatsApp Channels and external Sources into Posts."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable

from filelock import FileLock, Timeout as FileLockTimeout

from .config import Config, WuzzufSourceConfig
from .db import Database, utc_now
from .errors import FetchLocked, SourceError, WhatsAppError
from .models import FetchResult
from .paths import AppPaths

log = logging.getLogger(__name__)

PAGE_SIZE = 50
MAX_PAGES = 100
CHANNEL_DELAY_SECONDS = 2.0
VALID_SOURCES = ("whatsapp", "wuzzuf")

WuzzufRunner = Callable[[Database, WuzzufSourceConfig], Any]


def _normalize_source_filter(source: str | None) -> str | None:
    if source is None:
        return None
    normalized = source.strip().lower()
    if normalized not in VALID_SOURCES:
        supported = ", ".join(VALID_SOURCES)
        raise ValueError(
            f"Unknown source `{source}`; expected one of: {supported}"
        )
    return normalized


def _default_wuzzuf_runner(database: Database, wuzzuf_cfg: WuzzufSourceConfig) -> Any:
    from .wuzzuf import fetch_wuzzuf

    return fetch_wuzzuf(database, wuzzuf_cfg)


def _default_session_factory(*args: Any, **kwargs: Any) -> Any:
    from .whatsapp import WhatsAppSession

    return WhatsAppSession(*args, **kwargs)


def run_fetch(
    paths: AppPaths,
    config: Config,
    db: Database,
    *,
    source: str | None = None,
    session_factory: Callable[..., Any] | None = None,
    wuzzuf_runner: WuzzufRunner | None = None,
) -> FetchResult:
    selected = _normalize_source_filter(source)
    fetch_lock = FileLock(str(paths.lock("fetch.lock")))
    try:
        fetch_lock.acquire(timeout=0)
    except FileLockTimeout:
        return FetchResult(skipped=True, message="A fetch is already running.")

    try:
        return _run_sources(
            paths,
            config,
            db,
            selected=selected,
            session_factory=session_factory,
            wuzzuf_runner=wuzzuf_runner,
        )
    finally:
        if fetch_lock.is_locked:
            fetch_lock.release()


def _run_sources(
    paths: AppPaths,
    config: Config,
    db: Database,
    *,
    selected: str | None,
    session_factory: Callable[..., Any] | None,
    wuzzuf_runner: WuzzufRunner | None,
) -> FetchResult:
    run_whatsapp = selected in (None, "whatsapp")
    run_wuzzuf = selected == "wuzzuf" or (
        selected is None and config.wuzzuf.enabled
    )

    channels = db.enabled_channels() if run_whatsapp else []
    result = FetchResult(channels_total=len(channels))
    run_id = db.start_fetch_run()
    messages: list[str] = []

    try:
        # WhatsApp phase: skip neonize & whatsapp.lock entirely unless WhatsApp
        # is selected AND has at least one enabled Channel.
        if run_whatsapp and not channels and not run_wuzzuf:
            messages.append("No enabled Channels. Run `js channels` first.")
        if run_whatsapp and channels:
            result.sources_total += 1
            wa_new_before = result.new_posts
            whatsapp_lock = FileLock(str(paths.lock("whatsapp.lock")))
            try:
                whatsapp_lock.acquire(timeout=0)
            except FileLockTimeout as exc:
                busy = FetchLocked(
                    "WhatsApp is busy with auth, channels, or another fetch."
                )
                if not run_wuzzuf:
                    raise busy from exc
                message = str(busy)[:1000]
                for channel in channels:
                    db.set_channel_error(str(channel["jid"]), message)
                result.sources_failed += 1
                result.errors.append(f"whatsapp: {message}")
                result.sources["whatsapp"] = {
                    "new": 0,
                    "error": message,
                    "ok": False,
                }
            else:
                try:
                    wa_message = _fetch_whatsapp_under_lock(
                        paths,
                        config,
                        db,
                        channels,
                        result,
                        session_factory or _default_session_factory,
                    )
                    if wa_message:
                        messages.append(wa_message)
                except KeyboardInterrupt:
                    raise
                except Exception as exc:
                    if not run_wuzzuf:
                        raise
                    message = str(exc)[:1000]
                    log.warning("WhatsApp Source failed: %s", exc)
                    for channel in channels:
                        db.set_channel_error(str(channel["jid"]), message)
                    result.sources_failed += 1
                    result.errors.append(f"whatsapp: {message}")
                    result.sources["whatsapp"] = {
                        "new": result.new_posts - wa_new_before,
                        "error": message,
                        "ok": False,
                    }
                finally:
                    if whatsapp_lock.is_locked:
                        whatsapp_lock.release()
            if "whatsapp" not in result.sources:
                wa_new = result.new_posts - wa_new_before
                if result.channels_ok > 0 or result.channels_failed == 0:
                    result.sources_ok += 1
                    result.sources["whatsapp"] = {
                        "new": wa_new,
                        "channels_total": result.channels_total,
                        "channels_ok": result.channels_ok,
                        "channels_failed": result.channels_failed,
                        "ok": True,
                    }
                else:
                    result.sources_failed += 1
                    result.sources["whatsapp"] = {
                        "new": wa_new,
                        "channels_total": result.channels_total,
                        "channels_ok": result.channels_ok,
                        "channels_failed": result.channels_failed,
                        "ok": False,
                    }

        # Wuzzuf phase: plain HTTP, never acquires whatsapp.lock.
        if run_wuzzuf:
            result.sources_total += 1
            db.upsert_source(
                "wuzzuf",
                name="Wuzzuf",
                kind="wuzzuf",
                enabled=config.wuzzuf.enabled,
            )
            before_source = db.get_source("wuzzuf")
            before_fetched = (
                before_source.get("last_fetched_at") if before_source else None
            )
            runner = wuzzuf_runner or _default_wuzzuf_runner
            try:
                summary = runner(db, config.wuzzuf)
            except KeyboardInterrupt:
                raise
            except (SourceError, Exception) as exc:
                message = str(exc)[:1000]
                log.warning("Wuzzuf Source failed: %s", exc)
                db.upsert_source(
                    "wuzzuf",
                    name="Wuzzuf",
                    kind="wuzzuf",
                    enabled=config.wuzzuf.enabled,
                )
                db.update_source_state("wuzzuf", last_error=message)
                result.sources_failed += 1
                result.errors.append(f"wuzzuf: {message}")
                result.sources["wuzzuf"] = {
                    "new": 0,
                    "skipped_seen": 0,
                    "fetched": 0,
                    "error": message,
                    "ok": False,
                }
            else:
                after_source = db.get_source("wuzzuf")
                if (
                    after_source is None
                    or after_source.get("last_fetched_at") == before_fetched
                    or after_source.get("last_error") is not None
                ):
                    db.update_source_state(
                        "wuzzuf",
                        last_fetched_at=utc_now(),
                        last_error=None,
                    )
                new_count = int(getattr(summary, "new_posts", 0))
                skipped_seen = int(getattr(summary, "skipped_seen", 0))
                fetched_count = int(getattr(summary, "fetched", 0))
                result.new_posts += new_count
                result.sources_ok += 1
                entry = (
                    summary.as_dict()
                    if hasattr(summary, "as_dict")
                    else {
                        "new": new_count,
                        "skipped_seen": skipped_seen,
                        "fetched": fetched_count,
                    }
                )
                if "filtered_out" not in entry:
                    filtered_out = entry.get("filtered")
                    if filtered_out is None and hasattr(summary, "filtered_out"):
                        filtered_out = getattr(summary, "filtered_out")
                    if filtered_out is None and hasattr(summary, "filtered"):
                        filtered_out = getattr(summary, "filtered")
                    if filtered_out is not None:
                        entry["filtered_out"] = int(filtered_out)
                entry["ok"] = True
                result.sources["wuzzuf"] = entry

        if messages:
            result.message = " ".join(messages)

        sources_json = (
            json.dumps(result.sources, ensure_ascii=False, sort_keys=True)
            if result.sources
            else None
        )
        if result.sources_ok > 0:
            status = "ok"
        elif result.sources_failed > 0 or result.channels_failed > 0:
            status = "error"
        else:
            status = "ok"

        db.finish_fetch_run(
            run_id,
            status=status,
            channels_total=result.channels_total,
            channels_ok=result.channels_ok,
            channels_failed=result.channels_failed,
            new_posts=result.new_posts,
            error="; ".join(result.errors)[:2000] if result.errors else None,
            sources_total=result.sources_total,
            sources_ok=result.sources_ok,
            sources_failed=result.sources_failed,
            sources_json=sources_json,
        )
        return result
    except BaseException as exc:
        sources_json = (
            json.dumps(result.sources, ensure_ascii=False, sort_keys=True)
            if result.sources
            else None
        )
        db.finish_fetch_run(
            run_id,
            status="error",
            channels_total=result.channels_total,
            channels_ok=result.channels_ok,
            channels_failed=result.channels_failed,
            new_posts=result.new_posts,
            error=str(exc)[:2000],
            sources_total=result.sources_total,
            sources_ok=result.sources_ok,
            sources_failed=result.sources_failed,
            sources_json=sources_json,
        )
        raise


def _fetch_whatsapp_under_lock(
    paths: AppPaths,
    config: Config,
    db: Database,
    channels: list[dict[str, Any]],
    result: FetchResult,
    session_factory: Callable[..., Any],
) -> str:
    if not channels:
        return "No enabled Channels. Run `js channels` first."

    session = session_factory(
        paths.session_db,
        allow_qr=False,
        timeout=30.0,
    )
    try:
        session.start()
        for index, channel in enumerate(channels):
            jid = str(channel["jid"])
            name = str(channel["name"])
            cursor = int(channel.get("last_server_id", 0) or 0)
            try:
                max_server_id = cursor
                page_saved = False
                new_for_channel = 0

                def persist_page(page: list) -> None:
                    nonlocal max_server_id, page_saved, new_for_channel
                    count = db.save_page(jid, page, advance_cursor=False)
                    result.new_posts += count
                    new_for_channel += count
                    page_saved = True
                    if page:
                        max_server_id = max(
                            max_server_id,
                            max(int(item.server_id) for item in page),
                        )

                items = _collect_pages(
                    session, jid, cursor, on_page=persist_page
                )
                if not page_saved:
                    db.save_page(jid, [], advance_cursor=False)
                db.finish_channel_fetch(jid, max_server_id)
                result.channels_ok += 1
                print(
                    f"[{index + 1}/{len(channels)}] {name}: "
                    f"{new_for_channel} new, {len(items)} fetched"
                )
                if index + 1 < len(channels):
                    time.sleep(CHANNEL_DELAY_SECONDS)
            except KeyboardInterrupt:
                raise
            except WhatsAppError as exc:
                if session.fatal.is_set() or not session.is_connected:
                    raise
                message = str(exc)[:1000]
                log.warning("Channel %s failed: %s", jid, exc)
                db.set_channel_error(jid, message)
                result.channels_failed += 1
                result.errors.append(f"{name}: {message}")
            except Exception as exc:
                if session.fatal.is_set() or not session.is_connected:
                    raise WhatsAppError(
                        "WhatsApp disconnected while fetching"
                    ) from exc
                message = str(exc)[:1000]
                log.warning("Channel %s failed: %s", jid, exc)
                db.set_channel_error(jid, message)
                result.channels_failed += 1
                result.errors.append(f"{name}: {message}")
        return ""
    finally:
        session.stop()


def _collect_pages(
    session: Any,
    channel_jid: str,
    cursor: int,
    *,
    on_page: Callable[[list], None] | None = None,
) -> list:
    """Collect pages, optionally persisting each page as it arrives.

    The first fetch stores only the latest page. Later fetches page backwards
    until the stored cursor is reached. ``on_page`` runs before the next page is
    fetched, so a later page error cannot discard an earlier saved page. The
    caller advances the cursor only after every page is stored.
    """
    collected = []
    before = 0
    pages = 0
    while pages < MAX_PAGES:
        items = session.fetch_page(channel_jid, PAGE_SIZE, before)
        pages += 1
        if not items:
            break
        collected.extend(items)
        if on_page is not None:
            on_page(items)
        minimum = min(int(item.server_id) for item in items)
        if cursor == 0:
            # Initial backfill is intentionally one page.
            break
        if len(items) < PAGE_SIZE or minimum <= cursor:
            break
        before = minimum

    if pages >= MAX_PAGES and cursor > 0:
        minimum = min(int(item.server_id) for item in collected) if collected else cursor
        if minimum > cursor:
            raise WhatsAppError(
                f"more than {MAX_PAGES * PAGE_SIZE} new Posts; "
                "cursor not advanced, retry later"
            )
    return collected
