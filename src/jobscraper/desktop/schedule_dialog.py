"""Read-only monospace modal displaying the native OS schedule plan."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .i18n import Translator


class SchedulePlanDialog(QDialog):
    """Read-only copyable viewer for PowerShell/XML or systemd unit + cron line."""

    def __init__(
        self,
        plan_text: str,
        translator: Translator,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._plan_text = plan_text
        self._translator = translator

        self.setMinimumSize(540, 360)
        self.resize(680, 440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        self.title_lbl = QLabel()
        self.title_lbl.setObjectName("h2")
        layout.addWidget(self.title_lbl)

        self.plan_edit = QPlainTextEdit()
        self.plan_edit.setObjectName("schedulePlanEdit")
        self.plan_edit.setReadOnly(True)
        self.plan_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.plan_edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        self.plan_edit.setFont(mono)
        self.plan_edit.setPlainText(self._plan_text)
        layout.addWidget(self.plan_edit, stretch=1)

        footer = QHBoxLayout()
        footer.setSpacing(8)

        self.copied_lbl = QLabel()
        self.copied_lbl.setObjectName("okText")
        self.copied_lbl.setVisible(False)
        footer.addWidget(self.copied_lbl)

        footer.addStretch()

        self.btn_copy = QPushButton()
        self.btn_copy.setObjectName("primaryBtn")
        self.btn_copy.clicked.connect(self._copy_plan)
        footer.addWidget(self.btn_copy)

        self.btn_close = QPushButton()
        self.btn_close.clicked.connect(self.accept)
        footer.addWidget(self.btn_close)

        layout.addLayout(footer)
        self.retranslate_ui(translator)

    @property
    def plan_text(self) -> str:
        return self._plan_text

    def set_plan_text(self, plan_text: str) -> None:
        self._plan_text = plan_text
        self.plan_edit.setPlainText(plan_text)
        self.copied_lbl.setVisible(False)

    def _copy_plan(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._plan_text)
        self.copied_lbl.setVisible(True)

    def retranslate_ui(self, translator: Translator) -> None:
        self._translator = translator
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft
            if translator.is_rtl
            else Qt.LayoutDirection.LeftToRight
        )
        self.setWindowTitle(translator.tr("sc_plan_title"))
        self.title_lbl.setText(translator.tr("sc_plan_title"))
        self.copied_lbl.setText(translator.tr("btn_copied"))
        self.btn_copy.setText(translator.btn("sc_btn_copy_plan"))
        self.btn_close.setText(translator.btn("btn_close"))
