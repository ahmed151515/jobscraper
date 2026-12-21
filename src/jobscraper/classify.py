"""Classification orchestration. This module never imports the WhatsApp adapter."""

from __future__ import annotations

import logging
from typing import Callable

from filelock import FileLock, Timeout as FileLockTimeout

from .ai import AIConfig, AIError, AIFatalError, ClassifierClient, create_ai_client
from .backup import create_pre_classify_backup
from .config import Config, ConfigError, effective_keywords, get_api_key, validate_config
from .db import Database
from .filtering import match_keywords
from .models import ClassifyResult
from .paths import AppPaths

log = logging.getLogger(__name__)
_PROGRESS_EVERY = 10

ProgressCallback = Callable[[int, int, str, "ClassifyResult"], None]


def run_classify(
    paths: AppPaths,
    config: Config,
    db: Database,
    *,
    ai_client_factory: Callable[[AIConfig], ClassifierClient] = create_ai_client,
    progress: ProgressCallback | None = None,
) -> ClassifyResult:
    """Classify Pending and Failed Posts under the current Filter."""
    lock = FileLock(str(paths.lock("classify.lock")))
    try:
        lock.acquire(timeout=0)
    except FileLockTimeout:
        return ClassifyResult(skipped=True, message="Classification is already running.")

    try:
        validate_config(config, require_filter=True)
        posts = db.pending_posts()
        run_id = db.start_classify_run()
        result = ClassifyResult(total=len(posts))
        if not posts:
            db.finish_classify_run(
                run_id, status="ok", total=0, matched=0, rejected=0, failed=0
            )
            result.message = "No Pending or Failed Posts."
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
            if config.filter_mode == "keywords":
                _classify_keywords(config, db, posts, result, progress, ensure_backup)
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
) -> None:
    keywords = effective_keywords(config)
    total = len(posts)
    for index, post in enumerate(posts, start=1):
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

    for number, start in enumerate(range(0, total, batch_size), start=1):
        batch = posts[start : start + batch_size]
        if progress is not None:
            progress(start, total, f"AI request {number}/{batches}", result)
        try:
            answers = client.classify_batch(batch)
        except AIFatalError as exc:
            log.warning("Fatal AI error, aborting classify run: %s", exc)
            raise
        except AIError as exc:
            log.warning("AI batch failed: %s", exc)
            ensure_backup()
            for post in batch:
                db.update_classification(
                    str(post["hash"]),
                    status="failed",
                    reason=None,
                    mode="ai",
                    model=config.ai_model,
                    filter_version=config.filter_version,
                    error=str(exc)[:1000],
                    attempts=int(post.get("attempts", 0)) + 1,
                )
                result.failed += 1
        else:
            ensure_backup()
            for post, answer in zip(batch, answers):
                status = "matched" if answer.match else "rejected"
                db.update_classification(
                    str(post["hash"]),
                    status=status,
                    reason=answer.reason,
                    mode="ai",
                    model=config.ai_model,
                    filter_version=config.filter_version,
                    attempts=int(post.get("attempts", 0)) + 1,
                )
                if answer.match:
                    result.matched += 1
                else:
                    result.rejected += 1
        if progress is not None:
            progress(start + len(batch), total, "", result)
