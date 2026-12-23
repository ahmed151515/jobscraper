"""Desktop dialogs — starting with the 3-step first-run OnboardingDialog."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..db import SCHEMA_VERSION
from ..paths import is_data_dir_writable

if TYPE_CHECKING:
    from .app import AppContext


class OnboardingDialog(QDialog):
    """3-step first-run wizard: portable folder check -> Sources -> Filter mode."""

    def __init__(
        self,
        parent: QWidget | None,
        ctx: AppContext,
        *,
        on_open_qr: Callable[[QWidget], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._on_open_qr = on_open_qr
        self._tr = ctx.translator
        self.step = 0
        self._selected_dir = ctx.paths.root

        self.setWindowTitle(self._tr.tr("ob_window_title"))
        self.setMinimumSize(480, 340)
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft
            if self._tr.is_rtl
            else Qt.LayoutDirection.LeftToRight
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)

        self.step_lbl = QLabel()
        self.step_lbl.setObjectName("muted")
        self.title_lbl = QLabel()
        self.title_lbl.setObjectName("h1")
        self.stack = QStackedWidget()

        # Step 1: Portable Data Folder check
        step1 = QWidget()
        l1 = QVBoxLayout(step1)
        l1.setSpacing(10)
        body1 = QLabel(self._tr.tr("ob_step1_body"))
        body1.setWordWrap(True)
        l1.addWidget(body1)

        dir_row = QHBoxLayout()
        self.dir_edit = QLineEdit(str(self._selected_dir))
        self.dir_edit.textChanged.connect(self._on_dir_text_changed)
        choose_btn = QPushButton(self._tr.btn("btn_choose"))
        choose_btn.clicked.connect(self._choose_directory)
        dir_row.addWidget(self.dir_edit, stretch=1)
        dir_row.addWidget(choose_btn)
        l1.addLayout(dir_row)

        self.status_box = QFrame()
        status_lay = QVBoxLayout(self.status_box)
        status_lay.setContentsMargins(10, 8, 10, 8)
        self.status_lbl = QLabel()
        self.status_lbl.setWordWrap(True)
        status_lay.addWidget(self.status_lbl)
        l1.addWidget(self.status_box)
        l1.addStretch()

        # Step 2: Sources opt-in
        step2 = QWidget()
        l2 = QVBoxLayout(step2)
        l2.setSpacing(10)
        body2 = QLabel(self._tr.tr("ob_step2_body"))
        body2.setWordWrap(True)
        l2.addWidget(body2)

        self.wuzzuf_cb = QCheckBox(self._tr.tr("ob_step2_wuzzuf"))
        self.wuzzuf_cb.setChecked(True if ctx.is_fresh_instance else bool(ctx.config.wuzzuf.enabled))
        self.whatsapp_cb = QCheckBox(self._tr.tr("ob_step2_whatsapp"))
        l2.addWidget(self.wuzzuf_cb)
        l2.addWidget(self.whatsapp_cb)

        self.qr_btn = QPushButton(self._tr.btn("ob_step2_qr_btn"))
        self.qr_btn.setEnabled(on_open_qr is not None)
        if on_open_qr is not None:
            self.qr_btn.clicked.connect(lambda: on_open_qr(self))
        l2.addWidget(self.qr_btn)
        l2.addStretch()

        # Step 3: Initial Filter mode
        step3 = QWidget()
        l3 = QVBoxLayout(step3)
        l3.setSpacing(10)
        body3 = QLabel(self._tr.tr("ob_step3_body"))
        body3.setWordWrap(True)
        l3.addWidget(body3)

        self.filter_cb = QComboBox()
        self.filter_cb.addItem(self._tr.tr("ob_mode_ai_cli"), "ai_cli")
        self.filter_cb.addItem(self._tr.tr("ob_mode_ai_api"), "ai_api")
        self.filter_cb.addItem(self._tr.tr("ob_mode_keywords"), "keywords")
        l3.addWidget(self.filter_cb)
        l3.addStretch()

        for page in (step1, step2, step3):
            self.stack.addWidget(page)

        layout.addWidget(self.step_lbl)
        layout.addWidget(self.title_lbl)
        layout.addWidget(self.stack, stretch=1)

        nav = QHBoxLayout()
        self.back_btn = QPushButton(self._tr.btn("btn_back"))
        self.back_btn.clicked.connect(lambda: self._go(-1))
        self.next_btn = QPushButton(self._tr.btn("btn_next"))
        self.next_btn.setObjectName("primaryBtn")
        self.next_btn.clicked.connect(self._advance)
        nav.addWidget(self.back_btn)
        nav.addStretch()
        nav.addWidget(self.next_btn)
        layout.addLayout(nav)

        self._refresh_writability()
        self._render_step()

    def _on_dir_text_changed(self, text: str) -> None:
        cleaned = text.strip()
        if cleaned:
            self._selected_dir = Path(cleaned)
        self._refresh_writability()

    def _choose_directory(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            self._tr.tr("ob_step1_title"),
            str(self._selected_dir),
        )
        if chosen:
            self.dir_edit.setText(chosen)

    def _refresh_writability(self) -> None:
        writable = is_data_dir_writable(self._selected_dir)
        self.status_box.setObjectName("okBox" if writable else "warnBanner")
        self.status_lbl.setObjectName("okText" if writable else "warnText")
        self.status_lbl.setText(
            self._tr.tr("ob_step1_ok", schema=SCHEMA_VERSION)
            if writable
            else self._tr.tr("ob_step1_readonly")
        )
        self.status_box.style().unpolish(self.status_box)
        self.status_box.style().polish(self.status_box)
        self.status_lbl.style().unpolish(self.status_lbl)
        self.status_lbl.style().polish(self.status_lbl)

    def _go(self, delta: int) -> None:
        self.step = max(0, min(2, self.step + delta))
        self._render_step()

    def _advance(self) -> None:
        if self.step == 2:
            self.accept()
            return
        self._go(1)

    def _render_step(self) -> None:
        titles = (
            self._tr.tr("ob_step1_title"),
            self._tr.tr("ob_step2_title"),
            self._tr.tr("ob_step3_title"),
        )
        self.step_lbl.setText(self._tr.tr("ob_step_label", current=self.step + 1, total=3))
        self.title_lbl.setText(titles[self.step])
        self.stack.setCurrentIndex(self.step)
        self.back_btn.setEnabled(self.step > 0)
        self.next_btn.setText(
            self._tr.btn("btn_finish") if self.step == 2 else self._tr.btn("btn_next")
        )

    def selected_data_dir(self) -> Path:
        return self._selected_dir

    def selected_wuzzuf_enabled(self) -> bool:
        return self.wuzzuf_cb.isChecked()

    def selected_whatsapp_opt_in(self) -> bool:
        return self.whatsapp_cb.isChecked()

    def selected_filter_choice(self) -> str:
        return str(self.filter_cb.currentData())

    def result_choices(self) -> dict[str, Any]:
        return {
            "data_dir": str(self._selected_dir),
            "wuzzuf_enabled": self.selected_wuzzuf_enabled(),
            "whatsapp_opt_in": self.selected_whatsapp_opt_in(),
            "filter_mode": self.selected_filter_choice(),
        }
