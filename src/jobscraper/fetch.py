"""Fetch orchestration: WhatsApp pages in, Posts and a Fetch run out."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Callable

from filelock import FileLock, Timeout as FileLockTimeout

from .config import Config
from .db import Database
from .errors import FetchLocked, WhatsAppError
from .models import FetchResult
from .paths import AppPaths
from .whatsapp import WhatsAppSession

log = logging.getLogger(__name__)

PAGE_SIZE = 50
MAX_PAGES = 100
CHANNEL_DELAY_SECONDS = 2.0


def run_fetch(
    paths: AppPaths,
    config: Config,
    db: Database,
    *,
    session_factory: Callable[..., WhatsAppSession] = WhatsAppSession,
) -> FetchResult:
    fetch_lock = FileLock(str(paths.lock("fetch.lock")))
    try:
        fetch_lock.acquire(timeout=0)
    except FileLockTimeout:
        return FetchResult(skipped=True, message="A fetch is already running.")

    try:
        whatsapp_lock = FileLock(str(paths.lock("whatsapp.lock")))
        try:
            whatsapp_lock.acquire(timeout=0)
        except FileLockTimeout as exc:
            raise FetchLocked(
                "WhatsApp is busy with auth, channels, or another fetch."
            ) from exc
        try:
            return _fetch_whatsapp(paths, config, db, session_factory)
        finally:
            if whatsapp_lock.is_locked:
                whatsapp_lock.release()
    finally:
        if fetch_lock.is_locked:
            fetch_lock.release()


def _fetch_whatsapp(
    paths: AppPaths,
    config: Config,
    db: Database,
    session_factory: Callable[..., WhatsAppSession],
) -> FetchResult:
    channels = db.enabled_channels()
    result = FetchResult(channels_total=len(channels))
    run_id = db.start_fetch_run()
    if not channels:
        result.message = "No enabled Channels. Run `js channels` first."
        db.finish_fetch_run(
            run_id,
            status="ok",
            channels_total=0,
            channels_ok=0,
            channels_failed=0,
            new_posts=0,
            error=None,
        )
        return result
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

        status = "ok" if result.channels_failed == 0 else "error"
        db.finish_fetch_run(
            run_id,
            status=status,
            channels_total=result.channels_total,
            channels_ok=result.channels_ok,
            channels_failed=result.channels_failed,
            new_posts=result.new_posts,
            error="; ".join(result.errors)[:2000] if result.errors else None,
        )
        return result
    except BaseException as exc:
        db.finish_fetch_run(
            run_id,
            status="error",
            channels_total=result.channels_total,
            channels_ok=result.channels_ok,
            channels_failed=result.channels_failed,
            new_posts=result.new_posts,
            error=str(exc)[:2000],
        )
        raise
    finally:
        session.stop()


def _collect_pages(
    session: WhatsAppSession,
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
