"""Dialog displaying full untruncated run errors and per-Source JSON summary."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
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

from .i18n import Translator, ltri


def _format_timestamp(value: Any) -> str:
    if not value:
        return "—"
    try:
        return datetime.fromtimestamp(int(value)).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, OSError):
        return str(value)


def _format_duration(run_data: dict[str, Any]) -> str:
    started = run_data.get("started_at")
    finished = run_data.get("finished_at")
    if not started or not finished:
        return "—"
    try:
        elapsed = max(0, int(finished) - int(started))
    except (TypeError, ValueError):
        return "—"
    mins, secs = divmod(elapsed, 60)
    return f"{mins}m {secs:02d}s" if mins else f"{secs}s"


def _extract_sources_json(run_data: dict[str, Any]) -> str:
    sources = run_data.get("sources")
    if sources is None:
        raw = run_data.get("sources_json")
        if raw:
            try:
                sources = json.loads(str(raw))
            except (TypeError, ValueError):
                return str(raw)
    if sources is None:
        return "{}"
    if isinstance(sources, str):
        try:
            sources = json.loads(sources)
        except ValueError:
            return sources
    return json.dumps(sources, indent=2, ensure_ascii=False, sort_keys=True)


class RunErrorDialog(QDialog):
    """Modal inspection dialog for a Fetch or Classify run record."""

    def __init__(
        self,
        run_data: dict[str, Any],
        kind: str,
        translator: Translator,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._run_data = dict(run_data)
        self._kind = kind
        self._translator = translator

        self.setObjectName("runErrorDialog")
        self.setWindowTitle(translator.tr("runs_error_title"))
        self.setMinimumSize(560, 420)
        self.resize(680, 500)
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft
            if translator.is_rtl
            else Qt.LayoutDirection.LeftToRight
        )

        mono = QFont("Consolas")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(10)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        kind_key = "runs_kind_classify" if kind == "classify" else "runs_kind_fetch"
        kind_label = translator.tr(kind_key)
        run_id = self._run_data.get("id", "?")
        status = str(self._run_data.get("status") or "unknown")
        started = _format_timestamp(self._run_data.get("started_at"))
        duration = _format_duration(self._run_data)

        header = QLabel(
            f"{kind_label} {ltri(f'#{run_id}')} · {ltri(status)} · "
            f"{ltri(started)} ({ltri(duration)})"
        )
        header.setObjectName("h2")
        header.setWordWrap(True)
        layout.addWidget(header)

        if kind == "classify":
            backend = str(self._run_data.get("backend") or "—")
            model = str(self._run_data.get("model") or "—")
            meta_lbl = QLabel(f"{ltri(f'{backend} / {model}')}")
            meta_lbl.setObjectName("muted")
            meta_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(meta_lbl)

        raw_error = self._run_data.get("error")
        self._error_text = (
            str(raw_error) if raw_error else translator.tr("runs_error_none")
        )
        err_label = QLabel(translator.tr("runs_error_label"))
        err_label.setObjectName("muted")
        layout.addWidget(err_label)

        self.error_edit = QPlainTextEdit()
        self.error_edit.setObjectName("runErrorText")
        self.error_edit.setReadOnly(True)
        self.error_edit.setFont(mono)
        self.error_edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.error_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.error_edit.setPlainText(self._error_text)
        layout.addWidget(self.error_edit, stretch=1)

        self._sources_text = _extract_sources_json(self._run_data)
        src_label = QLabel(translator.tr("runs_sources_label"))
        src_label.setObjectName("muted")
        layout.addWidget(src_label)

        self.sources_edit = QPlainTextEdit()
        self.sources_edit.setObjectName("runSourcesJson")
        self.sources_edit.setReadOnly(True)
        self.sources_edit.setFont(mono)
        self.sources_edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.sources_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.sources_edit.setPlainText(self._sources_text)
        layout.addWidget(self.sources_edit, stretch=1)

        footer = QHBoxLayout()
        self.copy_status_lbl = QLabel("")
        self.copy_status_lbl.setObjectName("okText")
        footer.addWidget(self.copy_status_lbl)
        footer.addStretch()

        self.copy_btn = QPushButton(translator.btn("runs_error_copy_btn"))
        self.copy_btn.setObjectName("copyRunErrorBtn")
        self.copy_btn.clicked.connect(self._copy_details)
        footer.addWidget(self.copy_btn)

        self.close_btn = QPushButton(translator.btn("btn_close"))
        self.close_btn.setObjectName("primaryBtn")
        self.close_btn.clicked.connect(self.accept)
        footer.addWidget(self.close_btn)
        layout.addLayout(footer)

    def _copy_details(self) -> None:
        payload = (
            f"Error:\n{self._error_text}\n\n"
            f"Sources JSON:\n{self._sources_text}"
        )
        app = QApplication.instance()
        if app is not None and app.clipboard() is not None:
            app.clipboard().setText(payload)
        self.copy_status_lbl.setText(self._translator.tr("btn_copied"))
