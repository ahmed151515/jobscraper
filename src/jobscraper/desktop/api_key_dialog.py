"""OS keyring API key management dialog (never echoes secrets)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..config import ConfigError
from ..secrets import (
    api_key_source,
    delete_api_key,
    legacy_secrets_warning,
    save_api_key,
)
from .i18n import Translator

if TYPE_CHECKING:
    from .app import AppContext

def _repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)


def resolve_api_key_source(paths, *, keyring_ops: Any = None) -> tuple[str, str]:
    """Return ``(source, error_message)`` where source is ``environment|keyring|none``."""
    try:
        return api_key_source(paths, backend=keyring_ops), ""
    except ConfigError as exc:
        return "none", str(exc)


class ApiKeyDialog(QDialog):
    """Set or clear the instance_id-scoped OS keyring API key without echoing it."""

    keyChanged = Signal()

    def __init__(
        self,
        ctx: AppContext,
        *,
        keyring_ops: Any = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._keyring_ops = keyring_ops
        self._tr = ctx.translator
        self._source = "none"

        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        self.note_label = QLabel()
        self.note_label.setObjectName("muted")
        self.note_label.setWordWrap(True)
        layout.addWidget(self.note_label)

        # Legacy plain-text secrets.json warning banner
        self.legacy_warn_frame = QFrame()
        self.legacy_warn_frame.setObjectName("warnBanner")
        legacy_lay = QVBoxLayout(self.legacy_warn_frame)
        legacy_lay.setContentsMargins(10, 8, 10, 8)
        self.legacy_warn_label = QLabel()
        self.legacy_warn_label.setObjectName("warnText")
        self.legacy_warn_label.setWordWrap(True)
        legacy_lay.addWidget(self.legacy_warn_label)
        layout.addWidget(self.legacy_warn_frame)

        # Current key source box
        self.status_box = QFrame()
        self.status_box.setObjectName("subtleBox")
        status_lay = QVBoxLayout(self.status_box)
        status_lay.setContentsMargins(10, 8, 10, 8)
        status_lay.setSpacing(4)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        status_lay.addWidget(self.status_label)
        self.env_note_label = QLabel()
        self.env_note_label.setObjectName("muted")
        self.env_note_label.setWordWrap(True)
        status_lay.addWidget(self.env_note_label)
        layout.addWidget(self.status_box)

        # Password-masked input (never populated with stored secret)
        self.key_input = QLineEdit()
        self.key_input.setObjectName("apiKeyInput")
        self.key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_input.returnPressed.connect(self._on_save)
        layout.addWidget(self.key_input)

        # Inline operation feedback banner
        self.feedback_frame = QFrame()
        self.feedback_frame.setObjectName("subtleBox")
        fb_lay = QVBoxLayout(self.feedback_frame)
        fb_lay.setContentsMargins(10, 7, 10, 7)
        self.feedback_label = QLabel()
        self.feedback_label.setWordWrap(True)
        fb_lay.addWidget(self.feedback_label)
        self.feedback_frame.setVisible(False)
        layout.addWidget(self.feedback_frame)

        # Actions
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.clear_btn = QPushButton()
        self.clear_btn.setObjectName("dangerBtn")
        self.clear_btn.clicked.connect(self._on_clear)
        self.save_btn = QPushButton()
        self.save_btn.setObjectName("primaryBtn")
        self.save_btn.clicked.connect(self._on_save)
        self.close_btn = QPushButton()
        self.close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.clear_btn)
        btn_row.addStretch()
        btn_row.addWidget(self.close_btn)
        btn_row.addWidget(self.save_btn)
        layout.addLayout(btn_row)

        self.retranslate_ui(self._tr)
        self.refresh()

    def source_status(self) -> str:
        """Return the last resolved source: ``'environment'``, ``'keyring'``, or ``'none'``."""
        return self._source

    def retranslate_ui(self, translator: Translator) -> None:
        self._tr = translator
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft
            if translator.is_rtl
            else Qt.LayoutDirection.LeftToRight
        )
        self.setWindowTitle(translator.tr("ag_key_dialog_title"))
        self.note_label.setText(translator.tr("ag_key_dialog_note"))
        self.key_input.setPlaceholderText(translator.tr("ag_key_placeholder"))
        self.env_note_label.setText(translator.tr("ag_key_env_override_note"))
        self.save_btn.setText(translator.btn("ag_key_save"))
        self.clear_btn.setText(translator.btn("ag_key_clear"))
        self.close_btn.setText(translator.btn("btn_close"))
        self._render_status()

    def refresh(self) -> None:
        self._source, error = resolve_api_key_source(
            self._ctx.paths, keyring_ops=self._keyring_ops
        )
        self._render_status(error=error)

        legacy_warn = legacy_secrets_warning(self._ctx.paths)
        if legacy_warn:
            self.legacy_warn_label.setText(
                f"{self._tr.tr('st_legacy_secrets_warn')}\n{self._ctx.paths.secrets}"
            )
            self.legacy_warn_frame.setVisible(True)
        else:
            self.legacy_warn_frame.setVisible(False)

    def _render_status(self, *, error: str = "") -> None:
        tr = self._tr
        prefix = tr.tr("ag_key_source_label")
        if error:
            self.status_box.setObjectName("dangerBox")
            self.status_label.setObjectName("dangerText")
            self.status_label.setText(error)
            self.env_note_label.setVisible(False)
        elif self._source == "environment":
            self.status_box.setObjectName("warnBanner")
            self.status_label.setObjectName("warnText")
            self.status_label.setText(f"{prefix} {tr.tr('ag_key_source_env')}")
            self.env_note_label.setVisible(True)
        elif self._source == "keyring":
            self.status_box.setObjectName("okBox")
            self.status_label.setObjectName("okText")
            self.status_label.setText(f"{prefix} {tr.tr('ag_key_source_keyring')}")
            self.env_note_label.setVisible(False)
        else:
            self.status_box.setObjectName("subtleBox")
            self.status_label.setObjectName("muted")
            self.status_label.setText(f"{prefix} {tr.tr('ag_key_source_none')}")
            self.env_note_label.setVisible(False)
        _repolish(self.status_box)
        _repolish(self.status_label)

    def _show_feedback(self, message: str, *, kind: str) -> None:
        box_name = {"ok": "okBox", "warn": "warnBanner", "error": "dangerBox"}.get(
            kind, "subtleBox"
        )
        lbl_name = {"ok": "okText", "warn": "warnText", "error": "dangerText"}.get(
            kind, "muted"
        )
        self.feedback_frame.setObjectName(box_name)
        self.feedback_label.setObjectName(lbl_name)
        self.feedback_label.setText(message)
        self.feedback_frame.setVisible(True)
        _repolish(self.feedback_frame)
        _repolish(self.feedback_label)

    def _on_save(self) -> None:
        value = self.key_input.text().strip()
        if not value:
            self._show_feedback(self._tr.tr("ag_key_empty_warn"), kind="warn")
            return
        try:
            save_api_key(self._ctx.paths, value, backend=self._keyring_ops)
        except ConfigError as exc:
            self._show_feedback(str(exc), kind="error")
            return
        finally:
            self.key_input.clear()
        self.refresh()
        self._show_feedback(self._tr.tr("ag_key_saved"), kind="ok")
        self.keyChanged.emit()

    def _on_clear(self) -> None:
        self.key_input.clear()
        try:
            delete_api_key(self._ctx.paths, backend=self._keyring_ops)
        except ConfigError as exc:
            self._show_feedback(str(exc), kind="error")
            return
        self.refresh()
        self._show_feedback(self._tr.tr("ag_key_cleared"), kind="ok")
        self.keyChanged.emit()
