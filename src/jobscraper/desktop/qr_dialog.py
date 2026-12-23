"""Modal QR linking dialog for fetch-only WhatsApp authentication."""

from __future__ import annotations

import io
import os
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from filelock import FileLock, Timeout as FileLockTimeout
from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .i18n import Translator, ltri

if TYPE_CHECKING:
    from .app import AppContext

SessionFactory = Callable[..., Any]


def _default_session_factory(
    session_db: Path,
    *,
    allow_qr: bool = True,
    timeout: float | None = 120.0,
    qr_callback: Callable[[bytes], None] | None = None,
) -> Any:
    from ..whatsapp import WhatsAppSession

    return WhatsAppSession(
        session_db,
        allow_qr=allow_qr,
        timeout=timeout,
        qr_callback=qr_callback,
    )


def render_qr_pixmap(data: bytes | str, *, size: int = 240) -> QPixmap:
    """Render raw QR payload bytes/text to a crisp ``QPixmap`` using ``segno``."""
    import segno

    qr = segno.make_qr(data, error="m")
    buf = io.BytesIO()
    qr.save(buf, kind="png", scale=6, border=2, dark="#111111", light="#ffffff")
    pixmap = QPixmap()
    pixmap.loadFromData(buf.getvalue(), "PNG")
    if not pixmap.isNull() and size > 0:
        pixmap = pixmap.scaled(
            size,
            size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
    return pixmap


class _QRWorker(QThread):
    """Runs one ``WhatsAppSession(..., allow_qr=True)`` handshake off the UI thread."""

    qrReceived = Signal(int, bytes)
    linked = Signal(int, str)
    busy = Signal(int)
    failed = Signal(int, str)

    def __init__(
        self,
        *,
        generation: int,
        session_db: Path,
        lock_path: Path,
        timeout_seconds: float,
        session_factory: SessionFactory,
        cancel_event: threading.Event,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.generation = generation
        self._session_db = Path(session_db)
        self._lock_path = Path(lock_path)
        self._timeout_seconds = float(timeout_seconds)
        self._session_factory = session_factory
        self._cancel_event = cancel_event
        self._session_lock = threading.Lock()
        self._session: Any = None
        self._stop_called = False

    def request_stop(self) -> None:
        """Signal cooperative cancellation and wake the active session safely."""
        self._cancel_event.set()
        self._stop_active_session()

    def _stop_active_session(self) -> None:
        with self._session_lock:
            session = self._session
            if session is None or self._stop_called:
                return
            self._stop_called = True
        try:
            session.stop()
        except Exception:
            pass

    def run(self) -> None:
        if self._cancel_event.is_set():
            return
        self._lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock = FileLock(str(self._lock_path))
        try:
            lock.acquire(timeout=0)
        except FileLockTimeout:
            if not self._cancel_event.is_set():
                self.busy.emit(self.generation)
            return

        def _on_qr(data: bytes) -> None:
            if not self._cancel_event.is_set():
                self.qrReceived.emit(self.generation, bytes(data))

        try:
            session = self._session_factory(
                self._session_db,
                allow_qr=True,
                timeout=self._timeout_seconds,
                qr_callback=_on_qr,
            )
            with self._session_lock:
                self._session = session
            if self._cancel_event.is_set():
                return
            session.start()
            if self._cancel_event.is_set():
                return
            jid = ""
            push_name = ""
            if hasattr(session, "my_jid"):
                jid = str(session.my_jid() or "")
            if hasattr(session, "push_name"):
                push_name = str(session.push_name() or "")
            if os.name != "nt" and self._session_db.exists():
                try:
                    self._session_db.chmod(0o600)
                except OSError:
                    pass
            identity = f"{push_name} ({jid})" if push_name and jid else (jid or push_name or "linked")
            self.linked.emit(self.generation, identity)
        except Exception as exc:
            if not self._cancel_event.is_set():
                self.failed.emit(self.generation, str(exc))
        finally:
            self._stop_active_session()
            try:
                lock.release()
            except Exception:
                pass


class QRLinkDialog(QDialog):
    """Live WhatsApp QR linking modal honoring ``whatsapp.lock`` and clean shutdown."""

    linkedChanged = Signal(str)

    def __init__(
        self,
        ctx: AppContext,
        *,
        session_factory: SessionFactory | None = None,
        timeout_seconds: int = 120,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._tr: Translator = ctx.translator
        self._session_factory: SessionFactory = session_factory or _default_session_factory
        self._timeout_seconds = max(5, int(timeout_seconds))
        self._remaining_seconds = self._timeout_seconds
        self._generation = 0
        self._worker: _QRWorker | None = None
        self._retired_workers: list[_QRWorker] = []
        self._auto_started = False
        self._closing = False
        self._last_state: str = "waiting"
        self._last_error: str = ""
        self.linked_identity: str | None = None

        self.setMinimumWidth(420)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        self.warn_frame = QFrame()
        self.warn_frame.setObjectName("warnBanner")
        warn_lay = QVBoxLayout(self.warn_frame)
        warn_lay.setContentsMargins(10, 8, 10, 8)
        self.warning_lbl = QLabel()
        self.warning_lbl.setObjectName("warnText")
        self.warning_lbl.setWordWrap(True)
        warn_lay.addWidget(self.warning_lbl)
        root.addWidget(self.warn_frame)

        self.hint_lbl = QLabel()
        self.hint_lbl.setObjectName("muted")
        self.hint_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint_lbl.setWordWrap(True)
        root.addWidget(self.hint_lbl)

        qr_row = QHBoxLayout()
        qr_row.addStretch()
        self.qr_label = QLabel()
        self.qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_label.setFixedSize(248, 248)
        qr_row.addWidget(self.qr_label)
        qr_row.addStretch()
        root.addLayout(qr_row)

        self.status_lbl = QLabel()
        self.status_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_lbl.setWordWrap(True)
        root.addWidget(self.status_lbl)

        self.expiry_lbl = QLabel()
        self.expiry_lbl.setObjectName("muted")
        self.expiry_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.expiry_lbl)

        btn_row = QHBoxLayout()
        self.refresh_btn = QPushButton()
        self.refresh_btn.clicked.connect(self.refresh_qr)
        self.close_btn = QPushButton()
        self.close_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.refresh_btn)
        btn_row.addStretch()
        btn_row.addWidget(self.close_btn)
        root.addLayout(btn_row)

        self._countdown_timer = QTimer(self)
        self._countdown_timer.setInterval(1000)
        self._countdown_timer.timeout.connect(self._on_tick)

        self.retranslate_ui(self._tr)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def is_worker_running(self) -> bool:
        if self._worker is not None and self._worker.isRunning():
            return True
        return any(w.isRunning() for w in self._retired_workers)

    def start_link(self) -> None:
        """Start (or restart) a QR linking session on a worker thread."""
        if self._closing:
            return
        self._stop_active_worker(wait_ms=1500)
        self._generation += 1
        gen = self._generation
        self.linked_identity = None
        self._last_state = "waiting"
        self._last_error = ""
        self._remaining_seconds = self._timeout_seconds
        self.qr_label.clear()
        self.qr_label.setText(self._tr.tr("wa_qr_waiting"))
        self._update_status_text()
        self._update_expiry_text()
        self._countdown_timer.start()

        cancel_event = threading.Event()
        worker = _QRWorker(
            generation=gen,
            session_db=self._ctx.paths.session_db,
            lock_path=self._ctx.paths.lock("whatsapp.lock"),
            timeout_seconds=self._timeout_seconds,
            session_factory=self._session_factory,
            cancel_event=cancel_event,
            parent=self,
        )
        worker.qrReceived.connect(self._on_qr_received)
        worker.linked.connect(self._on_linked)
        worker.busy.connect(self._on_busy)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(lambda w=worker: self._on_worker_finished(w))
        self._worker = worker
        worker.start()

    def refresh_qr(self) -> None:
        """Cancel the current attempt and generate a fresh QR session."""
        self.start_link()

    def retranslate_ui(self, translator: Translator) -> None:
        self._tr = translator
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft
            if translator.is_rtl
            else Qt.LayoutDirection.LeftToRight
        )
        self.setWindowTitle(translator.tr("wa_qr_title"))
        self.warning_lbl.setText(translator.tr("wa_qr_warning"))
        self.hint_lbl.setText(translator.tr("wa_qr_hint"))
        self.refresh_btn.setText(translator.btn("wa_qr_refresh"))
        self.close_btn.setText(translator.btn("btn_cancel"))
        self._update_status_text()
        self._update_expiry_text()

    # ------------------------------------------------------------------
    # Internal slots & lifecycle
    # ------------------------------------------------------------------

    def _update_expiry_text(self) -> None:
        self.expiry_lbl.setText(
            ltri(self._tr.tr("wa_qr_expires", seconds=max(0, self._remaining_seconds)))
        )

    def _update_status_text(self) -> None:
        tr = self._tr
        if self._last_state == "waiting":
            self.status_lbl.setObjectName("muted")
            self.status_lbl.setText(tr.tr("wa_qr_waiting"))
        elif self._last_state == "scan":
            self.status_lbl.setObjectName("")
            self.status_lbl.setText(tr.tr("wa_qr_scan_status"))
        elif self._last_state == "expired":
            self.status_lbl.setObjectName("warnText")
            self.status_lbl.setText(tr.tr("wa_qr_expired"))
        elif self._last_state == "busy":
            self.status_lbl.setObjectName("warnText")
            self.status_lbl.setText(tr.tr("wa_qr_busy"))
        elif self._last_state == "linked":
            self.status_lbl.setObjectName("okText")
            self.status_lbl.setText(tr.tr("wa_qr_linked"))
        elif self._last_state == "error":
            self.status_lbl.setObjectName("dangerText")
            self.status_lbl.setText(tr.tr("wa_qr_error", error=self._last_error))
        style = self.status_lbl.style()
        if style is not None:
            style.unpolish(self.status_lbl)
            style.polish(self.status_lbl)

    def _on_tick(self) -> None:
        if self._remaining_seconds > 0:
            self._remaining_seconds -= 1
            self._update_expiry_text()
        if self._remaining_seconds <= 0:
            self._countdown_timer.stop()
            self._last_state = "expired"
            self._update_status_text()
            self._stop_active_worker(wait_ms=1000)

    def _on_qr_received(self, generation: int, payload: bytes) -> None:
        if generation != self._generation or self._closing:
            return
        pixmap = render_qr_pixmap(payload, size=240)
        if not pixmap.isNull():
            self.qr_label.setText("")
            self.qr_label.setPixmap(pixmap)
        self._remaining_seconds = self._timeout_seconds
        self._update_expiry_text()
        self._last_state = "scan"
        self._update_status_text()
        if not self._countdown_timer.isActive():
            self._countdown_timer.start()

    def _on_linked(self, generation: int, identity: str) -> None:
        if generation != self._generation or self._closing:
            return
        self._countdown_timer.stop()
        self.linked_identity = identity
        self._last_state = "linked"
        self._update_status_text()
        self.linkedChanged.emit(identity)
        self._stop_active_worker(wait_ms=2000)
        self.accept()

    def _on_busy(self, generation: int) -> None:
        if generation != self._generation or self._closing:
            return
        self._countdown_timer.stop()
        self._last_state = "busy"
        self._update_status_text()

    def _on_failed(self, generation: int, error: str) -> None:
        if generation != self._generation or self._closing:
            return
        self._countdown_timer.stop()
        self._last_state = "error"
        self._last_error = error
        self._update_status_text()

    def _on_worker_finished(self, worker: _QRWorker) -> None:
        if worker in self._retired_workers:
            self._retired_workers.remove(worker)
        if self._worker is worker:
            self._worker = None

    def _stop_active_worker(self, *, wait_ms: int = 2000) -> None:
        worker = self._worker
        if worker is not None:
            worker.request_stop()
            if worker.isRunning():
                worker.wait(wait_ms)
            if worker.isRunning() and worker not in self._retired_workers:
                self._retired_workers.append(worker)
            if not worker.isRunning() and self._worker is worker:
                self._worker = None
        for old in list(self._retired_workers):
            old.request_stop()
            if old.isRunning():
                old.wait(min(wait_ms, 500))
            if not old.isRunning():
                self._retired_workers.remove(old)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._auto_started:
            self._auto_started = True
            self.start_link()

    def reject(self) -> None:
        self._closing = True
        self._countdown_timer.stop()
        self._stop_active_worker(wait_ms=2000)
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._closing = True
        self._countdown_timer.stop()
        self._stop_active_worker(wait_ms=2000)
        super().closeEvent(event)
