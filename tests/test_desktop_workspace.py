"""Offscreen Qt tests for the Desktop Workspace view (Ticket 05)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QWidget,
)

from jobscraper.config import Config  # noqa: E402
from jobscraper.db import Database  # noqa: E402
from jobscraper.desktop.app import AppContext  # noqa: E402
from jobscraper.desktop.i18n import Translator, ltri  # noqa: E402
from jobscraper.desktop.views.workspace import WorkspaceView  # noqa: E402
from jobscraper.desktop.window import DesktopMainWindow  # noqa: E402
from jobscraper.hashing import post_hash  # noqa: E402
from jobscraper.models import ChannelInfo, FetchedItem  # noqa: E402
from jobscraper.paths import AppPaths  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    app.setStyle("Fusion")
    return app


def _make_ctx(tmp_path: Path, *, config: Config | None = None) -> AppContext:
    root = tmp_path / ".jobscraper"
    paths = AppPaths(root)
    paths.ensure()
    db = Database(paths.data_db)
    db.initialize()
    cfg = config if config is not None else Config()
    cfg.wuzzuf.enabled = True
    cfg.filter_mode = "keywords"
    cfg.filter_keywords = ["python"]
    return AppContext(
        paths=paths,
        config=cfg,
        db=db,
        translator=Translator(cfg.desktop.language),
        theme_mode="dark",
    )


def _seed_wuzzuf(
    db: Database,
    external_id: str,
    content: str,
    *,
    title: str = "Backend Engineer",
    company: str = "Acme",
    location: str = "Cairo, Egypt",
    work_mode: str = "remote",
    career_level: str = "Experienced",
    work_type: str = "full_time",
    salary: str | None = "45,000 EGP",
    url: str | None = "https://wuzzuf.net/jobs/p/123",
    published_at: int | None = 1_700_000_000,
    expires_at: int | None = 1_702_000_000,
    fetched_at: int = 1_700_000_100,
    status: str = "matched",
    reason: str | None = "Strong Python match",
    error: str | None = None,
    ai_backend: str | None = "claude",
    model: str | None = "claude-sonnet-4",
    filter_version: int = 2,
) -> str:
    db.upsert_source("wuzzuf", name="Wuzzuf", kind="external", enabled=True)
    db.save_external_post(
        "wuzzuf",
        external_id,
        content,
        title=title,
        company=company,
        url=url,
        location=location,
        work_mode=work_mode,
        career_level=career_level,
        work_type=work_type,
        published_at=published_at,
        expires_at=expires_at,
        salary=salary,
        fetched_at=fetched_at,
    )
    digest = post_hash(content.strip())
    if status != "pending":
        db.update_classification(
            digest,
            status=status,
            reason=reason,
            mode="ai",
            model=model,
            filter_version=filter_version,
            error=error,
            ai_backend=ai_backend,
        )
    return digest


def _seed_whatsapp(
    db: Database,
    jid: str,
    channel_name: str,
    server_id: int,
    text: str,
    *,
    fetched_at: int = 1_700_000_200,
    status: str = "matched",
    reason: str | None = "Channel match",
) -> str:
    db.sync_channels([ChannelInfo(jid=jid, name=channel_name)])
    db.set_channel_enabled(jid, True)
    db.save_page(
        jid,
        [FetchedItem(channel_jid=jid, server_id=server_id, text=text, has_message=True)],
        fetched_at=fetched_at,
    )
    digest = post_hash(text.strip())
    if status != "pending":
        db.update_classification(
            digest,
            status=status,
            reason=reason,
            mode="keywords",
            model=None,
            filter_version=1,
            ai_backend=None,
        )
    return digest


def test_list_sort_and_pagination(qapp, tmp_path: Path):
    ctx = _make_ctx(tmp_path)
    # Seed 55 posts so page 1 has 50 and page 2 has 5
    for i in range(55):
        _seed_wuzzuf(
            ctx.db,
            f"wz-{i}",
            f"Python job post number {i}",
            title=f"Job {i}",
            fetched_at=1_700_000_000 + i * 10,
            published_at=1_700_500_000 - i * 10,
        )

    view = WorkspaceView(ctx)
    view.resize(1100, 700)
    view.show()
    qapp.processEvents()

    assert view.list_widget.count() == 50
    assert f"Page {ltri('1')} of {ltri('2')}" in view.page_info_lbl.text()
    assert not view.btn_newer.isEnabled()
    assert view.btn_older.isEnabled()

    # First item under default "first_seen" sort is Job 54 (highest fetched_at)
    assert view.list_widget.item(0).data(Qt.ItemDataRole.UserRole) == post_hash(
        "Python job post number 54"
    )

    # Go to Older (page 2)
    view.btn_older.click()
    qapp.processEvents()
    assert view.list_widget.count() == 5
    assert f"Page {ltri('2')} of {ltri('2')}" in view.page_info_lbl.text()
    assert view.btn_newer.isEnabled()
    assert not view.btn_older.isEnabled()

    # Switch sort to "published" -> resets to page 1, Job 0 has highest published_at
    idx = view.sort_combo.findData("published")
    assert idx >= 0
    view.sort_combo.setCurrentIndex(idx)
    qapp.processEvents()
    assert f"Page {ltri('1')} of {ltri('2')}" in view.page_info_lbl.text()
    assert view.list_widget.item(0).data(Qt.ItemDataRole.UserRole) == post_hash(
        "Python job post number 0"
    )
    view.close()


def test_search_source_channel_and_work_mode_filters(qapp, tmp_path: Path):
    ctx = _make_ctx(tmp_path)
    d_wz_remote = _seed_wuzzuf(
        ctx.db,
        "wz-1",
        "Senior Python backend engineer remote",
        title="Python Remote",
        work_mode="remote",
        fetched_at=1_700_000_100,
    )
    d_wz_onsite = _seed_wuzzuf(
        ctx.db,
        "wz-2",
        "مهندس برمجيات بالقاهرة Python",
        title="مهندس بايثون",
        work_mode="on_site",
        fetched_at=1_700_000_200,
    )
    d_wa_1 = _seed_whatsapp(
        ctx.db,
        "ch1@newsletter",
        "Tech Jobs EG",
        10,
        "Hiring FastAPI developer in Cairo",
        fetched_at=1_700_000_300,
    )
    d_wa_2 = _seed_whatsapp(
        ctx.db,
        "ch2@newsletter",
        "Remote MENA",
        20,
        "Looking for Go & Python developer",
        fetched_at=1_700_000_400,
    )

    view = WorkspaceView(ctx)
    view.show()
    qapp.processEvents()
    assert view.list_widget.count() == 4

    # Arabic text search
    view.set_search("مهندس")
    assert view.list_widget.count() == 1
    assert view.list_widget.item(0).data(Qt.ItemDataRole.UserRole) == d_wz_onsite

    # Clear search, filter by source = wuzzuf
    view.set_search("")
    view.source_filter_combo.setCurrentIndex(view.source_filter_combo.findData("wuzzuf"))
    assert view.list_widget.count() == 2

    # Combine with work_mode = remote
    view.work_mode_filter_combo.setCurrentIndex(
        view.work_mode_filter_combo.findData("remote")
    )
    assert view.list_widget.count() == 1
    assert view.list_widget.item(0).data(Qt.ItemDataRole.UserRole) == d_wz_remote

    # Reset work mode, filter by whatsapp aggregate
    view.work_mode_filter_combo.setCurrentIndex(
        view.work_mode_filter_combo.findData("all")
    )
    view.source_filter_combo.setCurrentIndex(
        view.source_filter_combo.findData("whatsapp")
    )
    assert view.list_widget.count() == 2

    # Filter by specific channel JID
    view.source_filter_combo.setCurrentIndex(
        view.source_filter_combo.findData("ch1@newsletter")
    )
    assert view.list_widget.count() == 1
    assert view.list_widget.item(0).data(Qt.ItemDataRole.UserRole) == d_wa_1

    view.source_filter_combo.setCurrentIndex(
        view.source_filter_combo.findData("ch2@newsletter")
    )
    assert view.list_widget.count() == 1
    assert view.list_widget.item(0).data(Qt.ItemDataRole.UserRole) == d_wa_2

    # Docking hides inline filter bar (no duplicate controls)
    host = QWidget()
    slot = QHBoxLayout(host)
    view.dock_filters_into(slot)
    assert not view.filter_bar.isVisible()
    assert view.source_filter_combo.parent() is host
    assert view.work_mode_filter_combo.parent() is host
    view.close()
    host.close()


def test_detail_metadata_bidi_and_url_validation(qapp, tmp_path: Path, monkeypatch):
    ctx = _make_ctx(tmp_path)
    ar_body = "مطلوب مهندس Python/FastAPI للعمل في القاهرة.\nالراتب: 45,000 EGP"
    digest = _seed_wuzzuf(
        ctx.db,
        "wz-valid",
        ar_body,
        title="مهندس Python أول",
        company="Nile Tech",
        location="Cairo, Egypt",
        work_mode="hybrid",
        career_level="Experienced",
        work_type="full_time",
        salary="45,000 EGP",
        url="https://wuzzuf.net/jobs/p/valid-123",
        ai_backend="claude",
        model="claude-sonnet-4",
        filter_version=3,
        fetched_at=1_700_000_500,
    )
    _seed_wuzzuf(
        ctx.db,
        "wz-bad-url",
        "Bad URL test post",
        title="Unsafe URL Job",
        url="javascript:alert(1)",
        fetched_at=1_700_000_400,
    )

    opened_urls: list[str] = []
    monkeypatch.setattr(
        "jobscraper.desktop.views.workspace.QDesktopServices.openUrl",
        lambda u: opened_urls.append(u.toString()) or True,
    )

    view = WorkspaceView(ctx)
    view.resize(1100, 700)
    view.show()
    qapp.processEvents()

    # First item is wz-valid
    assert view.list_widget.item(0).data(Qt.ItemDataRole.UserRole) == digest

    # Metadata pills check
    pill_texts = [
        view.meta_pills_flow.itemAt(i).widget().text()
        for i in range(view.meta_pills_flow.count())
    ]
    joined_pills = " | ".join(pill_texts)
    assert "Wuzzuf" in joined_pills
    assert "Cairo, Egypt" in joined_pills
    assert "Hybrid" in joined_pills
    assert "Experienced" in joined_pills
    assert "Full Time" in joined_pills
    assert ltri("45,000 EGP") in joined_pills

    # Timestamps & AI backend / model / v3 / isolated hash
    meta_texts = [
        view.timestamps_flow.itemAt(i).widget().text()
        for i in range(view.timestamps_flow.count())
    ] + [
        view.class_meta_flow.itemAt(i).widget().text()
        for i in range(view.class_meta_flow.count())
    ]
    joined_meta = " | ".join(meta_texts)
    assert "First seen" in joined_meta
    assert "Published" in joined_meta
    assert "Expires" in joined_meta
    assert ltri("claude") in joined_meta
    assert ltri("claude-sonnet-4") in joined_meta
    assert ltri("v3") in joined_meta
    assert ltri(digest[:10]) in joined_meta

    # Bidi-safe body HTML isolates Latin runs inside Arabic lines
    body_html = view.body_browser.toHtml()
    assert "\u2066Python/FastAPI\u2069" in body_html

    # Valid http/https link opens & copies
    assert view.btn_open_link.isVisible()
    assert view.btn_copy_link.isVisible()
    view.btn_open_link.click()
    assert opened_urls == ["https://wuzzuf.net/jobs/p/valid-123"]
    view.btn_copy_link.click()
    assert QGuiApplication.clipboard().text() == "https://wuzzuf.net/jobs/p/valid-123"
    assert view.feedback_lbl.isVisible()

    # Unsafe javascript: URL hides/disables Open & Copy
    view.list_widget.setCurrentRow(1)
    qapp.processEvents()
    assert not view.btn_open_link.isVisible()
    assert not view.btn_copy_link.isVisible()
    view.close()


def test_review_transitions_undo_and_no_reclassify(qapp, tmp_path: Path):
    ctx = _make_ctx(tmp_path)
    d_matched = _seed_wuzzuf(
        ctx.db,
        "wz-m",
        "Python developer role",
        title="Matched Role",
        status="matched",
        reason="Matches python requirement",
    )
    d_rejected = _seed_wuzzuf(
        ctx.db,
        "wz-r",
        "Sales executive role",
        title="Rejected Role",
        status="rejected",
        reason="No engineering duties",
    )

    counts_events = 0

    def on_counts():
        nonlocal counts_events
        counts_events += 1

    view = WorkspaceView(ctx, on_counts_changed=on_counts)
    view.resize(1100, 700)
    view.show()
    qapp.processEvents()

    # No Re-classify button or text anywhere on Matched
    for btn in view.findChildren(QPushButton):
        assert "re-classify" not in btn.text().lower()
        assert "reclassify" not in btn.text().lower()

    assert view.list_widget.count() == 1
    assert view.btn_applied.isVisible() and view.btn_applied.isEnabled()
    assert view.btn_dismiss.isVisible() and view.btn_dismiss.isEnabled()
    assert view.btn_undo.isVisible() and not view.btn_undo.isEnabled()

    # Mark Applied
    view.btn_applied.click()
    qapp.processEvents()
    assert counts_events == 1
    assert ctx.db.counts().unreviewed == 0
    assert ctx.db.counts().applied == 1
    assert view.list_widget.count() == 0

    # Open Applied tab -> switch to Dismissed
    view.set_tab("applied")
    qapp.processEvents()
    assert view.list_widget.count() == 1
    assert view.list_widget.item(0).data(Qt.ItemDataRole.UserRole) == d_matched
    assert not view.btn_applied.isEnabled()
    assert view.btn_dismiss.isEnabled()
    assert view.btn_undo.isEnabled()

    view.btn_dismiss.click()
    qapp.processEvents()
    assert counts_events == 2
    assert ctx.db.counts().applied == 0
    assert ctx.db.counts().dismissed == 1

    # Open Dismissed tab -> Undo -> returns to Unreviewed
    view.set_tab("dismissed")
    qapp.processEvents()
    assert view.list_widget.count() == 1
    view.btn_undo.click()
    qapp.processEvents()
    assert counts_events == 3
    assert ctx.db.counts().dismissed == 0
    assert ctx.db.counts().unreviewed == 1

    # Rejected tab is read-only with no review buttons and no Re-classify
    view.set_tab("rejected")
    qapp.processEvents()
    assert view.list_widget.count() == 1
    assert view.list_widget.item(0).data(Qt.ItemDataRole.UserRole) == d_rejected
    assert not view.btn_applied.isVisible()
    assert not view.btn_dismiss.isVisible()
    assert not view.btn_undo.isVisible()
    assert not view.btn_retry.isVisible()
    for btn in view.findChildren(QPushButton):
        assert "re-classify" not in btn.text().lower()
        assert "reclassify" not in btn.text().lower()
    view.close()


def test_failed_error_box_retry_and_lock_disabling(qapp, tmp_path: Path):
    ctx = _make_ctx(tmp_path)
    _seed_wuzzuf(
        ctx.db,
        "wz-f",
        "Python ML engineer",
        title="Failed Post",
        status="failed",
        error="HTTP 502 Bad Gateway from upstream AI provider",
        reason=None,
    )
    retries = 0

    def on_retry():
        nonlocal retries
        retries += 1

    view = WorkspaceView(ctx, on_retry_failed=on_retry)
    view.resize(1100, 700)
    view.show()
    view.set_tab("failed")
    qapp.processEvents()

    assert view.error_box.isVisible()
    assert "HTTP 502 Bad Gateway" in view.error_text_lbl.text()
    assert view.btn_retry.isVisible() and view.btn_retry.isEnabled()

    # Clicking Retry invokes callback
    view.btn_retry.click()
    assert retries == 1

    # Classify lock disables Retry while browsing remains active
    view.set_locks({"classify.lock": True, "fetch.lock": False})
    assert not view.btn_retry.isEnabled()
    view.btn_retry.click()
    assert retries == 1
    assert view.list_widget.isEnabled()
    assert view.sort_combo.isEnabled()

    # Unlocking re-enables Retry
    view.set_locks({"classify.lock": False})
    assert view.btn_retry.isEnabled()
    view.close()


def test_keyboard_shortcut_guards_and_navigation(qapp, tmp_path: Path):
    ctx = _make_ctx(tmp_path)
    d1 = _seed_wuzzuf(ctx.db, "wz-1", "Post one", title="One", fetched_at=1_700_000_200)
    d2 = _seed_wuzzuf(ctx.db, "wz-2", "Post two", title="Two", fetched_at=1_700_000_100)

    container = QWidget()
    lay = QHBoxLayout(container)
    view = WorkspaceView(ctx)
    line_edit = QLineEdit()
    text_edit = QTextEdit()
    plain_edit = QPlainTextEdit()
    combo = QComboBox()
    combo.addItems(["a", "b"])
    lay.addWidget(view)
    lay.addWidget(line_edit)
    lay.addWidget(text_edit)
    lay.addWidget(plain_edit)
    lay.addWidget(combo)
    container.show()
    qapp.processEvents()

    assert view.list_widget.item(0).data(Qt.ItemDataRole.UserRole) == d1
    assert view.list_widget.currentRow() == 0

    # Guarded when any text input or combo has focus
    for widget in (line_edit, text_edit, plain_edit, combo):
        widget.setFocus()
        qapp.processEvents()
        view.select_next()
        view.select_prev()
        view.mark_applied()
        view.mark_dismissed()
        view.undo_review()
        assert view.list_widget.currentRow() == 0
        assert ctx.db.counts().unreviewed == 2

    # Move focus to list widget -> shortcuts work
    view.list_widget.setFocus()
    qapp.processEvents()
    view.select_next()
    assert view.list_widget.currentRow() == 1
    assert view.list_widget.currentItem().data(Qt.ItemDataRole.UserRole) == d2
    view.select_prev()
    assert view.list_widget.currentRow() == 0

    view.mark_applied()
    qapp.processEvents()
    assert ctx.db.counts().applied == 1
    assert ctx.db.counts().unreviewed == 1

    view.mark_dismissed()
    qapp.processEvents()
    assert ctx.db.counts().dismissed == 1
    assert ctx.db.counts().unreviewed == 0

    view.set_tab("applied")
    qapp.processEvents()
    view.undo_review()
    qapp.processEvents()
    assert ctx.db.counts().unreviewed == 1
    container.close()


def test_empty_states_with_setup_callbacks(qapp, tmp_path: Path):
    cfg = Config()
    cfg.wuzzuf.enabled = False
    cfg.filter_mode = "keywords"
    cfg.filter_keywords = []
    ctx = _make_ctx(tmp_path, config=cfg)
    ctx.config.wuzzuf.enabled = False
    ctx.config.filter_keywords = []

    opened: list[str] = []
    view = WorkspaceView(
        ctx,
        on_open_sources=lambda: opened.append("sources"),
        on_open_agents=lambda: opened.append("agents"),
    )
    view.show()
    qapp.processEvents()

    # No sources enabled -> Configure Sources CTA
    assert view.empty_action_btn.isVisible()
    assert "Configure Sources" in view.empty_action_btn.text()
    view.empty_action_btn.click()
    assert opened == ["sources"]

    # Enable Wuzzuf, keep filter empty -> Configure Filter CTA
    ctx.config.wuzzuf.enabled = True
    _seed_wuzzuf(ctx.db, "wz-p", "Pending post", status="pending")
    view.refresh()
    qapp.processEvents()
    assert "Configure Filter" in view.empty_action_btn.text()
    assert view.empty_pending_lbl.isVisible()
    view.empty_action_btn.click()
    assert opened == ["sources", "agents"]
    view.close()


def test_arabic_rtl_retranslate_and_no_inline_scroll_qss(qapp, tmp_path: Path):
    ctx = _make_ctx(tmp_path)
    _seed_wuzzuf(ctx.db, "wz-1", "Senior Python Developer", title="Python Dev")
    view = WorkspaceView(ctx)
    view.resize(1100, 700)
    view.show()
    qapp.processEvents()

    # No inline setStyleSheet() on scroll-area inner widget or containers
    assert view.detail_inner.styleSheet() == ""
    assert view.detail_content.styleSheet() == ""
    assert view.actions_wrap.styleSheet() == ""

    tr = Translator("ar")
    view.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    view.retranslate_ui(tr)
    qapp.processEvents()

    assert "تم التقديم" in view.btn_applied.text()
    assert "استبعاد" in view.btn_dismiss.text()
    assert "تراجع" in view.btn_undo.text()
    assert "الأقدم" in view.btn_older.text()
    assert "الأحدث" in view.btn_newer.text()
    # Ensure no raw fallback key leaked onto pills
    for i in range(view.meta_pills_flow.count()):
        txt = view.meta_pills_flow.itemAt(i).widget().text()
        assert "ws_" not in txt
    view.close()


def test_compact_layout_and_640x360_resize(qapp, tmp_path: Path):
    ctx = _make_ctx(tmp_path)
    _seed_wuzzuf(ctx.db, "wz-1", "Python Engineer", title="Engineer")
    view = WorkspaceView(ctx)
    view.resize(1000, 650)
    view.show()
    qapp.processEvents()
    assert view.splitter.orientation() == Qt.Orientation.Horizontal

    view.resize(640, 360)
    qapp.processEvents()
    assert view.splitter.orientation() == Qt.Orientation.Vertical
    hint = view.minimumSizeHint()
    assert hint.width() <= 640
    assert hint.height() <= 360

    view.resize(900, 600)
    qapp.processEvents()
    assert view.splitter.orientation() == Qt.Orientation.Horizontal
    view.close()


def test_integration_with_desktop_main_window(qapp, tmp_path: Path):
    ctx = _make_ctx(tmp_path)
    _seed_wuzzuf(ctx.db, "wz-1", "Python job", title="Role 1")
    win = DesktopMainWindow(ctx, poll_locks=False)
    ws = WorkspaceView(
        ctx,
        on_open_sources=lambda: win.show_screen("sources"),
        on_open_agents=lambda: win.show_screen("agents"),
        on_retry_failed=win.classifyRequested.emit,
        on_counts_changed=win.refresh_counts,
    )
    ws.dock_filters_into(win.topbar_filter_slot)
    win.set_page("workspace", ws)
    win.postTabChanged.connect(ws.set_tab)
    win.searchChanged.connect(ws.set_search)
    win.locksChanged.connect(ws.set_locks)
    win.preferencesChanged.connect(lambda _t, _l: ws.retranslate_ui(win.translator))

    win.resize(1180, 720)
    win.show()
    qapp.processEvents()

    assert not ws.filter_bar.isVisible()
    assert "(1)" in win.post_nav_btns["unreviewed"].text()
    ws.btn_applied.click()
    qapp.processEvents()
    assert "(0)" in win.post_nav_btns["unreviewed"].text()
    assert "(1)" in win.post_nav_btns["applied"].text()

    win.resize(640, 360)
    qapp.processEvents()
    assert ws.splitter.orientation() == Qt.Orientation.Vertical
    win.close()
