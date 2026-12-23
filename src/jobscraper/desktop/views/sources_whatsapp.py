"""WhatsApp Channels management tab (fetch-only mode, sync, and QR linking)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from filelock import FileLock, Timeout as FileLockTimeout
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..i18n import Translator, ltri
from ..qr_dialog import QRLinkDialog, SessionFactory
from ..theme import resolve_theme
from ..widgets import make_scroll_page, make_section_card
from ..workers import WorkerRunner

if TYPE_CHECKING:
    from ..app import AppContext


def _format_ts(ts: int | None) -> str | None:
    if not ts:
        return None
    return datetime.fromtimestamp(int(ts)).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _looks_logged_out(text: str | None) -> bool:
    if not text:
        return False
    low = text.casefold()
    return "logged out" in low or "logged_out" in low


def _looks_not_linked(text: str | None) -> bool:
    if not text:
        return False
    low = text.casefold()
    return "no saved whatsapp session" in low or "not linked" in low


class WhatsAppSourcesView(QWidget):
    """Fetch-only WhatsApp Channels view with search, bulk toggle, sync, and QR modal."""

    def __init__(
        self,
        ctx: AppContext,
        *,
        runner: WorkerRunner | None = None,
        session_factory: SessionFactory | None = None,
        on_changed: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._tr: Translator = ctx.translator
        self._runner = runner if runner is not None else WorkerRunner(self)
        self._session_factory = session_factory
        self._on_changed = on_changed
        self._locks: dict[str, bool] = {
            "fetch.lock": False,
            "classify.lock": False,
            "whatsapp.lock": False,
        }
        self._syncing = False
        self._transient_state: str | None = None
        self._channels: list[dict[str, Any]] = []
        self._post_counts: dict[str, int] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.inner = QWidget()
        lay = QVBoxLayout(self.inner)
        lay.setContentsMargins(16, 14, 16, 16)
        lay.setSpacing(12)

        # Header row
        header = QHBoxLayout()
        header.setSpacing(8)
        self.heading_lbl = QLabel()
        self.heading_lbl.setObjectName("h1")
        self.sync_btn = QPushButton()
        self.sync_btn.clicked.connect(self.sync_channels)
        self.link_btn = QPushButton()
        self.link_btn.setObjectName("primaryBtn")
        self.link_btn.clicked.connect(self.open_qr_dialog)
        header.addWidget(self.heading_lbl, stretch=1)
        header.addWidget(self.sync_btn)
        header.addWidget(self.link_btn)
        lay.addLayout(header)

        # Honest fetch-only + secondary-number safety warning banner
        self.notice_frame = QFrame()
        self.notice_frame.setObjectName("warnBanner")
        notice_lay = QVBoxLayout(self.notice_frame)
        notice_lay.setContentsMargins(12, 9, 12, 9)
        notice_lay.setSpacing(4)
        self.fetch_only_lbl = QLabel()
        self.fetch_only_lbl.setObjectName("warnText")
        self.fetch_only_lbl.setWordWrap(True)
        self.last_fetch_lbl = QLabel()
        self.last_fetch_lbl.setObjectName("muted")
        self.last_fetch_lbl.setWordWrap(True)
        notice_lay.addWidget(self.fetch_only_lbl)
        notice_lay.addWidget(self.last_fetch_lbl)
        lay.addWidget(self.notice_frame)

        # Recovery banner (Not linked / Logged out)
        self.recovery_banner = QFrame()
        self.recovery_banner.setObjectName("dangerBox")
        rec_lay = QHBoxLayout(self.recovery_banner)
        rec_lay.setContentsMargins(12, 8, 12, 8)
        rec_lay.setSpacing(10)
        self.recovery_lbl = QLabel()
        self.recovery_lbl.setObjectName("dangerText")
        self.recovery_lbl.setWordWrap(True)
        self.recovery_btn = QPushButton()
        self.recovery_btn.setObjectName("primaryBtn")
        self.recovery_btn.clicked.connect(self.open_qr_dialog)
        rec_lay.addWidget(self.recovery_lbl, stretch=1)
        rec_lay.addWidget(self.recovery_btn)
        self.recovery_banner.setVisible(False)
        lay.addWidget(self.recovery_banner)

        # Channels card
        card, cl = make_section_card()
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.search_edit = QLineEdit()
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._apply_search_filter)
        self.enable_all_btn = QPushButton()
        self.enable_all_btn.clicked.connect(lambda: self._set_all_enabled(True))
        self.disable_all_btn = QPushButton()
        self.disable_all_btn.clicked.connect(lambda: self._set_all_enabled(False))
        toolbar.addWidget(self.search_edit, stretch=1)
        toolbar.addWidget(self.enable_all_btn)
        toolbar.addWidget(self.disable_all_btn)
        cl.addLayout(toolbar)

        self.status_lbl = QLabel()
        self.status_lbl.setObjectName("muted")
        self.status_lbl.setWordWrap(True)
        cl.addWidget(self.status_lbl)

        self.table = QTableWidget(0, 6)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setMinimumHeight(220)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        cl.addWidget(self.table)

        lay.addWidget(card, stretch=1)

        self.scroll = make_scroll_page(self.inner)
        outer.addWidget(self.scroll)

        self.retranslate_ui(self._tr)
        self.refresh()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def refresh(self) -> None:
        """Reload channels, post counts, last fetch timestamp, and link status."""
        self._channels = self._ctx.db.list_channels()
        self._post_counts = self._ctx.db.channel_post_counts()
        self._update_last_fetch()
        self._update_recovery_banner()
        self._populate_table()
        self._apply_search_filter()
        self._update_controls_enabled()

    def set_locks(self, locks: dict[str, bool]) -> None:
        """Reflect active ``FileLock`` state (disables Sync/QR when ``whatsapp.lock`` held)."""
        self._locks = dict(locks)
        self._update_controls_enabled()

    def retranslate_ui(self, translator: Translator) -> None:
        self._tr = translator
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft
            if translator.is_rtl
            else Qt.LayoutDirection.LeftToRight
        )
        self.heading_lbl.setText(translator.tr("wa_heading"))
        self.sync_btn.setText(translator.btn("wa_btn_sync"))
        self.link_btn.setText(translator.btn("wa_btn_link_qr"))
        self.recovery_btn.setText(translator.btn("wa_btn_link_qr"))
        self.fetch_only_lbl.setText(translator.tr("wa_fetch_only_banner"))
        self.search_edit.setPlaceholderText(translator.tr("wa_search_ph"))
        self.enable_all_btn.setText(translator.btn("wa_btn_enable_all"))
        self.disable_all_btn.setText(translator.btn("wa_btn_disable_all"))
        self.table.setHorizontalHeaderLabels(
            [
                translator.tr("wa_col_enabled"),
                translator.tr("wa_col_name"),
                translator.tr("wa_col_jid"),
                translator.tr("wa_col_cursor"),
                translator.tr("wa_col_posts"),
                translator.tr("wa_col_status"),
            ]
        )
        self._update_last_fetch()
        self._update_recovery_banner()
        self._populate_table()
        self._apply_search_filter()

    def open_qr_dialog(self) -> int:
        """Open ``QRLinkDialog`` and refresh channels if linking succeeds."""
        if self._ctx.read_only or self._locks.get("whatsapp.lock"):
            return int(QRLinkDialog.DialogCode.Rejected)
        dlg = QRLinkDialog(
            self._ctx,
            session_factory=self._session_factory,
            parent=self,
        )
        result = dlg.exec()
        if result == int(QRLinkDialog.DialogCode.Accepted):
            self._transient_state = None
            self.status_lbl.setText(self._tr.tr("wa_qr_linked"))
            self.refresh()
            self._notify_changed()
        else:
            self._update_recovery_banner()
        return int(result)

    def sync_channels(self) -> None:
        """Fetch followed WhatsApp Channels in a background worker honoring ``whatsapp.lock``."""
        if self._syncing or self._ctx.read_only:
            return
        if self._locks.get("whatsapp.lock"):
            self.status_lbl.setText(self._tr.tr("wa_lock_busy"))
            return

        session_db = self._ctx.paths.session_db
        lock_path = self._ctx.paths.lock("whatsapp.lock")
        factory = self._session_factory

        def _work(cancel_event, _emit_event):
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            lock = FileLock(str(lock_path))
            try:
                lock.acquire(timeout=0)
            except FileLockTimeout as exc:
                raise RuntimeError("whatsapp_lock_busy") from exc
            session = None
            try:
                if factory is not None:
                    session = factory(session_db, allow_qr=False, timeout=30)
                else:
                    from ...whatsapp import WhatsAppSession

                    session = WhatsAppSession(session_db, allow_qr=False, timeout=30)
                session.start()
                if cancel_event.is_set():
                    return 0
                channels = list(session.list_channels())
                self._ctx.db.sync_channels(channels)
                return len(channels)
            finally:
                if session is not None:
                    try:
                        session.stop()
                    except Exception:
                        pass
                try:
                    lock.release()
                except Exception:
                    pass

        self._syncing = True
        self._update_controls_enabled()
        self.status_lbl.setText(self._tr.tr("wa_status_syncing"))
        self._runner.start(
            _work,
            name="wa-sync-channels",
            on_result=self._on_sync_result,
            on_error=self._on_sync_error,
            on_finished=self._on_sync_finished,
        )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _on_sync_result(self, count: Any) -> None:
        self._transient_state = None
        self.status_lbl.setText(self._tr.tr("wa_status_synced", count=int(count or 0)))
        self.refresh()
        self._notify_changed()

    def _on_sync_error(self, message: str) -> None:
        if message == "whatsapp_lock_busy":
            self.status_lbl.setText(self._tr.tr("wa_lock_busy"))
            return
        if _looks_logged_out(message):
            self._transient_state = "logged_out"
        elif _looks_not_linked(message):
            self._transient_state = "not_linked"
        self.status_lbl.setText(self._tr.tr("wa_sync_error", error=message))
        self._update_recovery_banner()

    def _on_sync_finished(self) -> None:
        self._syncing = False
        self._update_controls_enabled()

    def _detect_recovery_state(self) -> str | None:
        if self._transient_state in ("not_linked", "logged_out"):
            return self._transient_state
        session_db = self._ctx.paths.session_db
        try:
            has_session = session_db.exists() and session_db.stat().st_size > 0
        except OSError:
            has_session = False
        if not has_session:
            return "not_linked"
        for ch in self._channels:
            err = ch.get("last_error")
            if _looks_logged_out(err):
                return "logged_out"
            if _looks_not_linked(err):
                return "not_linked"
        return None

    def _update_recovery_banner(self) -> None:
        state = self._detect_recovery_state()
        if state == "not_linked":
            self.recovery_lbl.setText(self._tr.tr("wa_status_not_linked"))
            self.recovery_banner.setVisible(True)
        elif state == "logged_out":
            self.recovery_lbl.setText(self._tr.tr("wa_status_logged_out"))
            self.recovery_banner.setVisible(True)
        else:
            self.recovery_banner.setVisible(False)

    def _update_last_fetch(self) -> None:
        last_ts = max(
            (int(ch["last_fetched_at"]) for ch in self._channels if ch.get("last_fetched_at")),
            default=None,
        )
        formatted = _format_ts(last_ts)
        if formatted:
            self.last_fetch_lbl.setText(
                self._tr.tr("wa_last_fetch", when=ltri(formatted))
            )
        else:
            self.last_fetch_lbl.setText(self._tr.tr("wa_last_fetch_never"))

    def _populate_table(self) -> None:
        tokens = resolve_theme(self._ctx.theme_mode, rtl=self._tr.is_rtl)
        ok_color = QColor(tokens["ok"])
        danger_color = QColor(tokens["danger"])
        muted_color = QColor(tokens["muted"])

        self.table.setRowCount(len(self._channels))
        for row_idx, ch in enumerate(self._channels):
            jid = str(ch["jid"])
            name = str(ch.get("name") or jid)
            enabled = bool(ch.get("enabled"))
            cursor = int(ch.get("last_server_id") or 0)
            posts = int(self._post_counts.get(jid, 0))
            last_error = str(ch.get("last_error") or "").strip()

            # Enabled checkbox centered in cell
            cb_wrap = QWidget()
            cb_lay = QHBoxLayout(cb_wrap)
            cb_lay.setContentsMargins(0, 0, 0, 0)
            cb_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cb = QCheckBox()
            cb.setChecked(enabled)
            cb.setEnabled(not self._ctx.read_only)
            cb.toggled.connect(
                lambda checked, j=jid: self._on_channel_toggled(j, checked)
            )
            cb_lay.addWidget(cb)
            self.table.setCellWidget(row_idx, 0, cb_wrap)

            name_item = QTableWidgetItem(name)
            jid_item = QTableWidgetItem(ltri(jid))
            cursor_item = QTableWidgetItem(ltri(str(cursor)))
            cursor_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            posts_item = QTableWidgetItem(ltri(str(posts)))
            posts_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            if last_error:
                status_item = QTableWidgetItem(last_error)
                status_item.setForeground(danger_color)
            elif not enabled:
                status_item = QTableWidgetItem(self._tr.tr("wa_status_disabled"))
                status_item.setForeground(muted_color)
            else:
                status_item = QTableWidgetItem(self._tr.tr("wa_status_ok"))
                status_item.setForeground(ok_color)

            self.table.setItem(row_idx, 1, name_item)
            self.table.setItem(row_idx, 2, jid_item)
            self.table.setItem(row_idx, 3, cursor_item)
            self.table.setItem(row_idx, 4, posts_item)
            self.table.setItem(row_idx, 5, status_item)

        if not self._channels and not self._syncing:
            self.status_lbl.setText(self._tr.tr("wa_empty_channels"))

    def _apply_search_filter(self) -> None:
        needle = self.search_edit.text().strip().casefold()
        for row_idx, ch in enumerate(self._channels):
            if not needle:
                self.table.setRowHidden(row_idx, False)
                continue
            hay_name = str(ch.get("name") or "").casefold()
            hay_jid = str(ch.get("jid") or "").casefold()
            self.table.setRowHidden(
                row_idx, needle not in hay_name and needle not in hay_jid
            )

    def _on_channel_toggled(self, jid: str, checked: bool) -> None:
        if self._ctx.read_only:
            return
        self._ctx.db.set_channel_enabled(jid, bool(checked))
        self.refresh()
        self._notify_changed()

    def _set_all_enabled(self, enabled: bool) -> None:
        if self._ctx.read_only:
            return
        self._ctx.db.set_all_channels_enabled(bool(enabled))
        self.refresh()
        self._notify_changed()

    def _update_controls_enabled(self) -> None:
        wa_busy = bool(self._locks.get("whatsapp.lock")) or self._syncing
        ro = self._ctx.read_only
        self.sync_btn.setEnabled(not wa_busy and not ro)
        self.link_btn.setEnabled(not wa_busy and not ro)
        self.recovery_btn.setEnabled(not wa_busy and not ro)
        self.enable_all_btn.setEnabled(not ro and bool(self._channels))
        self.disable_all_btn.setEnabled(not ro and bool(self._channels))

    def _notify_changed(self) -> None:
        if self._on_changed is not None:
            self._on_changed()
