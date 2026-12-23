"""Variant A split-pane Workspace view (Ticket 05)."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Callable
from urllib.parse import urlparse

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..i18n import (
    Translator,
    bidi_html_line,
    escape_mnemonic,
    format_post_html,
    ltri,
    truncate_at_word,
)
from ..theme import resolve_theme
from ..widgets import FlowLayout, make_badge, make_scroll_page

if TYPE_CHECKING:
    from ..app import AppContext

POST_TABS: tuple[str, ...] = (
    "unreviewed",
    "applied",
    "dismissed",
    "rejected",
    "failed",
    "pending",
)
COMPACT_BREAKPOINT = 820
PER_PAGE = 50

_WORK_MODE_I18N: dict[str, str] = {
    "on_site": "mode_on_site",
    "hybrid": "mode_hybrid",
    "remote": "mode_remote",
}


def _is_safe_http_url(url: str | None) -> bool:
    if not url or not isinstance(url, str):
        return False
    stripped = url.strip()
    if not stripped or any(ch.isspace() for ch in stripped):
        return False
    parsed = urlparse(stripped)
    return parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)


def _format_ts(ts: int | float | None) -> str:
    if ts is None:
        return ""
    try:
        dt = datetime.fromtimestamp(int(ts))
    except (OSError, OverflowError, TypeError, ValueError):
        return ""
    return dt.strftime("%Y-%m-%d %H:%M")


def _normalize_outcome(post: dict[str, Any]) -> str | None:
    outcome = post.get("review_outcome")
    if outcome in {"applied", "dismissed"}:
        return str(outcome)
    if post.get("reviewed_at") is not None:
        return "applied"
    return None


def _source_display_names(post: dict[str, Any]) -> list[str]:
    sources = post.get("sources") or []
    names: list[str] = []
    seen: set[str] = set()
    for item in sources:
        name = str(item.get("name") or item.get("key") or "").strip()
        if name and name not in seen:
            names.append(name)
            seen.add(name)
    if not names:
        for ch in post.get("channels") or []:
            name = str(ch.get("name") or ch.get("jid") or "").strip()
            if name and name not in seen:
                names.append(name)
                seen.add(name)
    return names


def _card_snippet_source(post: dict[str, Any]) -> str:
    content = str(post.get("content") or "")
    lines = [ln.strip() for ln in content.splitlines() if ln.strip()]
    joined = " ".join(lines)
    return joined


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item is None:
            continue
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()


def _is_input_focused() -> bool:
    focus = QApplication.focusWidget()
    return isinstance(focus, (QLineEdit, QTextEdit, QPlainTextEdit, QComboBox))


def _format_work_type(raw: str | None) -> str:
    if not raw:
        return ""
    tokens = [part.strip() for part in str(raw).split(",") if part.strip()]
    return ", ".join(tok.replace("_", " ").title() for tok in tokens)


class WorkspaceView(QWidget):
    """Split-pane job Post browsing, filtering, pagination, and review view."""

    def __init__(
        self,
        ctx: AppContext,
        *,
        on_open_sources: Callable[[], None] | None = None,
        on_open_agents: Callable[[], None] | None = None,
        on_retry_failed: Callable[[], None] | None = None,
        on_counts_changed: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._translator: Translator = ctx.translator
        self._tokens: dict[str, Any] = resolve_theme(
            ctx.theme_mode, rtl=self._translator.is_rtl
        )
        self._on_open_sources = on_open_sources
        self._on_open_agents = on_open_agents
        self._on_retry_failed = on_retry_failed
        self._on_counts_changed = on_counts_changed

        self._tab = "unreviewed"
        self._search = ""
        self._source_filter = "all"
        self._work_mode_filter = "all"
        self._sort = "first_seen"
        self._page = 1
        self._pages = 1
        self._total = 0
        self._posts: list[dict[str, Any]] = []
        self._posts_by_hash: dict[str, dict[str, Any]] = {}
        self._selected_hash: str | None = None
        self._current_url: str | None = None
        self._locks: dict[str, bool] = {}
        self._rebuilding_filters = False
        self._filters_docked = False

        self.setMinimumSize(0, 0)
        root_lay = QVBoxLayout(self)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        # Optional inline filter bar (auto-hidden if combos are docked into topbar)
        self.filter_bar = self._build_filter_bar()
        root_lay.addWidget(self.filter_bar)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        root_lay.addWidget(self.splitter, stretch=1)

        self.list_pane = self._build_list_pane()
        self.detail_pane = self._build_detail_pane()
        self.splitter.addWidget(self.list_pane)
        self.splitter.addWidget(self.detail_pane)
        self.splitter.setStretchFactor(0, 4)
        self.splitter.setStretchFactor(1, 6)
        self.splitter.setSizes([380, 580])

        self.retranslate_ui(self._translator)
        self.apply_compact_layout(self.width() or 1100)
        self.refresh()

    # ------------------------------------------------------------------
    # Builders
    # ------------------------------------------------------------------

    def _build_filter_bar(self) -> QWidget:
        bar = QWidget()
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(6)

        self.source_filter_combo = QComboBox()
        self.source_filter_combo.setObjectName("sourceFilterCombo")
        self.source_filter_combo.setMinimumWidth(115)
        self.source_filter_combo.setMaximumWidth(220)
        self.source_filter_combo.currentIndexChanged.connect(self._on_source_changed)

        self.work_mode_filter_combo = QComboBox()
        self.work_mode_filter_combo.setObjectName("workModeFilterCombo")
        self.work_mode_filter_combo.setMinimumWidth(105)
        self.work_mode_filter_combo.setMaximumWidth(170)
        self.work_mode_filter_combo.currentIndexChanged.connect(self._on_work_mode_changed)

        lay.addWidget(self.source_filter_combo)
        lay.addWidget(self.work_mode_filter_combo)
        lay.addStretch()
        return bar

    def _build_list_pane(self) -> QFrame:
        pane = QFrame()
        pane.setObjectName("listPane")
        pane.setMinimumWidth(0)
        lay = QVBoxLayout(pane)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        header = QWidget()
        hl = QHBoxLayout(header)
        hl.setContentsMargins(10, 8, 10, 6)
        hl.setSpacing(6)

        self.list_count_lbl = QLabel()
        self.list_count_lbl.setObjectName("statusTitle")
        self.list_count_lbl.setWordWrap(True)

        self.sort_combo = QComboBox()
        self.sort_combo.setObjectName("sortCombo")
        self.sort_combo.setMinimumWidth(110)
        self.sort_combo.currentIndexChanged.connect(self._on_sort_changed)

        hl.addWidget(self.list_count_lbl, stretch=1)
        hl.addWidget(self.sort_combo)
        lay.addWidget(header)

        self.list_stack = QStackedWidget()
        self.list_widget = QListWidget()
        self.list_widget.setObjectName("postsList")
        self.list_widget.setUniformItemSizes(False)
        self.list_widget.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.list_widget.setVerticalScrollMode(
            QListWidget.ScrollMode.ScrollPerPixel
        )
        self.list_widget.currentItemChanged.connect(self._on_current_item_changed)
        self.list_stack.addWidget(self.list_widget)

        self.empty_panel = self._build_empty_panel()
        self.list_stack.addWidget(self.empty_panel)
        lay.addWidget(self.list_stack, stretch=1)

        pager = QWidget()
        pl = QHBoxLayout(pager)
        pl.setContentsMargins(8, 6, 8, 8)
        pl.setSpacing(6)

        self.btn_newer = QPushButton()
        self.btn_newer.setObjectName("btnNewer")
        self.btn_newer.clicked.connect(self._prev_page)

        self.page_info_lbl = QLabel()
        self.page_info_lbl.setObjectName("muted")
        self.page_info_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_info_lbl.setWordWrap(True)

        self.btn_older = QPushButton()
        self.btn_older.setObjectName("btnOlder")
        self.btn_older.clicked.connect(self._next_page)

        pl.addWidget(self.btn_newer)
        pl.addWidget(self.page_info_lbl, stretch=1)
        pl.addWidget(self.btn_older)
        lay.addWidget(pager)
        return pane

    def _build_empty_panel(self) -> QWidget:
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(16, 20, 16, 20)
        lay.setSpacing(8)
        lay.addStretch()

        self.empty_title_lbl = QLabel()
        self.empty_title_lbl.setObjectName("h2")
        self.empty_title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_title_lbl.setWordWrap(True)

        self.empty_hint_lbl = QLabel()
        self.empty_hint_lbl.setObjectName("muted")
        self.empty_hint_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_hint_lbl.setWordWrap(True)

        self.empty_pending_lbl = QLabel()
        self.empty_pending_lbl.setObjectName("warnText")
        self.empty_pending_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_pending_lbl.setWordWrap(True)
        self.empty_pending_lbl.setVisible(False)

        self.empty_action_btn = QPushButton()
        self.empty_action_btn.setObjectName("primaryBtn")
        self.empty_action_btn.clicked.connect(self._on_empty_action_clicked)
        self._empty_action_target: str | None = None

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_row.addWidget(self.empty_action_btn)
        btn_row.addStretch()

        lay.addWidget(self.empty_title_lbl)
        lay.addWidget(self.empty_hint_lbl)
        lay.addWidget(self.empty_pending_lbl)
        lay.addSpacing(4)
        lay.addLayout(btn_row)
        lay.addStretch()
        return wrap

    def _build_detail_pane(self) -> QWidget:
        self.detail_inner = QWidget()
        self.detail_inner.setMinimumWidth(0)
        inner_lay = QVBoxLayout(self.detail_inner)
        inner_lay.setContentsMargins(16, 14, 16, 16)
        inner_lay.setSpacing(10)

        # No-selection label
        self.no_selection_lbl = QLabel()
        self.no_selection_lbl.setObjectName("muted")
        self.no_selection_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.no_selection_lbl.setWordWrap(True)
        inner_lay.addWidget(self.no_selection_lbl)

        # Content container
        self.detail_content = QWidget()
        dl = QVBoxLayout(self.detail_content)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(10)

        # Header: title + company
        self.detail_title_lbl = QLabel()
        self.detail_title_lbl.setObjectName("h1")
        self.detail_title_lbl.setWordWrap(True)
        self.detail_title_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.detail_title_lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        dl.addWidget(self.detail_title_lbl)

        self.detail_company_lbl = QLabel()
        self.detail_company_lbl.setObjectName("muted")
        self.detail_company_lbl.setWordWrap(True)
        self.detail_company_lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        dl.addWidget(self.detail_company_lbl)

        # Wrapping metadata pills
        self.meta_pills_wrap = QWidget()
        self.meta_pills_flow = FlowLayout(self.meta_pills_wrap, margin=0, spacing=6)
        dl.addWidget(self.meta_pills_wrap)

        # Action bar (wrapping FlowLayout so narrow 640px windows never clip)
        self.actions_wrap = QWidget()
        self.actions_flow = FlowLayout(self.actions_wrap, margin=0, spacing=6)

        self.btn_applied = QPushButton()
        self.btn_applied.setObjectName("primaryBtn")
        self.btn_applied.clicked.connect(lambda: self._apply_review_outcome("applied"))

        self.btn_dismiss = QPushButton()
        self.btn_dismiss.setObjectName("btnDismiss")
        self.btn_dismiss.clicked.connect(
            lambda: self._apply_review_outcome("dismissed")
        )

        self.btn_undo = QPushButton()
        self.btn_undo.setObjectName("btnUndo")
        self.btn_undo.clicked.connect(lambda: self._apply_review_outcome(None))

        self.btn_retry = QPushButton()
        self.btn_retry.setObjectName("primaryBtn")
        self.btn_retry.clicked.connect(self._on_retry_clicked)

        self.btn_open_link = QPushButton()
        self.btn_open_link.setObjectName("btnOpenLink")
        self.btn_open_link.clicked.connect(self._on_open_link)

        self.btn_copy_link = QPushButton()
        self.btn_copy_link.setObjectName("btnCopyLink")
        self.btn_copy_link.clicked.connect(self._on_copy_link)

        for btn in (
            self.btn_applied,
            self.btn_dismiss,
            self.btn_undo,
            self.btn_retry,
            self.btn_open_link,
            self.btn_copy_link,
        ):
            self.actions_flow.addWidget(btn)
        dl.addWidget(self.actions_wrap)

        # Error box (for failed posts)
        self.error_box = QFrame()
        self.error_box.setObjectName("dangerBox")
        el = QVBoxLayout(self.error_box)
        el.setContentsMargins(10, 8, 10, 8)
        el.setSpacing(4)
        self.error_heading_lbl = QLabel()
        self.error_heading_lbl.setObjectName("dangerText")
        self.error_text_lbl = QLabel()
        self.error_text_lbl.setObjectName("dangerText")
        self.error_text_lbl.setWordWrap(True)
        self.error_text_lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.error_hint_lbl = QLabel()
        self.error_hint_lbl.setObjectName("muted")
        self.error_hint_lbl.setWordWrap(True)
        el.addWidget(self.error_heading_lbl)
        el.addWidget(self.error_text_lbl)
        el.addWidget(self.error_hint_lbl)
        dl.addWidget(self.error_box)

        # Reason / info box
        self.reason_box = QFrame()
        self.reason_box.setObjectName("subtleBox")
        rl = QVBoxLayout(self.reason_box)
        rl.setContentsMargins(10, 8, 10, 8)
        rl.setSpacing(4)
        self.reason_heading_lbl = QLabel()
        self.reason_heading_lbl.setObjectName("statusTitle")
        self.reason_text_lbl = QLabel()
        self.reason_text_lbl.setWordWrap(True)
        self.reason_text_lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.readonly_hint_lbl = QLabel()
        self.readonly_hint_lbl.setObjectName("muted")
        self.readonly_hint_lbl.setWordWrap(True)
        rl.addWidget(self.reason_heading_lbl)
        rl.addWidget(self.reason_text_lbl)
        rl.addWidget(self.readonly_hint_lbl)
        dl.addWidget(self.reason_box)

        # Timestamps & classification metadata block
        self.meta_info_box = QFrame()
        self.meta_info_box.setObjectName("subtleBox")
        ml = QVBoxLayout(self.meta_info_box)
        ml.setContentsMargins(10, 8, 10, 8)
        ml.setSpacing(4)
        self.timestamps_wrap = QWidget()
        self.timestamps_flow = FlowLayout(self.timestamps_wrap, margin=0, spacing=10)
        self.class_meta_wrap = QWidget()
        self.class_meta_flow = FlowLayout(self.class_meta_wrap, margin=0, spacing=10)
        ml.addWidget(self.timestamps_wrap)
        ml.addWidget(self.class_meta_wrap)
        dl.addWidget(self.meta_info_box)

        # Link copied inline status
        self.feedback_lbl = QLabel()
        self.feedback_lbl.setObjectName("okText")
        self.feedback_lbl.setWordWrap(True)
        self.feedback_lbl.setVisible(False)
        dl.addWidget(self.feedback_lbl)

        # Full bidi-safe Post body
        self.body_browser = QTextBrowser()
        self.body_browser.setObjectName("postBodyBrowser")
        self.body_browser.setOpenExternalLinks(False)
        self.body_browser.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.body_browser.setMinimumHeight(180)
        dl.addWidget(self.body_browser, stretch=1)

        inner_lay.addWidget(self.detail_content, stretch=1)
        scroll = make_scroll_page(self.detail_inner, object_name="detailInner")
        scroll.setMinimumWidth(0)
        return scroll

    # ------------------------------------------------------------------
    # i18n helper (merges missing keys until coordinator updates i18n.py)
    # ------------------------------------------------------------------

    def _t(self, key: str, **kwargs: Any) -> str:
        return self._translator.tr(key, **kwargs)

    def _tb(self, key: str, **kwargs: Any) -> str:
        return self._translator.btn(key, **kwargs)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def dock_filters_into(self, layout: QHBoxLayout) -> None:
        """Move source and work-mode filter combos into an external topbar slot."""
        layout.addWidget(self.source_filter_combo)
        layout.addWidget(self.work_mode_filter_combo)
        self._filters_docked = True
        self.filter_bar.setVisible(False)

    def set_tab(self, tab: str) -> None:
        if tab not in POST_TABS:
            raise ValueError(f"unknown tab {tab!r}; expected {POST_TABS}")
        if tab == self._tab:
            self.refresh()
            return
        self._tab = tab
        self._page = 1
        self._selected_hash = None
        self.refresh()

    def set_search(self, text: str) -> None:
        cleaned = text or ""
        if cleaned == self._search:
            return
        self._search = cleaned
        self._page = 1
        self.refresh()

    def set_locks(self, locks: dict[str, bool]) -> None:
        self._locks = dict(locks)
        self._update_retry_enabled()

    def set_theme_tokens(self, tokens: dict[str, Any]) -> None:
        self._tokens = dict(tokens)
        self._render_current_detail()

    def refresh(self) -> None:
        self._tokens = resolve_theme(
            self.ctx.theme_mode, rtl=self._translator.is_rtl
        )
        self._rebuild_source_options()
        self._load_posts()

    def retranslate_ui(self, translator: Translator) -> None:
        self._translator = translator
        self._tokens = resolve_theme(
            self.ctx.theme_mode, rtl=self._translator.is_rtl
        )
        self._rebuild_source_options()
        self._rebuild_work_mode_options()
        self._rebuild_sort_options()

        self.btn_newer.setText(self._tb("ws_newer"))
        self.btn_older.setText(self._tb("ws_older"))
        self.btn_applied.setText(self._tb("ws_applied"))
        self.btn_dismiss.setText(self._tb("ws_dismiss"))
        self.btn_undo.setText(self._tb("ws_undo"))
        self.btn_retry.setText(self._tb("ws_retry_failed"))
        self.btn_open_link.setText(self._tb("ws_open_link"))
        self.btn_copy_link.setText(self._tb("ws_copy_link"))
        self.no_selection_lbl.setText(self._t("ws_no_selection"))
        self.error_heading_lbl.setText(self._t("ws_meta_error"))
        self.error_hint_lbl.setText(self._t("ws_failed_hint"))
        self.reason_heading_lbl.setText(self._t("ws_meta_reason"))
        self.feedback_lbl.setText(self._t("ws_link_copied"))

        self._update_list_header()
        self._update_pager()
        self._populate_list_widget()
        self._render_current_detail()

    def apply_compact_layout(self, width: int) -> None:
        target = (
            Qt.Orientation.Vertical
            if width < COMPACT_BREAKPOINT
            else Qt.Orientation.Horizontal
        )
        if self.splitter.orientation() != target:
            self.splitter.setOrientation(target)

    # ------------------------------------------------------------------
    # Keyboard shortcut handlers
    # ------------------------------------------------------------------

    def select_next(self) -> None:
        if _is_input_focused():
            return
        count = self.list_widget.count()
        if count == 0:
            return
        row = self.list_widget.currentRow()
        if row < count - 1:
            self.list_widget.setCurrentRow(row + 1)

    def select_prev(self) -> None:
        if _is_input_focused():
            return
        count = self.list_widget.count()
        if count == 0:
            return
        row = self.list_widget.currentRow()
        if row > 0:
            self.list_widget.setCurrentRow(row - 1)

    def mark_applied(self) -> None:
        if _is_input_focused():
            return
        self._apply_review_outcome("applied")

    def mark_dismissed(self) -> None:
        if _is_input_focused():
            return
        self._apply_review_outcome("dismissed")

    def undo_review(self) -> None:
        if _is_input_focused():
            return
        self._apply_review_outcome(None)

    # ------------------------------------------------------------------
    # Internals: filter options & loading
    # ------------------------------------------------------------------

    def _sync_filter_bar_visibility(self) -> None:
        docked = self._filters_docked or (
            self.source_filter_combo.parent() is not self.filter_bar
            and self.work_mode_filter_combo.parent() is not self.filter_bar
        )
        self.filter_bar.setVisible(not docked)

    def _rebuild_source_options(self) -> None:
        prev = self._source_filter
        self._rebuilding_filters = True
        try:
            self.source_filter_combo.clear()
            self.source_filter_combo.addItem(self._t("filter_all_sources"), "all")
            self.source_filter_combo.addItem(self._t("filter_source_wuzzuf"), "wuzzuf")
            self.source_filter_combo.addItem(
                self._t("filter_source_whatsapp"), "whatsapp"
            )
            try:
                channels = self.ctx.db.list_channels()
            except Exception:
                channels = []
            for ch in channels:
                jid = str(ch.get("jid") or "").strip()
                if not jid:
                    continue
                name = str(ch.get("name") or jid).strip()
                self.source_filter_combo.addItem(name, jid)
            idx = self.source_filter_combo.findData(prev)
            if idx < 0:
                idx = 0
                self._source_filter = "all"
            self.source_filter_combo.setCurrentIndex(idx)
        finally:
            self._rebuilding_filters = False

    def _rebuild_work_mode_options(self) -> None:
        prev = self._work_mode_filter
        self._rebuilding_filters = True
        try:
            self.work_mode_filter_combo.clear()
            self.work_mode_filter_combo.addItem(self._t("filter_all_modes"), "all")
            self.work_mode_filter_combo.addItem(self._t("mode_on_site"), "on_site")
            self.work_mode_filter_combo.addItem(self._t("mode_hybrid"), "hybrid")
            self.work_mode_filter_combo.addItem(self._t("mode_remote"), "remote")
            idx = self.work_mode_filter_combo.findData(prev)
            if idx < 0:
                idx = 0
                self._work_mode_filter = "all"
            self.work_mode_filter_combo.setCurrentIndex(idx)
        finally:
            self._rebuilding_filters = False

    def _rebuild_sort_options(self) -> None:
        prev = self._sort
        self._rebuilding_filters = True
        try:
            self.sort_combo.clear()
            self.sort_combo.addItem(self._t("sort_first_seen"), "first_seen")
            self.sort_combo.addItem(self._t("sort_published"), "published")
            idx = self.sort_combo.findData(prev)
            if idx < 0:
                idx = 0
                self._sort = "first_seen"
            self.sort_combo.setCurrentIndex(idx)
        finally:
            self._rebuilding_filters = False

    def _on_source_changed(self) -> None:
        if self._rebuilding_filters:
            return
        data = self.source_filter_combo.currentData()
        self._source_filter = str(data) if data else "all"
        self._page = 1
        self._load_posts()

    def _on_work_mode_changed(self) -> None:
        if self._rebuilding_filters:
            return
        data = self.work_mode_filter_combo.currentData()
        self._work_mode_filter = str(data) if data else "all"
        self._page = 1
        self._load_posts()

    def _on_sort_changed(self) -> None:
        if self._rebuilding_filters:
            return
        data = self.sort_combo.currentData()
        self._sort = str(data) if data else "first_seen"
        self._page = 1
        self._load_posts()

    def _prev_page(self) -> None:
        if self._page > 1:
            self._page -= 1
            self._load_posts()

    def _next_page(self) -> None:
        if self._page < self._pages:
            self._page += 1
            self._load_posts()

    def _load_posts(self, *, preferred_row: int | None = None) -> None:
        source = None if self._source_filter == "all" else self._source_filter
        work_mode = (
            None if self._work_mode_filter == "all" else self._work_mode_filter
        )
        search = self._search.strip() or None
        result = self.ctx.db.list_posts(
            self._tab,
            page=self._page,
            per_page=PER_PAGE,
            search=search,
            source=source,
            work_mode=work_mode,
            sort=self._sort,
        )
        self._pages = int(result["pages"])
        self._total = int(result["total"])
        if self._page > self._pages:
            self._page = self._pages
            result = self.ctx.db.list_posts(
                self._tab,
                page=self._page,
                per_page=PER_PAGE,
                search=search,
                source=source,
                work_mode=work_mode,
                sort=self._sort,
            )
            self._pages = int(result["pages"])
            self._total = int(result["total"])

        self._posts = list(result["posts"])
        self._posts_by_hash = {str(p["hash"]): p for p in self._posts}
        self._update_list_header()
        self._update_pager()
        self._populate_list_widget(preferred_row=preferred_row)
        self._update_empty_state()
        self._render_current_detail()

    def _update_list_header(self) -> None:
        tab_label = self._t(f"nav_{self._tab}")
        self.list_count_lbl.setText(f"{tab_label}  {ltri(f'({self._total})')}")

    def _update_pager(self) -> None:
        self.page_info_lbl.setText(
            self._t(
                "ws_page_info",
                page=ltri(str(self._page)),
                pages=ltri(str(self._pages)),
                total=ltri(str(self._total)),
            )
        )
        self.btn_newer.setEnabled(self._page > 1)
        self.btn_older.setEnabled(self._page < self._pages)

    def _has_enabled_sources(self) -> bool:
        if self.ctx.config.wuzzuf.enabled:
            return True
        try:
            return bool(self.ctx.db.enabled_channels())
        except Exception:
            return False

    def _has_configured_filter(self) -> bool:
        cfg = self.ctx.config
        if cfg.filter_mode == "ai":
            return bool((cfg.filter_ai_prompt or "").strip())
        return any(str(k).strip() for k in cfg.filter_keywords)

    def _update_empty_state(self) -> None:
        if self._posts:
            self.list_stack.setCurrentWidget(self.list_widget)
            return
        self.list_stack.setCurrentWidget(self.empty_panel)
        has_active_filter = bool(
            self._search.strip()
            or self._source_filter != "all"
            or self._work_mode_filter != "all"
        )
        try:
            pending_count = int(self.ctx.db.counts().pending)
        except Exception:
            pending_count = 0

        if not has_active_filter and not self._has_enabled_sources():
            self.empty_title_lbl.setText(self._t("ws_empty_no_sources_title"))
            self.empty_hint_lbl.setText(self._t("ws_empty_no_sources_hint"))
            self.empty_action_btn.setText(self._tb("ws_btn_goto_sources"))
            self._empty_action_target = "sources"
            self.empty_action_btn.setVisible(self._on_open_sources is not None)
        elif not has_active_filter and not self._has_configured_filter():
            self.empty_title_lbl.setText(self._t("ws_empty_no_filter_title"))
            self.empty_hint_lbl.setText(self._t("ws_empty_no_filter_hint"))
            self.empty_action_btn.setText(self._tb("ws_btn_goto_agents"))
            self._empty_action_target = "agents"
            self.empty_action_btn.setVisible(self._on_open_agents is not None)
        else:
            self.empty_title_lbl.setText(self._t("ws_empty_title"))
            self.empty_hint_lbl.setText(self._t("ws_empty_hint"))
            self._empty_action_target = None
            self.empty_action_btn.setVisible(False)

        if pending_count > 0:
            self.empty_pending_lbl.setText(
                self._t("ws_pending_notice", n=ltri(str(pending_count)))
            )
            self.empty_pending_lbl.setVisible(True)
        else:
            self.empty_pending_lbl.setVisible(False)

    def _on_empty_action_clicked(self) -> None:
        if self._empty_action_target == "sources" and self._on_open_sources:
            self._on_open_sources()
        elif self._empty_action_target == "agents" and self._on_open_agents:
            self._on_open_agents()

    # ------------------------------------------------------------------
    # List rendering
    # ------------------------------------------------------------------

    def _build_card_widget(self, post: dict[str, Any]) -> QWidget:
        t = self._tokens
        card = QWidget()
        card.setMinimumWidth(0)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(3)

        title_raw = str(post.get("title") or "").strip()
        if not title_raw:
            first_line = next(
                (ln.strip() for ln in str(post.get("content") or "").splitlines() if ln.strip()),
                "",
            )
            title_raw = truncate_at_word(first_line, 68) if first_line else self._t("ws_untitled_post")
        else:
            title_raw = truncate_at_word(title_raw, 72)

        title_lbl = QLabel(
            bidi_html_line(title_raw, color=str(t["ink"]), font_size="13px", margin="0")
        )
        title_lbl.setTextFormat(Qt.TextFormat.RichText)
        title_lbl.setWordWrap(True)
        lay.addWidget(title_lbl)

        # Subtitle: company · source names · salary
        sub_parts: list[str] = []
        company = str(post.get("company") or "").strip()
        if company:
            sub_parts.append(company)
        src_names = _source_display_names(post)
        if src_names:
            sub_parts.append(", ".join(src_names))
        salary = str(post.get("salary") or "").strip()
        if salary:
            sub_parts.append(ltri(salary))
        if sub_parts:
            sub_lbl = QLabel(" · ".join(sub_parts))
            sub_lbl.setObjectName("muted")
            sub_lbl.setWordWrap(True)
            lay.addWidget(sub_lbl)

        # Snippet
        snippet_text = truncate_at_word(_card_snippet_source(post), 86)
        if snippet_text:
            snip_lbl = QLabel(
                bidi_html_line(
                    snippet_text,
                    color=str(t["muted"]),
                    font_size="11.5px",
                    margin="1px 0 0 0",
                )
            )
            snip_lbl.setTextFormat(Qt.TextFormat.RichText)
            snip_lbl.setWordWrap(True)
            lay.addWidget(snip_lbl)

        # Compact badge row
        badge_row = QWidget()
        bflow = FlowLayout(badge_row, margin=0, spacing=4)
        status = str(post.get("status") or "pending")
        if status == "matched":
            outcome = _normalize_outcome(post)
            if outcome == "applied":
                bflow.addWidget(make_badge(self._t("ws_outcome_applied"), "ok"))
            elif outcome == "dismissed":
                bflow.addWidget(make_badge(self._t("ws_outcome_dismissed"), "muted"))
            else:
                bflow.addWidget(make_badge(self._t("ws_status_matched"), "ok"))
        elif status == "rejected":
            bflow.addWidget(make_badge(self._t("ws_status_rejected"), "muted"))
        elif status == "failed":
            bflow.addWidget(make_badge(self._t("ws_status_failed"), "danger"))
        else:
            bflow.addWidget(make_badge(self._t("ws_status_pending"), "warn"))

        work_mode = str(post.get("work_mode") or "").strip().lower().replace("-", "_").replace(" ", "_")
        if work_mode in _WORK_MODE_I18N:
            bflow.addWidget(make_badge(self._t(_WORK_MODE_I18N[work_mode]), "wz"))
        seen_str = _format_ts(post.get("first_seen_at"))
        if seen_str:
            bflow.addWidget(make_badge(ltri(seen_str), "muted"))
        lay.addWidget(badge_row)
        return card

    def _populate_list_widget(self, *, preferred_row: int | None = None) -> None:
        self.list_widget.blockSignals(True)
        try:
            self.list_widget.clear()
            restore_row = 0
            for idx, post in enumerate(self._posts):
                digest = str(post["hash"])
                item = QListWidgetItem(self.list_widget)
                item.setData(Qt.ItemDataRole.UserRole, digest)
                card = self._build_card_widget(post)
                hint = card.sizeHint()
                hint.setHeight(max(hint.height(), 78))
                item.setSizeHint(hint)
                self.list_widget.setItemWidget(item, card)
                if self._selected_hash and digest == self._selected_hash:
                    restore_row = idx
            if self._posts:
                if preferred_row is not None:
                    restore_row = max(0, min(len(self._posts) - 1, preferred_row))
                self.list_widget.setCurrentRow(restore_row)
                self._selected_hash = str(self._posts[restore_row]["hash"])
            else:
                self._selected_hash = None
        finally:
            self.list_widget.blockSignals(False)

    def _on_current_item_changed(
        self,
        current: QListWidgetItem | None,
        _previous: QListWidgetItem | None,
    ) -> None:
        if current is None:
            self._selected_hash = None
        else:
            data = current.data(Qt.ItemDataRole.UserRole)
            self._selected_hash = str(data) if data else None
        self.feedback_lbl.setVisible(False)
        self._render_current_detail()

    # ------------------------------------------------------------------
    # Detail rendering
    # ------------------------------------------------------------------

    def _add_kv_chip(
        self,
        flow: FlowLayout,
        label: str,
        value: str,
        *,
        isolate_value: bool = False,
    ) -> None:
        shown = ltri(value) if isolate_value else value
        lbl = QLabel(f"<b>{label}:</b> {shown}")
        lbl.setObjectName("muted")
        lbl.setTextFormat(Qt.TextFormat.RichText)
        lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        flow.addWidget(lbl)

    def _render_current_detail(self) -> None:
        post = (
            self._posts_by_hash.get(self._selected_hash)
            if self._selected_hash
            else None
        )
        if post is None:
            self.no_selection_lbl.setVisible(True)
            self.detail_content.setVisible(False)
            self._current_url = None
            return

        self.no_selection_lbl.setVisible(False)
        self.detail_content.setVisible(True)
        t = self._tokens

        # Title & company
        title_raw = str(post.get("title") or "").strip() or self._t("ws_untitled_post")
        self.detail_title_lbl.setText(
            bidi_html_line(title_raw, color=str(t["ink"]), font_size="18px", margin="0")
        )
        company = str(post.get("company") or "").strip()
        self.detail_company_lbl.setText(company)
        self.detail_company_lbl.setVisible(bool(company))

        # Metadata pills (FlowLayout)
        _clear_layout(self.meta_pills_flow)
        src_names = _source_display_names(post)
        if src_names:
            for src_item in post.get("sources") or []:
                name = str(src_item.get("name") or src_item.get("key") or "").strip()
                if not name:
                    continue
                is_wa = src_item.get("kind") == "whatsapp"
                self.meta_pills_flow.addWidget(
                    make_badge(
                        f"{self._t('ws_meta_source')}: {name}",
                        "wa" if is_wa else "wz",
                    )
                )

        location = str(post.get("location") or "").strip()
        if location:
            self.meta_pills_flow.addWidget(
                make_badge(f"{self._t('ws_meta_location')}: {location}", "ink")
            )

        raw_mode = str(post.get("work_mode") or "").strip()
        norm_mode = raw_mode.lower().replace("-", "_").replace(" ", "_")
        if raw_mode:
            mode_label = self._t(_WORK_MODE_I18N[norm_mode]) if norm_mode in _WORK_MODE_I18N else raw_mode
            self.meta_pills_flow.addWidget(
                make_badge(f"{self._t('ws_meta_work_mode')}: {mode_label}", "accent")
            )

        career_level = str(post.get("career_level") or "").strip()
        if career_level:
            self.meta_pills_flow.addWidget(
                make_badge(f"{self._t('ws_meta_career_level')}: {career_level}", "ink")
            )

        work_type = _format_work_type(post.get("work_type"))
        if work_type:
            self.meta_pills_flow.addWidget(
                make_badge(f"{self._t('ws_meta_work_type')}: {work_type}", "ink")
            )

        salary = str(post.get("salary") or "").strip()
        if salary:
            self.meta_pills_flow.addWidget(
                make_badge(f"{self._t('ws_meta_salary')}: {ltri(salary)}", "ok")
            )

        # Action buttons by status (NO Re-classify on Matched or Rejected!)
        status = str(post.get("status") or "pending")
        outcome = _normalize_outcome(post)
        is_matched = status == "matched"
        is_failed = status == "failed"

        self.btn_applied.setVisible(is_matched)
        self.btn_dismiss.setVisible(is_matched)
        self.btn_undo.setVisible(is_matched)
        if is_matched:
            self.btn_applied.setEnabled(outcome != "applied")
            self.btn_dismiss.setEnabled(outcome != "dismissed")
            self.btn_undo.setEnabled(outcome is not None)

        self.btn_retry.setVisible(is_failed)
        self._update_retry_enabled()

        # URL validation for Open Wuzzuf & Copy Link
        raw_url = str(post.get("url") or "").strip()
        if _is_safe_http_url(raw_url):
            self._current_url = raw_url
            self.btn_open_link.setVisible(True)
            self.btn_copy_link.setVisible(True)
            self.btn_open_link.setEnabled(True)
            self.btn_copy_link.setEnabled(True)
        else:
            self._current_url = None
            self.btn_open_link.setVisible(False)
            self.btn_copy_link.setVisible(False)

        # Error box (Failed)
        if is_failed:
            self.error_box.setVisible(True)
            err_text = str(post.get("error") or "").strip() or self._t("ws_status_failed")
            self.error_text_lbl.setText(err_text)
        else:
            self.error_box.setVisible(False)

        # Reason / status note box
        reason_text = str(post.get("reason") or "").strip()
        if status == "rejected":
            self.reason_box.setVisible(True)
            self.reason_heading_lbl.setText(self._t("ws_meta_reason"))
            self.reason_text_lbl.setText(reason_text or "—")
            self.readonly_hint_lbl.setText(self._t("ws_rejected_readonly_hint"))
            self.readonly_hint_lbl.setVisible(True)
        elif status == "pending":
            self.reason_box.setVisible(True)
            self.reason_heading_lbl.setText(self._t("ws_status_pending"))
            self.reason_text_lbl.setText(self._t("ws_pending_detail_hint"))
            self.readonly_hint_lbl.setVisible(False)
        elif reason_text:
            self.reason_box.setVisible(True)
            self.reason_heading_lbl.setText(self._t("ws_meta_reason"))
            self.reason_text_lbl.setText(reason_text)
            self.readonly_hint_lbl.setVisible(False)
        else:
            self.reason_box.setVisible(False)

        # Timestamps & classification provenance
        _clear_layout(self.timestamps_flow)
        first_seen = _format_ts(post.get("first_seen_at"))
        if first_seen:
            self._add_kv_chip(
                self.timestamps_flow,
                self._t("ws_meta_first_seen"),
                first_seen,
                isolate_value=True,
            )
        published = _format_ts(post.get("published_at"))
        if published:
            self._add_kv_chip(
                self.timestamps_flow,
                self._t("ws_meta_published"),
                published,
                isolate_value=True,
            )
        expires = _format_ts(post.get("expires_at"))
        if expires:
            self._add_kv_chip(
                self.timestamps_flow,
                self._t("ws_meta_expires"),
                expires,
                isolate_value=True,
            )

        _clear_layout(self.class_meta_flow)
        ai_backend = str(post.get("ai_backend") or "").strip()
        if ai_backend:
            self._add_kv_chip(
                self.class_meta_flow,
                self._t("ws_meta_ai_backend"),
                ai_backend,
                isolate_value=True,
            )
        model = str(post.get("model") or "").strip()
        if model:
            self._add_kv_chip(
                self.class_meta_flow,
                self._t("ws_meta_model"),
                model,
                isolate_value=True,
            )
        filter_ver = post.get("filter_version")
        if filter_ver is not None:
            ver_str = self._t("ws_meta_filter_v", version=int(filter_ver))
            self._add_kv_chip(
                self.class_meta_flow,
                self._t("ws_meta_filter_version"),
                ver_str,
                isolate_value=True,
            )
        digest_short = str(post.get("hash") or "")[:10]
        if digest_short:
            self._add_kv_chip(
                self.class_meta_flow,
                "ID",
                digest_short,
                isolate_value=True,
            )

        self.meta_info_box.setVisible(
            self.timestamps_flow.count() > 0 or self.class_meta_flow.count() > 0
        )

        # Full bidi-safe Post body
        body_html = format_post_html(str(post.get("content") or ""), t)
        self.body_browser.setHtml(body_html)

    # ------------------------------------------------------------------
    # Actions & Events
    # ------------------------------------------------------------------

    def _update_retry_enabled(self) -> None:
        classify_locked = bool(self._locks.get("classify.lock", False))
        self.btn_retry.setEnabled(not classify_locked and not self.ctx.read_only)

    def _apply_review_outcome(self, outcome: str | None) -> None:
        if not self._selected_hash:
            return
        post = self._posts_by_hash.get(self._selected_hash)
        if not post or post.get("status") != "matched":
            return
        current_row = self.list_widget.currentRow()
        ok, _msg = self.ctx.db.review_post(self._selected_hash, outcome)
        if not ok:
            return
        if self._on_counts_changed is not None:
            self._on_counts_changed()
        self._load_posts(preferred_row=current_row)

    def _on_retry_clicked(self) -> None:
        if self._locks.get("classify.lock", False):
            return
        if self._on_retry_failed is not None:
            self._on_retry_failed()

    def _on_open_link(self) -> None:
        if self._current_url and _is_safe_http_url(self._current_url):
            QDesktopServices.openUrl(QUrl(self._current_url))

    def _on_copy_link(self) -> None:
        if not self._current_url or not _is_safe_http_url(self._current_url):
            return
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._current_url)
        self.feedback_lbl.setText(self._t("ws_link_copied"))
        self.feedback_lbl.setVisible(True)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_filter_bar_visibility()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.apply_compact_layout(self.width())
