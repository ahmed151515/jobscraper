"""Classification orchestration. This module never imports the WhatsApp adapter."""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable

from filelock import FileLock, Timeout as FileLockTimeout

from .ai import AIConfig, AIError, AIFatalError, ClassifierClient, create_ai_client
from .backup import create_pre_classify_backup
from .cli_runner import bind_cancel_event
from .config import Config, ConfigError, effective_keywords, get_api_key, validate_config
from .db import Database
from .filtering import match_keywords
from .models import ClassifyResult
from .paths import AppPaths

log = logging.getLogger(__name__)
_PROGRESS_EVERY = 10
CANCELLED_MESSAGE = "Cancelled by user"

ProgressCallback = Callable[[int, int, str, "ClassifyResult"], None]
EventCallback = Callable[[dict[str, Any]], None]


class _RunCancelled(Exception):
    pass


def _emit(
    on_event: EventCallback | None,
    phase: str,
    message: str,
    data: dict[str, Any] | None = None,
) -> None:
    if on_event is None:
        return
    on_event(
        {
            "kind": "classify",
            "phase": phase,
            "message": message,
            "data": dict(data) if data is not None else {},
        }
    )


def _is_cancelled(cancel_event: threading.Event | None) -> bool:
    return cancel_event is not None and cancel_event.is_set()


