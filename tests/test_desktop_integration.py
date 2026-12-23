"""Integration smoke tests for all 5 Wave 3 views mounted in DesktopMainWindow."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from jobscraper.config import load_config  # noqa: E402
from jobscraper.desktop.app import bootstrap_context  # noqa: E402
from jobscraper.desktop.i18n import TRANSLATIONS  # noqa: E402
from jobscraper.desktop.window import DesktopMainWindow  # noqa: E402
from jobscraper.models import ClassifyResult, FetchResult  # noqa: E402
from jobscraper.scheduler import ScheduleStatus  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    app.setStyle("Fusion")
    return app


def _wait_until(qapp, predicate, timeout: float = 4.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()
    assert predicate(), "timed out waiting for async condition"


def _make_fake_scheduler_ops(*, path_mismatch: bool = False, old_dir: str = "C:/old/.jobscraper"):
    return {
        "get_status": lambda _paths, cfg: ScheduleStatus(
            installed=path_mismatch,
            platform="test",
            data_dir_path=old_dir if path_mismatch else str(_paths.root),
            installed_interval_minutes=cfg.fetch_interval_minutes if path_mismatch else None,
            config_interval_minutes=cfg.fetch_interval_minutes,
            path_mismatch=path_mismatch,
        ),
        "install": lambda _p, _c: "installed",
        "remove": lambda _p: "removed",
        "print_plan": lambda _p, _c: "plan",
    }


def _seed_matched_posts(ctx) -> list[str]:
    hashes = []
    for idx, title in enumerate(("Python Backend Engineer", "FastAPI Developer"), start=1):
        post_hash = f"hash_{idx}"
        now = int(time.time()) + idx
        with ctx.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO posts (hash, content, title, first_seen_at, url)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    post_hash,
                    f"Job post {idx}: {title} remote",
                    title,
                    now,
                    f"https://wuzzuf.net/jobs/p/{idx}",
                ),
            )
            conn.execute(
                """
                INSERT INTO classifications (post_hash, status, reason, classified_at, filter_version)
                VALUES (?, 'matched', 'Matches Python', ?, 1)
                """,
                (post_hash, now),
            )
        hashes.append(post_hash)
    return hashes


def test_mount_all_views_navigation_and_docked_filters(qapp, tmp_path):
    ctx = bootstrap_context(tmp_path / ".jobscraper")
    ctx.config.filter_mode = "keywords"
    ctx.config.keywords = ["python"]
    ctx.save_config()
    _seed_matched_posts(ctx)

    win = DesktopMainWindow(ctx, poll_locks=False)
    win.mount_default_views(scheduler_ops=_make_fake_scheduler_ops(path_mismatch=True))
    win.resize(1180, 720)
    win.show()
    _wait_until(qapp, lambda: not win.runner.is_running())

    # Docked Workspace filter combos visible on Workspace, hidden on other screens.
    assert win.workspace_view is not None
    assert win.sources_view is not None
    assert win.agents_view is not None
    assert win.runs_view is not None
    assert win.settings_view is not None
    assert win.workspace_view.source_filter_combo.isVisible() is True
    assert win.workspace_view.work_mode_filter_combo.isVisible() is True

    # Schedule path_mismatch banner appears and Repair jumps to Sources → Schedule tab.
    assert win.schedule_warn_wrap.isVisible() is True
    win.schedule_repair_btn.click()
    qapp.processEvents()
    assert win.current_screen() == "sources"
    assert win.sources_view.current_tab() == "schedule"
    assert win.workspace_view.source_filter_combo.isVisible() is False

    # Cycle all 3 Sources tabs and all 5 screens cleanly.
    for tab in ("whatsapp", "wuzzuf", "schedule"):
        win.sources_view.show_tab(tab)
        qapp.processEvents()
        assert win.sources_view.current_tab() == tab

    for key in ("agents", "runs", "settings", "workspace"):
        win.show_screen(key)
        qapp.processEvents()
        assert win.current_screen() == key
        expected_filters = key == "workspace"
        assert win.workspace_view.source_filter_combo.isVisible() is expected_filters
        assert win.workspace_view.work_mode_filter_combo.isVisible() is expected_filters

    # Minimum 640x360 resize with all 5 views mounted.
    win.resize(640, 360)
    qapp.processEvents()
    assert win.width() == 640
    assert win.height() == 360
    assert win.sidebar.isVisible() is False
    assert win.workspace_view.splitter.orientation() == Qt.Orientation.Vertical

    # Shortcuts are registered with WindowShortcut context.
    for sc in (
        win._shortcut_search,
        win._shortcut_f11,
        win._shortcut_next,
        win._shortcut_prev,
        win._shortcut_applied,
        win._shortcut_dismiss,
        win._shortcut_undo,
    ):
        assert sc.context() == Qt.ShortcutContext.WindowShortcut

    # Keyboard helpers advance selection & mark applied when on workspace.
    win.workspace_view.list_widget.setFocus()
    qapp.processEvents()
    assert win.workspace_view.list_widget.currentRow() == 0
    win._ws_shortcut("select_next")
    qapp.processEvents()
    assert win.workspace_view.list_widget.currentRow() == 1
    win._ws_shortcut("select_prev")
    qapp.processEvents()
    assert win.workspace_view.list_widget.currentRow() == 0
    win._ws_shortcut("mark_applied")
    qapp.processEvents()
    assert win.refresh_counts().applied == 1

    assert win.close() is True


def test_live_rtl_retranslate_and_theme_switch_all_views(qapp, tmp_path):
    ctx = bootstrap_context(tmp_path / ".jobscraper")
    win = DesktopMainWindow(ctx, poll_locks=False)
    win.mount_default_views(scheduler_ops=_make_fake_scheduler_ops())
    win.resize(1180, 720)
    win.show()
    _wait_until(qapp, lambda: not win.runner.is_running())

    # Switch to Arabic + Light theme live across all 5 mounted views.
    win.apply_preferences(theme="light", language="ar", persist=True)
    _wait_until(qapp, lambda: not win.runner.is_running())

    assert win.layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert win.tokens["name"] == "light"
    assert win.workspace_view._tokens["name"] == "light"
    assert win.sources_view.layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert win.sources_view.tabs.tabText(0) == TRANSLATIONS["ar"]["tab_whatsapp"]
    assert win.sources_view.tabs.tabText(1) == TRANSLATIONS["ar"]["tab_wuzzuf"]
    assert win.sources_view.tabs.tabText(2) == TRANSLATIONS["ar"]["tab_schedule"]
    assert win.agents_view.layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert win.runs_view.layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert win.runs_view.heading_lbl.text() == TRANSLATIONS["ar"]["runs_heading"]
    assert win.settings_view.layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert win.settings_view.heading_lbl.text() == TRANSLATIONS["ar"]["st_heading"]

    # Switch back to Dark + English.
    win.apply_preferences(theme="dark", language="en", persist=False)
    _wait_until(qapp, lambda: not win.runner.is_running())
    assert win.layoutDirection() == Qt.LayoutDirection.LeftToRight
    assert win.tokens["name"] == "dark"
    assert win.runs_view.heading_lbl.text() == TRANSLATIONS["en"]["runs_heading"]
    assert win.settings_view.heading_lbl.text() == TRANSLATIONS["en"]["st_heading"]
    assert win.sources_view.tabs.tabText(0) == TRANSLATIONS["en"]["tab_whatsapp"]

    assert win.close() is True


def test_fetch_and_classify_workers_stream_and_cancel(qapp, tmp_path, monkeypatch):
    ctx = bootstrap_context(tmp_path / ".jobscraper")
    win = DesktopMainWindow(ctx, poll_locks=False)
    win.mount_default_views(scheduler_ops=_make_fake_scheduler_ops())
    win.show()
    _wait_until(qapp, lambda: not win.runner.is_running())

    # 1. Fetch worker streams events into RunsConsoleView and updates counts.
    thread_db_paths: list[Path] = []

    def fake_fetch(_paths, _cfg, db, *, on_event=None, cancel_event=None):
        thread_db_paths.append(db.path)
        assert on_event is not None
        on_event({"kind": "fetch", "phase": "start", "message": "Fetching fake posts"})
        now = int(time.time())
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO posts (hash, content, title, first_seen_at) VALUES (?, ?, ?, ?)",
                ("fetched_1", "Hello remote Python job", "Python Dev", now),
            )
            conn.execute(
                "INSERT INTO classifications (post_hash, status, filter_version) VALUES (?, 'pending', 1)",
                ("fetched_1",),
            )
        on_event({"kind": "fetch", "phase": "done", "message": "Fetch complete"})
        return FetchResult(new_posts=1, sources_total=1, sources_ok=1)

    monkeypatch.setattr("jobscraper.fetch.run_fetch", fake_fetch)

    win.btn_fetch.click()
    _wait_until(qapp, lambda: not win.is_run_active() and not win.runner.is_running())

    assert thread_db_paths == [ctx.paths.data_db]
    assert win.btn_fetch.isEnabled() is True
    assert win.btn_classify.isEnabled() is True
    assert win.refresh_counts().pending == 1
    console_text = win.runs_view.console_edit.toPlainText()
    assert "Fetching fake posts" in console_text
    assert "Fetch complete" in console_text

    # 2. Classify worker honours stopRequested cooperative cancellation.
    started = threading.Event()
    cancelled_seen = threading.Event()

    def fake_classify(_paths, _cfg, _db, *, on_event=None, cancel_event=None):
        if on_event is not None:
            on_event({"kind": "classify", "phase": "start", "message": "Classifying batch"})
        started.set()
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if cancel_event is not None and cancel_event.is_set():
                cancelled_seen.set()
                return ClassifyResult(skipped=True, message="cancelled")
            time.sleep(0.01)
        return ClassifyResult(total=1, matched=1)

    monkeypatch.setattr("jobscraper.classify.run_classify", fake_classify)

    win.btn_classify.click()
    assert started.wait(timeout=2.0)
    qapp.processEvents()
    assert win.is_run_active() is True
    assert win.runs_view.stop_btn.isEnabled() is True
    assert win.btn_fetch.isEnabled() is False
    assert win.btn_classify.isEnabled() is False

    win.runs_view.stop_btn.click()
    assert cancelled_seen.wait(timeout=2.0)
    _wait_until(qapp, lambda: not win.is_run_active() and not win.runner.is_running())

    assert win.runs_view.stop_btn.isEnabled() is False
    assert win.btn_fetch.isEnabled() is True
    assert win.btn_classify.isEnabled() is True
    assert "Classifying batch" in win.runs_view.console_edit.toPlainText()
    assert win.close() is True


def test_data_dir_change_persists_and_reopens_context(qapp, tmp_path):
    old_dir = tmp_path / "old_data"
    new_dir = tmp_path / "new_data"
    ctx = bootstrap_context(old_dir)
    win = DesktopMainWindow(ctx, poll_locks=False)
    win.mount_default_views(scheduler_ops=_make_fake_scheduler_ops())
    _wait_until(qapp, lambda: not win.runner.is_running())

    win._on_data_dir_changed(str(new_dir))
    _wait_until(qapp, lambda: not win.runner.is_running())

    old_cfg = load_config(bootstrap_context(old_dir).paths)
    assert old_cfg.desktop.data_dir == str(new_dir)
    assert win.ctx.paths.root == new_dir.resolve()
    assert (new_dir / "data.db").is_file()
    assert win.close() is True
