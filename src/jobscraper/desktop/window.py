"""Main frameless Desktop shell window with pluggable screen slots for Wave 3."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QSizeGrip,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import DESKTOP_LANGUAGES, DESKTOP_THEMES, Config
from ..db import Database
from ..models import Counts
from ..status import active_locks
from .i18n import Translator, ltri
from .theme import apply_app_theme
from .widgets import (
    CustomTitleBar,
    FramelessResizeHelper,
    make_scroll_page,
    make_section_card,
)
from .workers import WorkerRunner

if TYPE_CHECKING:
    from .app import AppContext

NAV_POST_TABS: tuple[str, ...] = (
    "unreviewed",
    "applied",
    "dismissed",
    "rejected",
    "failed",
    "pending",
)
NAV_SCREEN_KEYS: tuple[str, ...] = (
    "workspace",
    "sources",
    "agents",
    "runs",
    "settings",
)
_POST_TAB_I18N: dict[str, str] = {
    "unreviewed": "nav_unreviewed",
    "applied": "nav_applied",
    "dismissed": "nav_dismissed",
    "rejected": "nav_rejected",
    "failed": "nav_failed",
    "pending": "nav_pending",
}
_SCREEN_I18N: dict[str, str] = {
    "sources": "nav_sources",
    "agents": "nav_agents",
    "runs": "nav_runs",
    "settings": "nav_settings",
}


class DesktopMainWindow(QMainWindow):
    """Frameless responsive shell hosting the 5 primary screens.

    Wave 3 screens plug in via ``set_page(key, widget)`` and connect to the
    public signals without modifying shell internals.
    """

    preferencesChanged = Signal(str, str)
    locksChanged = Signal(dict)
    screenChanged = Signal(str)
    postTabChanged = Signal(str)
    searchChanged = Signal(str)
    fetchRequested = Signal()
    classifyRequested = Signal()

    def __init__(
        self,
        ctx: AppContext,
        *,
        poll_locks: bool = True,
        lock_poll_ms: int = 3000,
    ) -> None:
        super().__init__()
        self.ctx = ctx
        self.translator: Translator = ctx.translator
        self.runner = WorkerRunner(self)
        self.tokens: dict[str, Any] = {}
        self.icons: dict[str, str] = {}

        self._screen = "workspace"
        self._post_tab = "unreviewed"
        self._sidebar_open = True
        self._manual_sidebar = False
        self._active_locks: dict[str, bool] = {
            "fetch.lock": False,
            "classify.lock": False,
            "whatsapp.lock": False,
        }
        self._page_widgets: dict[str, QWidget] = {}
        self._placeholder_labels: dict[str, tuple[QLabel, QLabel]] = {}
        self._counts = Counts()
        self._schedule_status: Any = None
        self._active_run_cancel: threading.Event | None = None
        self._active_run_kind: str | None = None
        self._views_wired = False
        self._docked_filter_widgets: list[QWidget] = []

        self.workspace_view: Any = None
        self.sources_view: Any = None
        self.agents_view: Any = None
        self.runs_view: Any = None
        self.settings_view: Any = None

        self.setWindowTitle(self.translator.tr("app_name"))
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
        )
        self.setMinimumSize(640, 360)
        self.resize(1180, 720)

        shell = QFrame()
        shell.setObjectName("outerFrame")
        shell_lay = QVBoxLayout(shell)
        shell_lay.setContentsMargins(1, 1, 1, 1)
        shell_lay.setSpacing(0)
        self.setCentralWidget(shell)

        self.titlebar = CustomTitleBar(
            self,
            self._toggle_sidebar_manual,
            translator=self.translator,
        )
        shell_lay.addWidget(self.titlebar)

        self.root = QWidget()
        self.root.setObjectName("root")
        shell_lay.addWidget(self.root, stretch=1)
        outer = QHBoxLayout(self.root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.sidebar = self._build_sidebar()
        outer.addWidget(self.sidebar)

        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(0)

        self.topbar = self._build_topbar()
        right_col.addWidget(self.topbar)

        self.readonly_wrap = self._build_readonly_banner()
        right_col.addWidget(self.readonly_wrap)

        self.lock_wrap = self._build_lock_banner()
        right_col.addWidget(self.lock_wrap)

        self.schedule_warn_wrap = self._build_schedule_warn_banner()
        right_col.addWidget(self.schedule_warn_wrap)

        self.toast_wrap = self._build_toast_banner()
        right_col.addWidget(self.toast_wrap)

        self.pages = QStackedWidget()
        for key in NAV_SCREEN_KEYS:
            placeholder = self._build_placeholder_page(key)
            self._page_widgets[key] = placeholder
            self.pages.addWidget(placeholder)
        right_col.addWidget(self.pages, stretch=1)
        outer.addLayout(right_col, stretch=1)

        self.resize_helper = FramelessResizeHelper(self, margin=6)
        self.grip = QSizeGrip(shell)
        self.grip.setFixedSize(14, 14)

        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(lambda: self.toast_wrap.setVisible(False))

        self._lock_timer = QTimer(self)
        self._lock_timer.setInterval(max(500, lock_poll_ms))
        self._lock_timer.timeout.connect(self.check_locks)

        self._shortcut_search = QShortcut(QKeySequence("Ctrl+K"), self, self.focus_search)
        self._shortcut_search.setContext(Qt.ShortcutContext.WindowShortcut)
        self._shortcut_f11 = QShortcut(QKeySequence("F11"), self, self.titlebar.toggle_maximize)
        self._shortcut_f11.setContext(Qt.ShortcutContext.WindowShortcut)
        self._shortcut_next = QShortcut(
            QKeySequence("J"), self, lambda: self._ws_shortcut("select_next")
        )
        self._shortcut_next.setContext(Qt.ShortcutContext.WindowShortcut)
        self._shortcut_prev = QShortcut(
            QKeySequence("K"), self, lambda: self._ws_shortcut("select_prev")
        )
        self._shortcut_prev.setContext(Qt.ShortcutContext.WindowShortcut)
        self._shortcut_applied = QShortcut(
            QKeySequence("A"), self, lambda: self._ws_shortcut("mark_applied")
        )
        self._shortcut_applied.setContext(Qt.ShortcutContext.WindowShortcut)
        self._shortcut_dismiss = QShortcut(
            QKeySequence("X"), self, lambda: self._ws_shortcut("mark_dismissed")
        )
        self._shortcut_dismiss.setContext(Qt.ShortcutContext.WindowShortcut)
        self._shortcut_undo = QShortcut(
            QKeySequence("U"), self, lambda: self._ws_shortcut("undo_review")
        )
        self._shortcut_undo.setContext(Qt.ShortcutContext.WindowShortcut)

        self.apply_preferences(
            theme=self.ctx.theme_mode,
            language=self.ctx.translator.language,
            persist=False,
        )
        if ctx.read_only:
            self.set_read_only_warning(True)
        self.refresh_counts()
        self._update_nav_styles()

        if poll_locks and not ctx.read_only:
            self.check_locks()
            self._lock_timer.start()

    # ------------------------------------------------------------------
    # Builders
    # ------------------------------------------------------------------

    def _build_sidebar(self) -> QFrame:
        sb = QFrame()
        sb.setObjectName("sidebar")
        sb.setFixedWidth(216)
        lay = QVBoxLayout(sb)
        lay.setContentsMargins(10, 12, 10, 10)
        lay.setSpacing(2)

        self.brand_lbl = QLabel()
        self.brand_lbl.setObjectName("brandLbl")
        self.sub_lbl = QLabel()
        self.sub_lbl.setObjectName("muted")
        lay.addWidget(self.brand_lbl)
        lay.addWidget(self.sub_lbl)
        lay.addSpacing(10)

        self.post_nav_btns: dict[str, QPushButton] = {}
        for tab in NAV_POST_TABS:
            btn = QPushButton()
            btn.setObjectName("navBtn")
            btn.clicked.connect(lambda _=False, tb=tab: self.show_post_tab(tb))
            self.post_nav_btns[tab] = btn
            lay.addWidget(btn)

        lay.addSpacing(10)
        self.sec_manage_lbl = QLabel()
        self.sec_manage_lbl.setObjectName("sectionCaption")
        lay.addWidget(self.sec_manage_lbl)

        self.screen_nav_btns: dict[str, QPushButton] = {}
        for key in ("sources", "agents", "runs", "settings"):
            btn = QPushButton()
            btn.setObjectName("navBtn")
            btn.clicked.connect(lambda _=False, sk=key: self.show_screen(sk))
            self.screen_nav_btns[key] = btn
            lay.addWidget(btn)

        lay.addStretch()

        status_box = QFrame()
        status_box.setObjectName("subtleBox")
        sl = QVBoxLayout(status_box)
        sl.setContentsMargins(8, 7, 8, 7)
        sl.setSpacing(2)
        self.sidebar_status_1 = QLabel()
        self.sidebar_status_1.setObjectName("statusTitle")
        self.sidebar_status_2 = QLabel()
        self.sidebar_status_2.setObjectName("muted")
        self.sidebar_status_3 = QLabel()
        self.sidebar_status_3.setObjectName("muted")
        sl.addWidget(self.sidebar_status_1)
        sl.addWidget(self.sidebar_status_2)
        sl.addWidget(self.sidebar_status_3)
        lay.addWidget(status_box)
        return sb

    def _build_topbar(self) -> QFrame:
        """Build clean topbar — strictly NO Theme or Language controls here."""
        tb = QFrame()
        tb.setObjectName("topbar")
        lay = QHBoxLayout(tb)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(6)

        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("topbarSearch")
        self.search_edit.setMinimumWidth(110)
        self.search_edit.textChanged.connect(self.searchChanged.emit)
        lay.addWidget(self.search_edit, stretch=1)

        self.topbar_filter_slot = QHBoxLayout()
        self.topbar_filter_slot.setContentsMargins(0, 0, 0, 0)
        self.topbar_filter_slot.setSpacing(6)
        lay.addLayout(self.topbar_filter_slot)

        self.btn_fetch = QPushButton()
        self.btn_fetch.setObjectName("topbarFetchBtn")
        self.btn_fetch.clicked.connect(self.fetchRequested.emit)

        self.btn_classify = QPushButton()
        self.btn_classify.setObjectName("primaryBtn")
        self.btn_classify.clicked.connect(self.classifyRequested.emit)

        lay.addWidget(self.btn_fetch)
        lay.addWidget(self.btn_classify)
        return tb

    def _build_readonly_banner(self) -> QWidget:
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(10, 6, 10, 0)
        banner = QFrame()
        banner.setObjectName("dangerBox")
        bl = QHBoxLayout(banner)
        bl.setContentsMargins(10, 6, 10, 6)
        self.readonly_lbl = QLabel()
        self.readonly_lbl.setObjectName("dangerText")
        self.readonly_lbl.setWordWrap(True)
        self.readonly_settings_btn = QPushButton()
        self.readonly_settings_btn.clicked.connect(self.open_settings)
        bl.addWidget(self.readonly_lbl, stretch=1)
        bl.addWidget(self.readonly_settings_btn)
        wl.addWidget(banner)
        wrap.setVisible(False)
        return wrap

    def _build_lock_banner(self) -> QWidget:
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(10, 6, 10, 0)
        banner = QFrame()
        banner.setObjectName("warnBanner")
        bl = QHBoxLayout(banner)
        bl.setContentsMargins(10, 6, 10, 6)
        self.lock_lbl = QLabel()
        self.lock_lbl.setObjectName("warnText")
        self.lock_lbl.setWordWrap(True)
        self.lock_hide_btn = QPushButton()
        self.lock_hide_btn.clicked.connect(lambda: self.lock_wrap.setVisible(False))
        bl.addWidget(self.lock_lbl, stretch=1)
        bl.addWidget(self.lock_hide_btn)
        wl.addWidget(banner)
        wrap.setVisible(False)
        return wrap

    def _build_schedule_warn_banner(self) -> QWidget:
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(10, 6, 10, 0)
        banner = QFrame()
        banner.setObjectName("warnBanner")
        bl = QHBoxLayout(banner)
        bl.setContentsMargins(10, 6, 10, 6)
        self.schedule_warn_lbl = QLabel()
        self.schedule_warn_lbl.setObjectName("warnText")
        self.schedule_warn_lbl.setWordWrap(True)
        self.schedule_repair_btn = QPushButton()
        self.schedule_repair_btn.setObjectName("primaryBtn")
        self.schedule_repair_btn.clicked.connect(self._jump_to_schedule_repair)
        bl.addWidget(self.schedule_warn_lbl, stretch=1)
        bl.addWidget(self.schedule_repair_btn)
        wl.addWidget(banner)
        wrap.setVisible(False)
        return wrap

    def _build_toast_banner(self) -> QWidget:
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(10, 6, 10, 0)
        self.toast_frame = QFrame()
        self.toast_frame.setObjectName("toastBanner")
        tl = QHBoxLayout(self.toast_frame)
        tl.setContentsMargins(10, 6, 10, 6)
        self.toast_lbl = QLabel()
        self.toast_lbl.setWordWrap(True)
        close_btn = QPushButton("×")
        close_btn.setFixedWidth(28)
        close_btn.clicked.connect(lambda: self.toast_wrap.setVisible(False))
        tl.addWidget(self.toast_lbl, stretch=1)
        tl.addWidget(close_btn)
        wl.addWidget(self.toast_frame)
        wrap.setVisible(False)
        return wrap

    def _build_placeholder_page(self, key: str) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(16, 14, 16, 16)
        card, cl = make_section_card()
        title = QLabel()
        title.setObjectName("h1")
        body = QLabel()
        body.setObjectName("muted")
        body.setWordWrap(True)
        cl.addWidget(title)
        cl.addWidget(body)
        lay.addWidget(card)
        lay.addStretch()
        self._placeholder_labels[key] = (title, body)
        return make_scroll_page(inner)

    # ------------------------------------------------------------------
    # Public Wave 3 API
    # ------------------------------------------------------------------

    def set_page(self, key: str, widget: QWidget) -> None:
        """Register or replace one of the 5 primary screens by key."""
        if key not in NAV_SCREEN_KEYS:
            raise ValueError(f"unknown screen key {key!r}; expected {NAV_SCREEN_KEYS}")
        old = self._page_widgets[key]
        index = self.pages.indexOf(old)
        if index >= 0:
            self.pages.removeWidget(old)
            old.deleteLater()
            self.pages.insertWidget(index, widget)
        else:
            self.pages.addWidget(widget)
        self._page_widgets[key] = widget
        if self._screen == key:
            self.pages.setCurrentWidget(widget)

    def current_screen(self) -> str:
        return self._screen

    def current_post_tab(self) -> str:
        return self._post_tab

    def mount_default_views(
        self,
        *,
        scheduler_ops: Any = None,
        session_factory: Any = None,
        picker_ops: Any = None,
        keyring_ops: Any = None,
    ) -> None:
        """Instantiate and wire all 5 primary desktop views into the shell."""
        from .views.agents import AgentsFilterView
        from .views.runs import RunsConsoleView
        from .views.settings import SettingsView
        from .views.sources import SourcesScheduleView
        from .views.workspace import WorkspaceView

        # Clear any previously docked filter widgets before remounting.
        for widget in self._docked_filter_widgets:
            self.topbar_filter_slot.removeWidget(widget)
        self._docked_filter_widgets.clear()

        workspace = WorkspaceView(
            self.ctx,
            on_open_sources=lambda: self.show_screen("sources"),
            on_open_agents=lambda: self.show_screen("agents"),
            on_retry_failed=self.start_classify_run,
            on_counts_changed=self.refresh_counts,
        )
        workspace.dock_filters_into(self.topbar_filter_slot)
        self._docked_filter_widgets = [
            workspace.source_filter_combo,
            workspace.work_mode_filter_combo,
        ]

        sources = SourcesScheduleView(
            self.ctx,
            runner=self.runner,
            session_factory=session_factory,
            scheduler_ops=scheduler_ops,
            on_changed=self._on_sources_changed,
            on_status_changed=self._on_schedule_status_changed,
        )
        agents = AgentsFilterView(
            self.ctx,
            runner=self.runner,
            picker_ops=picker_ops,
            keyring_ops=keyring_ops,
            on_saved=self._on_agents_saved,
        )
        runs = RunsConsoleView(self.ctx)
        runs.stopRequested.connect(self.cancel_active_run)

        settings = SettingsView(
            self.ctx,
            on_preferences_changed=lambda th, la: self.apply_preferences(
                theme=th, language=la, persist=True
            ),
            on_data_dir_changed=self._on_data_dir_changed,
            on_backup_restored=self.refresh_all_views,
        )

        self.workspace_view = workspace
        self.sources_view = sources
        self.agents_view = agents
        self.runs_view = runs
        self.settings_view = settings

        self.set_page("workspace", workspace)
        self.set_page("sources", sources)
        self.set_page("agents", agents)
        self.set_page("runs", runs)
        self.set_page("settings", settings)

        if not self._views_wired:
            self.postTabChanged.connect(self._on_post_tab_changed)
            self.searchChanged.connect(self._on_search_changed)
            self.fetchRequested.connect(self.start_fetch_run)
            self.classifyRequested.connect(self.start_classify_run)
            self.locksChanged.connect(self._propagate_locks)
            self._views_wired = True

        workspace.set_tab(self._post_tab)
        if self.search_edit.text():
            workspace.set_search(self.search_edit.text())
        if self.tokens:
            workspace.set_theme_tokens(self.tokens)
        workspace.apply_compact_layout(self.width())
        self._propagate_locks(self._active_locks)
        self._sync_docked_filters()
        self.refresh_counts()
        self._update_run_buttons()

    def is_run_active(self) -> bool:
        return self._active_run_cancel is not None

    def start_fetch_run(self) -> None:
        """Start a background Fetch run streaming events to RunsConsoleView."""
        self._start_pipeline_run("fetch")

    def start_classify_run(self) -> None:
        """Start a background Classify run streaming events to RunsConsoleView."""
        self._start_pipeline_run("classify")

    def cancel_active_run(self) -> None:
        """Cooperatively request cancellation of the active Fetch/Classify run."""
        if self._active_run_cancel is None:
            return
        self._active_run_cancel.set()
        self.show_toast(self.translator.tr("run_toast_stopping"), kind="info")

    def refresh_all_views(self) -> None:
        """Refresh shell counts and all mounted views."""
        self.refresh_counts()
        for view in (
            self.workspace_view,
            self.sources_view,
            self.agents_view,
            self.runs_view,
            self.settings_view,
        ):
            if view is not None and hasattr(view, "refresh"):
                view.refresh()

    def show_screen(self, key: str) -> None:
        if key not in NAV_SCREEN_KEYS:
            raise ValueError(f"unknown screen key {key!r}; expected {NAV_SCREEN_KEYS}")
        self._screen = key
        self.pages.setCurrentWidget(self._page_widgets[key])
        self._sync_docked_filters()
        self._update_nav_styles()
        self.screenChanged.emit(key)

    def show_post_tab(self, tab: str) -> None:
        if tab not in NAV_POST_TABS:
            raise ValueError(f"unknown post tab {tab!r}; expected {NAV_POST_TABS}")
        self._post_tab = tab
        self._screen = "workspace"
        self.pages.setCurrentWidget(self._page_widgets["workspace"])
        self._sync_docked_filters()
        self._update_nav_styles()
        self.postTabChanged.emit(tab)
        self.screenChanged.emit("workspace")

    def open_settings(self) -> None:
        self.show_screen("settings")

    def focus_search(self) -> None:
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def apply_preferences(
        self,
        theme: str | None = None,
        language: str | None = None,
        *,
        persist: bool = True,
    ) -> dict[str, Any]:
        """Apply theme (system/dark/light) and language (en/ar RTL) live."""
        new_theme = theme if theme is not None else self.ctx.theme_mode
        new_lang = language if language is not None else self.translator.language
        if new_theme not in DESKTOP_THEMES:
            raise ValueError(f"invalid theme {new_theme!r}; expected {DESKTOP_THEMES}")
        if new_lang not in DESKTOP_LANGUAGES:
            raise ValueError(f"invalid language {new_lang!r}; expected {DESKTOP_LANGUAGES}")

        self.ctx.theme_mode = new_theme
        self.ctx.config.desktop.theme = new_theme
        self.ctx.config.desktop.language = new_lang
        self.translator.language = new_lang

        self.tokens, self.icons = apply_app_theme(
            self,
            new_theme,
            rtl=self.translator.is_rtl,
        )
        self.titlebar.set_icons(self.icons)
        if self.workspace_view is not None:
            self.workspace_view.set_theme_tokens(self.tokens)
        self.retranslate_ui()
        if persist and not self.ctx.read_only:
            self.ctx.save_config()
        self.preferencesChanged.emit(new_theme, new_lang)
        return dict(self.tokens)

    def refresh_counts(self) -> Counts:
        """Reload tab counts from SQLite and update sidebar nav buttons."""
        try:
            self._counts = self.ctx.db.counts()
        except Exception:
            self._counts = Counts()
        self._update_nav_labels()
        return self._counts

    def set_active_locks(self, locks: dict[str, bool]) -> None:
        """Update busy-lock banner and disable conflicting triggers safely."""
        self._active_locks = dict(locks)
        held = [name for name, is_held in self._active_locks.items() if is_held]
        busy = bool(held)
        if not held:
            self.lock_wrap.setVisible(False)
        else:
            if held == ["fetch.lock"]:
                msg = self.translator.tr("lock_banner_fetch")
            elif held == ["classify.lock"]:
                msg = self.translator.tr("lock_banner_classify")
            elif held == ["whatsapp.lock"]:
                msg = self.translator.tr("lock_banner_whatsapp")
            else:
                msg = self.translator.tr("lock_banner_generic", locks=", ".join(held))
            self.lock_lbl.setText(msg)
            self.lock_wrap.setVisible(True)
        self._update_run_buttons()
        self.locksChanged.emit(dict(self._active_locks))

    def check_locks(self) -> dict[str, bool]:
        """Probe lock files non-blockingly and update the busy banner."""
        locks = active_locks(self.ctx.paths)
        if locks != self._active_locks:
            self.set_active_locks(locks)
        return locks

    def set_read_only_warning(self, visible: bool, message: str | None = None) -> None:
        self.readonly_lbl.setText(
            message
            or self.translator.tr("readonly_banner", path=ltri(str(self.ctx.paths.root)))
        )
        self.readonly_wrap.setVisible(visible)
        if visible:
            self.btn_fetch.setEnabled(False)
            self.btn_classify.setEnabled(False)

    def show_toast(
        self,
        message: str,
        *,
        kind: str = "info",
        timeout_ms: int = 4000,
    ) -> None:
        self.toast_lbl.setText(message)
        self.toast_frame.setProperty("kind", kind)
        self.toast_frame.style().unpolish(self.toast_frame)
        self.toast_frame.style().polish(self.toast_frame)
        self.toast_wrap.setVisible(True)
        if timeout_ms > 0:
            self._toast_timer.start(timeout_ms)
        else:
            self._toast_timer.stop()

    def retranslate_ui(self) -> None:
        tr = self.translator
        self.setWindowTitle(tr.tr("app_name"))
        self.titlebar.retranslate(tr)
        self.brand_lbl.setText(tr.tr("app_name"))
        self.sub_lbl.setText(tr.tr("app_subtitle"))
        self.sec_manage_lbl.setText(tr.tr("sec_manage"))
        self.sidebar_status_1.setText(
            tr.tr("sidebar_sched_running", minutes=self.ctx.config.fetch_interval_minutes)
        )
        self.sidebar_status_2.setText(tr.tr("sidebar_wa_fetch_only"))
        self.sidebar_status_3.setText(
            tr.tr("sidebar_read_only" if self.ctx.read_only else "sidebar_portable_ready")
        )
        self.search_edit.setPlaceholderText(tr.tr("search_placeholder"))
        self.btn_fetch.setText(tr.btn("btn_fetch"))
        self.btn_classify.setText(tr.btn("btn_classify"))
        self.lock_hide_btn.setText(tr.btn("btn_hide"))
        self.readonly_settings_btn.setText(tr.btn("btn_open_settings"))
        self.readonly_lbl.setText(
            tr.tr("readonly_banner", path=ltri(str(self.ctx.paths.root)))
        )
        self.schedule_repair_btn.setText(tr.btn("sc_btn_repair"))
        self._update_schedule_warn_text()
        for key, (title_lbl, body_lbl) in self._placeholder_labels.items():
            title_lbl.setText(tr.tr(f"placeholder_title_{key}"))
            body_lbl.setText(tr.tr("placeholder_body"))
        for view in (
            self.workspace_view,
            self.sources_view,
            self.agents_view,
            self.runs_view,
            self.settings_view,
        ):
            if view is not None and hasattr(view, "retranslate_ui"):
                view.retranslate_ui(tr)
        self._update_nav_labels()
        self._update_nav_styles()

    # ------------------------------------------------------------------
    # Internals & Events
    # ------------------------------------------------------------------

    def _sync_docked_filters(self) -> None:
        visible = self._screen == "workspace"
        for widget in self._docked_filter_widgets:
            widget.setVisible(visible)

    def _on_post_tab_changed(self, tab: str) -> None:
        if self.workspace_view is not None:
            self.workspace_view.set_tab(tab)

    def _on_search_changed(self, text: str) -> None:
        if self.workspace_view is not None:
            self.workspace_view.set_search(text)

    def _propagate_locks(self, locks: dict[str, bool]) -> None:
        if self.workspace_view is not None:
            self.workspace_view.set_locks(locks)
        if self.sources_view is not None:
            self.sources_view.set_locks(locks)

    def _ws_shortcut(self, action: str) -> None:
        if self._screen != "workspace" or self.workspace_view is None:
            return
        handler = getattr(self.workspace_view, action, None)
        if callable(handler):
            handler()

    def _on_sources_changed(self) -> None:
        self.refresh_counts()
        if self.workspace_view is not None:
            self.workspace_view.refresh()

    def _on_agents_saved(self) -> None:
        self.refresh_counts()
        if self.workspace_view is not None:
            self.workspace_view.refresh()

    def _on_schedule_status_changed(self, status: Any) -> None:
        self._schedule_status = status
        mismatch = bool(status is not None and getattr(status, "path_mismatch", False))
        if mismatch:
            self._update_schedule_warn_text()
        self.schedule_warn_wrap.setVisible(mismatch)

    def _update_schedule_warn_text(self) -> None:
        status = self._schedule_status
        if status is None or not getattr(status, "path_mismatch", False):
            return
        old = ltri(str(getattr(status, "data_dir_path", None) or "—"))
        new = ltri(str(self.ctx.paths.root))
        self.schedule_warn_lbl.setText(
            self.translator.tr("sc_path_mismatch", old=old, new=new)
        )

    def _jump_to_schedule_repair(self) -> None:
        self.show_screen("sources")
        if self.sources_view is not None:
            self.sources_view.show_tab("schedule")

    def _on_data_dir_changed(self, new_dir: str) -> None:
        from .app import reopen_context

        cleaned = str(new_dir or "").strip()
        if not cleaned:
            return
        if not self.ctx.read_only:
            self.ctx.config.desktop.data_dir = cleaned
            self.ctx.save_config()

        reopen_context(self.ctx, cleaned, configure_logging=False)

        self.set_read_only_warning(self.ctx.read_only)
        self.apply_preferences(
            theme=self.ctx.config.desktop.theme,
            language=self.ctx.config.desktop.language,
            persist=False,
        )
        self.refresh_all_views()
        self.check_locks()
        self.show_toast(
            self.translator.tr("st_data_dir_updated", path=ltri(str(self.ctx.paths.root))),
            kind="info",
        )

    def _update_run_buttons(self) -> None:
        held = any(self._active_locks.values())
        running = self._active_run_cancel is not None
        enabled = not held and not running and not self.ctx.read_only
        self.btn_fetch.setEnabled(enabled)
        self.btn_classify.setEnabled(enabled)

    def _start_pipeline_run(self, kind: str) -> None:
        if self.ctx.read_only:
            return
        if self._active_run_cancel is not None:
            self.show_toast(self.translator.tr("run_toast_already_running"), kind="warn")
            return

        cancel_event = threading.Event()
        self._active_run_cancel = cancel_event
        self._active_run_kind = kind
        self._update_run_buttons()
        if self.runs_view is not None:
            self.runs_view.set_running(True)

        start_key = "run_toast_fetch_started" if kind == "fetch" else "run_toast_classify_started"
        self.show_toast(self.translator.tr(start_key), kind="info")

        paths = self.ctx.paths
        cfg_snapshot = Config.from_dict(self.ctx.config.to_dict())
        db_path = self.ctx.paths.data_db
        state: dict[str, Any] = {"cancelled": False, "error": None}

        def _work(ev_cancel: threading.Event, emit_event):
            # Open a fresh Database wrapper inside the worker thread for SQLite safety.
            worker_db = Database(db_path)
            if kind == "fetch":
                from ..fetch import run_fetch

                return run_fetch(
                    paths,
                    cfg_snapshot,
                    worker_db,
                    on_event=emit_event,
                    cancel_event=ev_cancel,
                )
            from ..classify import run_classify

            return run_classify(
                paths,
                cfg_snapshot,
                worker_db,
                on_event=emit_event,
                cancel_event=ev_cancel,
            )

        def _on_event(event: dict[str, Any]) -> None:
            if self.runs_view is not None:
                self.runs_view.append_event(event)

        def _on_cancelled() -> None:
            state["cancelled"] = True

        def _on_result(result: Any) -> None:
            if state["cancelled"]:
                key = (
                    "run_toast_fetch_cancelled"
                    if kind == "fetch"
                    else "run_toast_classify_cancelled"
                )
                self.show_toast(self.translator.tr(key), kind="warn")
                return
            if kind == "fetch":
                new_posts = int(getattr(result, "new_posts", 0) or 0)
                self.show_toast(
                    self.translator.tr("run_toast_fetch_done", new=new_posts),
                    kind="ok",
                )
            else:
                matched = int(getattr(result, "matched", 0) or 0)
                rejected = int(getattr(result, "rejected", 0) or 0)
                failed = int(getattr(result, "failed", 0) or 0)
                self.show_toast(
                    self.translator.tr(
                        "run_toast_classify_done",
                        matched=matched,
                        rejected=rejected,
                        failed=failed,
                    ),
                    kind="ok",
                )

        def _on_error(err: str) -> None:
            state["error"] = err
            if self.runs_view is not None:
                self.runs_view.append_line(f"[error] {err}")
            key = "run_toast_fetch_error" if kind == "fetch" else "run_toast_classify_error"
            self.show_toast(self.translator.tr(key, error=err), kind="error")

        def _on_finished() -> None:
            self._active_run_cancel = None
            self._active_run_kind = None
            if self.runs_view is not None:
                self.runs_view.set_running(False)
                self.runs_view.refresh()
            self.check_locks()
            self._update_run_buttons()
            self.refresh_counts()
            if self.workspace_view is not None:
                self.workspace_view.refresh()
            if kind == "fetch" and self.sources_view is not None:
                self.sources_view.whatsapp_view.refresh()

        self.runner.start(
            _work,
            name=f"{kind}-run",
            cancel_event=cancel_event,
            on_event=_on_event,
            on_result=_on_result,
            on_error=_on_error,
            on_cancelled=_on_cancelled,
            on_finished=_on_finished,
        )

    def _update_nav_labels(self) -> None:
        tr = self.translator
        for tab, btn in self.post_nav_btns.items():
            cnt = getattr(self._counts, tab, 0)
            btn.setText(f"{tr.btn(_POST_TAB_I18N[tab])}  ({cnt})")
        for key, btn in self.screen_nav_btns.items():
            btn.setText(tr.btn(_SCREEN_I18N[key]))

    def _update_nav_styles(self) -> None:
        for tab, btn in self.post_nav_btns.items():
            active = self._screen == "workspace" and self._post_tab == tab
            btn.setProperty("active", "true" if active else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        for key, btn in self.screen_nav_btns.items():
            active = self._screen == key
            btn.setProperty("active", "true" if active else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _toggle_sidebar_manual(self) -> None:
        self._manual_sidebar = True
        self._sidebar_open = not self.sidebar.isVisible()
        self.sidebar.setVisible(self._sidebar_open)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        shell = self.centralWidget()
        if shell is not None:
            self.grip.move(shell.width() - 15, shell.height() - 15)
            self.grip.raise_()
        compact = self.width() < 860
        if compact and not self._manual_sidebar:
            self.sidebar.setVisible(False)
        elif not compact:
            self._manual_sidebar = False
            self.sidebar.setVisible(self._sidebar_open)
        if self.workspace_view is not None:
            self.workspace_view.apply_compact_layout(self.width())
        self.titlebar.sync_max_icon()

    def closeEvent(self, event) -> None:  # noqa: N802
        """Exit completely with no tray daemon and clean worker shutdown."""
        self._lock_timer.stop()
        self._toast_timer.stop()
        self.runner.shutdown()
        super().closeEvent(event)