def run_classify(
    paths: AppPaths,
    config: Config,
    db: Database,
    *,
    ai_client_factory: Callable[[AIConfig], ClassifierClient] = create_ai_client,
    progress: ProgressCallback | None = None,
    on_event: EventCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> ClassifyResult:
    """Classify Pending and Failed Posts under the current Filter."""
    lock = FileLock(str(paths.lock("classify.lock")))
    try:
        lock.acquire(timeout=0)
    except FileLockTimeout:
        _emit(
            on_event,
            "error",
            "Classification is already running.",
            {"skipped": True, "reason": "locked"},
        )
        return ClassifyResult(skipped=True, message="Classification is already running.")

    try:
        validate_config(config, require_filter=True)
        posts = db.pending_posts()
        run_backend = config.ai_backend if config.filter_mode == "ai" else None
        run_model = config.ai_model if config.filter_mode == "ai" else None
        run_id = db.start_classify_run(backend=run_backend, model=run_model)
        result = ClassifyResult(total=len(posts))
        _emit(
            on_event,
            "start",
            f"Classifying {len(posts)} Posts ({config.filter_mode})...",
            {
                "mode": config.filter_mode,
                "total": len(posts),
                "backend": config.ai_backend if config.filter_mode == "ai" else "keywords",
                "model": config.ai_model if config.filter_mode == "ai" else None,
            },
        )
        if not posts:
            db.finish_classify_run(
                run_id, status="ok", total=0, matched=0, rejected=0, failed=0
            )
            result.message = "No Pending or Failed Posts."
            _emit(
                on_event,
                "done",
                result.message,
                {"total": 0, "matched": 0, "rejected": 0, "failed": 0, "status": "ok"},
            )
            return result
        if progress is not None:
            progress(0, len(posts), "", result)

        backup_done = False

        def ensure_backup() -> None:
            nonlocal backup_done
            if not backup_done:
                create_pre_classify_backup(paths, db)
                backup_done = True

        try:
            if _is_cancelled(cancel_event):
                raise _RunCancelled()
            if config.filter_mode == "keywords":
                _classify_keywords(
                    config,
                    db,
                    posts,
                    result,
                    progress,
                    ensure_backup,
                    on_event=on_event,
                    cancel_event=cancel_event,
                )
            else:
                _classify_ai(
                    paths,
                    config,
                    db,
                    posts,
                    result,
                    ai_client_factory,
                    progress,
                    ensure_backup,
                    on_event=on_event,
                    cancel_event=cancel_event,
                )
            db.finish_classify_run(
                run_id,
                status="ok",
                total=result.total,
                matched=result.matched,
                rejected=result.rejected,
                failed=result.failed,
            )
            result.message = (
                f"Classified {result.total}: {result.matched} matched, "
                f"{result.rejected} rejected, {result.failed} failed."
            )
            _emit(
                on_event,
                "done",
                result.message,
                {
                    "total": result.total,
                    "matched": result.matched,
                    "rejected": result.rejected,
                    "failed": result.failed,
                    "status": "ok",
                },
            )
            return result
        except _RunCancelled:
            db.finish_classify_run(
                run_id,
                status="error",
                total=result.total,
                matched=result.matched,
                rejected=result.rejected,
                failed=result.failed,
                error=CANCELLED_MESSAGE,
            )
            result.message = CANCELLED_MESSAGE
            _emit(
                on_event,
                "cancelled",
                CANCELLED_MESSAGE,
                {
                    "total": result.total,
                    "matched": result.matched,
                    "rejected": result.rejected,
                    "failed": result.failed,
                },
            )
            return result
        except BaseException as exc:
            db.finish_classify_run(
                run_id,
                status="error",
                total=result.total,
                matched=result.matched,
                rejected=result.rejected,
                failed=result.failed,
                error=str(exc)[:2000],
            )
            _emit(
                on_event,
                "error",
                str(exc),
                {"error": str(exc), "fatal": True},
            )
            raise
    finally:
        if lock.is_locked:
            lock.release()


def _classify_keywords(
    config: Config,
    db: Database,
    posts: list[dict],
    result: ClassifyResult,
    progress: ProgressCallback | None,
    ensure_backup: Callable[[], None],
    *,
    on_event: EventCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> None:
    keywords = effective_keywords(config)
    total = len(posts)
    for index, post in enumerate(posts, start=1):
        if _is_cancelled(cancel_event):
            raise _RunCancelled()
        matched, reason = match_keywords(str(post["content"]), keywords)
        status = "matched" if matched else "rejected"
        ensure_backup()
        db.update_classification(
            str(post["hash"]),
            status=status,
            reason=reason,
            mode="keywords",
            model=None,
            filter_version=config.filter_version,
            attempts=int(post.get("attempts", 0)) + 1,
        )
        if matched:
            result.matched += 1
        else:
            result.rejected += 1
        _emit(
            on_event,
            "post",
            f"{index}/{total}: {status}",
            {
                "index": index,
                "total": total,
                "hash": str(post["hash"]),
                "status": status,
                "reason": reason,
                "mode": "keywords",
            },
        )
        if progress is not None and (
            index % _PROGRESS_EVERY == 0 or index == total
        ):
            progress(index, total, "", result)


def _classify_ai(
    paths: AppPaths,
    config: Config,
    db: Database,
    posts: list[dict],
    result: ClassifyResult,
    ai_client_factory: Callable[[AIConfig], ClassifierClient],
    progress: ProgressCallback | None,
    ensure_backup: Callable[[], None],
    *,
    on_event: EventCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> None:
    ai_config = AIConfig(
        base_url=config.ai_base_url,
        model=config.ai_model,
        criteria=config.filter_ai_prompt,
        api_key=get_api_key(paths) if config.ai_backend == "api" else "",
        timeout=float(config.ai_timeout_seconds),
        backend=config.ai_backend,
        binary_path=config.ai_binary_path,
    )
    client = ai_client_factory(ai_config)
    total = len(posts)
    batch_size = config.ai_batch_size
    batches = (total + batch_size - 1) // batch_size

    with bind_cancel_event(cancel_event):
        for number, start in enumerate(range(0, total, batch_size), start=1):
            if _is_cancelled(cancel_event):
                raise _RunCancelled()
            batch = posts[start : start + batch_size]
            if progress is not None:
                progress(start, total, f"AI request {number}/{batches}", result)
            _emit(
                on_event,
                "batch",
                f"AI request {number}/{batches}",
                {
                    "batch": number,
                    "batches": batches,
                    "start": start,
                    "size": len(batch),
                    "total": total,
                    "status": "start",
                    "backend": config.ai_backend,
                    "model": config.ai_model,
                },
            )
            try:
                answers = client.classify_batch(batch)
            except AIFatalError as exc:
                if _is_cancelled(cancel_event):
                    raise _RunCancelled() from exc
                log.warning("Fatal AI error, aborting classify run: %s", exc)
                raise
            except AIError as exc:
                if _is_cancelled(cancel_event):
                    raise _RunCancelled() from exc
                log.warning("AI batch failed: %s", exc)
                ensure_backup()
                error_text = str(exc)[:1000]
                _emit(
                    on_event,
                    "error",
                    error_text,
                    {
                        "batch": number,
                        "batches": batches,
                        "size": len(batch),
                        "error": error_text,
                    },
                )
                for offset, post in enumerate(batch, start=1):
                    db.update_classification(
                        str(post["hash"]),
                        status="failed",
                        reason=None,
                        mode="ai",
                        model=config.ai_model,
                        ai_backend=config.ai_backend,
                        filter_version=config.filter_version,
                        error=error_text,
                        attempts=int(post.get("attempts", 0)) + 1,
                    )
                    result.failed += 1
                    _emit(
                        on_event,
                        "post",
                        f"{start + offset}/{total}: failed",
                        {
                            "index": start + offset,
                            "total": total,
                            "hash": str(post["hash"]),
                            "status": "failed",
                            "error": error_text,
                            "mode": "ai",
                            "backend": config.ai_backend,
                            "model": config.ai_model,
                        },
                    )
                _emit(
                    on_event,
                    "batch",
                    f"Batch {number}/{batches} failed",
                    {
                        "batch": number,
                        "batches": batches,
                        "size": len(batch),
                        "matched": 0,
                        "rejected": 0,
                        "failed": len(batch),
                        "status": "error",
                    },
                )
            else:
                if _is_cancelled(cancel_event):
                    raise _RunCancelled()
                ensure_backup()
                batch_matched = 0
                batch_rejected = 0
                for offset, (post, answer) in enumerate(zip(batch, answers), start=1):
                    status = "matched" if answer.match else "rejected"
                    db.update_classification(
                        str(post["hash"]),
                        status=status,
                        reason=answer.reason,
                        mode="ai",
                        model=config.ai_model,
                        ai_backend=config.ai_backend,
                        filter_version=config.filter_version,
                        attempts=int(post.get("attempts", 0)) + 1,
                    )
                    if answer.match:
                        result.matched += 1
                        batch_matched += 1
                    else:
                        result.rejected += 1
                        batch_rejected += 1
                    _emit(
                        on_event,
                        "post",
                        f"{start + offset}/{total}: {status}",
                        {
                            "index": start + offset,
                            "total": total,
                            "hash": str(post["hash"]),
                            "status": status,
                            "reason": answer.reason,
                            "mode": "ai",
                            "backend": config.ai_backend,
                            "model": config.ai_model,
                        },
                    )
                _emit(
                    on_event,
                    "batch",
                    f"Batch {number}/{batches} complete",
                    {
                        "batch": number,
                        "batches": batches,
                        "size": len(batch),
                        "matched": batch_matched,
                        "rejected": batch_rejected,
                        "failed": 0,
                        "status": "done",
                    },
                )
            if progress is not None:
                progress(start + len(batch), total, "", result)
