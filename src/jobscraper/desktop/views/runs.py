"""Runs history tables, live streaming console, cancellation, and log tail viewer."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...status import read_log_tail
from ..i18n import Translator, ltri
from ..run_error_dialog import RunErrorDialog
from ..widgets import FlowLayout, make_scroll_page, make_section_card

if TYPE_CHECKING:
    from ..app import AppContext

_MAX_LIVE_LINES = 2000
_LOG_TAIL_LINES = 300


def _fmt_time(value: Any) -> str:
    if not value:
        return ltri("—")
    try:
        text = datetime.fromtimestamp(int(value)).astimezone().strftime("%Y-%m-%d %H:%M:%S")
        return ltri(text)
    except (TypeError, ValueError, OSError):
        return ltri(str(value))


def _fmt_duration(run: dict[str, Any]) -> str:
    started = run.get("started_at")
    finished = run.get("finished_at")
    if not started or not finished:
        return ltri("—")
    try:
        elapsed = max(0, int(finished) - int(started))
    except (TypeError, ValueError):
        return ltri("—")
    mins, secs = divmod(elapsed, 60)
    return ltri(f"{mins}m {secs:02d}s" if mins else f"{secs}s")


def _format_fetch_summary(run: dict[str, Any]) -> str:
    sources = run.get("sources") if isinstance(run.get("sources"), dict) else {}
    parts: list[str] = []

    wa = sources.get("whatsapp")
    if isinstance(wa, dict):
        ch_ok = int(wa.get("channels_ok", run.get("channels_ok", 0)) or 0)
        ch_fail = int(wa.get("channels_failed", run.get("channels_failed", 0)) or 0)
        wa_new = int(wa.get("new", 0) or 0)
        parts.append(f"WhatsApp: {ltri(f'{ch_ok} ok / {ch_fail} fail · +{wa_new}')}")
    elif int(run.get("channels_total", 0) or 0) > 0:
        ch_ok = int(run.get("channels_ok", 0) or 0)
        ch_fail = int(run.get("channels_failed", 0) or 0)
        parts.append(f"WhatsApp: {ltri(f'{ch_ok} ok / {ch_fail} fail')}")

    wz = sources.get("wuzzuf")
    if isinstance(wz, dict):
        wz_new = int(wz.get("new", 0) or 0)
        wz_skip = int(wz.get("skipped_seen", 0) or 0)
        wz_filt = int(wz.get("filtered_out", 0) or 0)
        parts.append(
            f"Wuzzuf: {ltri(f'new={wz_new} skipped_seen={wz_skip} filtered_out={wz_filt}')}"
        )

    for key in sorted(sources):
        if key in ("whatsapp", "wuzzuf"):
            continue
        entry = sources.get(key)
        if isinstance(entry, dict):
            n_new = int(entry.get("new", 0) or 0)
            ok_txt = "ok" if entry.get("ok", True) else "fail"
            parts.append(f"{ltri(key)}: {ltri(f'{ok_txt} · +{n_new}')}")

    if not parts:
        new_posts = int(run.get("new_posts", 0) or 0)
        parts.append(ltri(f"+{new_posts} new"))
    return " · ".join(parts)


def _format_classify_backend(run: dict[str, Any]) -> str:
    backend = str(run.get("backend") or "—")
    model = str(run.get("model") or "—")
    return ltri(f"{backend} / {model}")


def _format_classify_counts(run: dict[str, Any]) -> str:
    total = int(run.get("total", 0) or 0)
    matched = int(run.get("matched", 0) or 0)
    rejected = int(run.get("rejected", 0) or 0)
    failed = int(run.get("failed", 0) or 0)
    return ltri(f"{total} total · {matched} ok · {rejected} rej · {failed} fail")


def _format_event_line(event: dict[str, Any]) -> str:
    stamp = datetime.now().strftime("%H:%M:%S")
    kind = str(event.get("kind") or "event")
    phase = str(event.get("phase") or "")
    message = str(event.get("message") or "")
    tag = f"{kind}:{phase}" if phase else kind
    line = f"[{stamp}] [{tag}] {message}" if message else f"[{stamp}] [{tag}]"
    data = event.get("data")
    if isinstance(data, dict) and data.get("error") and str(data["error"]) not in message:
        line += f" — {data['error']}"
    return line


def _configure_table(table: QTableWidget) -> None:
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.verticalHeader().setVisible(False)
    table.setAlternatingRowColors(False)
    table.setMinimumHeight(140)
    header = table.horizontalHeader()
    header.setStretchLastSection(True)
    header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)


class RunsConsoleView(QWidget):
    """Runs history tables + live streaming console + bounded log tail viewer."""

    stopRequested = Signal()

    def __init__(self, ctx: AppContext, *, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._translator: Translator = ctx.translator
        self._fetch_runs: list[dict[str, Any]] = []
        self._classify_runs: list[dict[str, Any]] = []
        self._live_lines: list[str] = []
        self._running = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(12)

        # Header + toolbar
        header_row = QHBoxLayout()
        self.heading_lbl = QLabel()
        self.heading_lbl.setObjectName("h1")
        header_row.addWidget(self.heading_lbl, stretch=1)

        self.run_state_lbl = QLabel()
        self.run_state_lbl.setObjectName("muted")
        header_row.addWidget(self.run_state_lbl)
        layout.addLayout(header_row)

        action_wrap = QWidget()
        action_flow = FlowLayout(action_wrap, margin=0, spacing=8)
        self.refresh_btn = QPushButton()
        self.refresh_btn.setObjectName("runsRefreshBtn")
        self.refresh_btn.clicked.connect(self.refresh)
        action_flow.addWidget(self.refresh_btn)

        self.stop_btn = QPushButton()
        self.stop_btn.setObjectName("dangerBtn")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stopRequested.emit)
        action_flow.addWidget(self.stop_btn)

        self.open_logs_btn = QPushButton()
        self.open_logs_btn.setObjectName("openLogsBtn")
        self.open_logs_btn.clicked.connect(self._open_logs_folder)
        action_flow.addWidget(self.open_logs_btn)
        layout.addWidget(action_wrap)

        self.hint_lbl = QLabel()
        self.hint_lbl.setObjectName("muted")
        self.hint_lbl.setWordWrap(True)
        layout.addWidget(self.hint_lbl)

        # Fetch runs card
        fetch_card, fetch_lay = make_section_card()
        self.fetch_title_lbl = QLabel()
        self.fetch_title_lbl.setObjectName("h2")
        fetch_lay.addWidget(self.fetch_title_lbl)

        self.fetch_table = QTableWidget(0, 4)
        self.fetch_table.setObjectName("fetchRunsTable")
        _configure_table(self.fetch_table)
        self.fetch_table.cellClicked.connect(self._on_fetch_row_clicked)
        fetch_lay.addWidget(self.fetch_table)
        layout.addWidget(fetch_card)

        # Classify runs card
        cls_card, cls_lay = make_section_card()
        self.classify_title_lbl = QLabel()
        self.classify_title_lbl.setObjectName("h2")
        cls_lay.addWidget(self.classify_title_lbl)

        self.classify_table = QTableWidget(0, 5)
        self.classify_table.setObjectName("classifyRunsTable")
        _configure_table(self.classify_table)
        self.classify_table.cellClicked.connect(self._on_classify_row_clicked)
        cls_lay.addWidget(self.classify_table)
        layout.addWidget(cls_card)

        # Live console & logs card
        con_card, con_lay = make_section_card()
        self.console_title_lbl = QLabel()
        self.console_title_lbl.setObjectName("h2")
        con_lay.addWidget(self.console_title_lbl)

        ctrl_wrap = QWidget()
        ctrl_flow = FlowLayout(ctrl_wrap, margin=0, spacing=8)

        self.log_src_lbl = QLabel()
        self.log_src_lbl.setObjectName("muted")
        ctrl_flow.addWidget(self.log_src_lbl)

        self.log_selector = QComboBox()
        self.log_selector.setObjectName("logSourceSelector")
        self.log_selector.addItem("Live Stream", "live")
        self.log_selector.addItem("jobscraper.log", "jobscraper.log")
        self.log_selector.addItem("console-output.log", "console-output.log")
        self.log_selector.currentIndexChanged.connect(self._on_log_source_changed)
        ctrl_flow.addWidget(self.log_selector)

        self.autoscroll_cb = QCheckBox()
        self.autoscroll_cb.setObjectName("autoscrollCheckbox")
        self.autoscroll_cb.setChecked(True)
        ctrl_flow.addWidget(self.autoscroll_cb)

        self.clear_btn = QPushButton()
        self.clear_btn.setObjectName("clearConsoleBtn")
        self.clear_btn.clicked.connect(self._clear_console)
        ctrl_flow.addWidget(self.clear_btn)
        con_lay.addWidget(ctrl_wrap)

        mono = QFont("Consolas")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(10)

        self.console_edit = QPlainTextEdit()
        self.console_edit.setObjectName("liveConsole")
        self.console_edit.setReadOnly(True)
        self.console_edit.setFont(mono)
        self.console_edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.console_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.console_edit.setMinimumHeight(210)
        con_lay.addWidget(self.console_edit)
        layout.addWidget(con_card)

        layout.addStretch()
        outer.addWidget(make_scroll_page(inner))

        self.retranslate_ui(self._translator)
        self.refresh()

    def _current_log_source(self) -> str:
        data = self.log_selector.currentData()
        return str(data) if data else "live"

    def refresh(self) -> None:
        """Reload recent Fetch and Classify runs from SQLite and refresh active log tail."""
        self._fetch_runs = self.ctx.db.list_fetch_runs(limit=50)
        self._classify_runs = self.ctx.db.list_classify_runs(limit=50)
        self._populate_fetch_table()
        self._populate_classify_table()
        if self._current_log_source() != "live":
            self._load_log_tail(self._current_log_source())

    def _populate_fetch_table(self) -> None:
        self.fetch_table.setRowCount(len(self._fetch_runs))
        for row, run in enumerate(self._fetch_runs):
            status = ltri(str(run.get("status") or "—"))
            values = (
                _fmt_time(run.get("started_at")),
                _fmt_duration(run),
                status,
                _format_fetch_summary(run),
            )
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                self.fetch_table.setItem(row, col, item)
        self.fetch_table.resizeColumnsToContents()
        self.fetch_table.horizontalHeader().setStretchLastSection(True)

    def _populate_classify_table(self) -> None:
        self.classify_table.setRowCount(len(self._classify_runs))
        for row, run in enumerate(self._classify_runs):
            status = ltri(str(run.get("status") or "—"))
            values = (
                _fmt_time(run.get("started_at")),
                _fmt_duration(run),
                status,
                _format_classify_backend(run),
                _format_classify_counts(run),
            )
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                self.classify_table.setItem(row, col, item)
        self.classify_table.resizeColumnsToContents()
        self.classify_table.horizontalHeader().setStretchLastSection(True)

    def append_event(self, event: dict[str, Any]) -> None:
        """Append a structured Fetch/Classify ``on_event`` payload to the console."""
        self.append_line(_format_event_line(event))

    def append_line(self, text: str) -> None:
        """Append a raw text line to the live stream buffer and console (if active)."""
        self._live_lines.append(str(text))
        if len(self._live_lines) > _MAX_LIVE_LINES:
            self._live_lines = self._live_lines[-_MAX_LIVE_LINES:]
        if self._current_log_source() != "live":
            return
        self.console_edit.appendPlainText(str(text))
        if self.autoscroll_cb.isChecked():
            bar = self.console_edit.verticalScrollBar()
            bar.setValue(bar.maximum())

    def set_running(self, running: bool) -> None:
        """Update running indicator and Stop Run button enablement."""
        self._running = bool(running)
        self.stop_btn.setEnabled(self._running)
        self._update_run_state_label()

    def _update_run_state_label(self) -> None:
        key = "runs_running_status" if self._running else "runs_idle_status"
        self.run_state_lbl.setText(self._translator.tr(key))

    def _clear_console(self) -> None:
        if self._current_log_source() == "live":
            self._live_lines.clear()
        self.console_edit.clear()

    def _on_log_source_changed(self, _index: int) -> None:
        source = self._current_log_source()
        if source == "live":
            self.console_edit.setPlainText("\n".join(self._live_lines))
            if self.autoscroll_cb.isChecked():
                bar = self.console_edit.verticalScrollBar()
                bar.setValue(bar.maximum())
        else:
            self._load_log_tail(source)

    def _load_log_tail(self, filename: str) -> None:
        path = self.ctx.paths.logs / filename
        tail = read_log_tail(path, lines=_LOG_TAIL_LINES)
        if not tail:
            tail = self._translator.tr("runs_log_empty")
        self.console_edit.setPlainText(tail)
        if self.autoscroll_cb.isChecked():
            bar = self.console_edit.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _open_logs_folder(self) -> None:
        logs_dir = self.ctx.paths.logs
        if not logs_dir.exists() and not self.ctx.read_only:
            try:
                logs_dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(logs_dir.resolve())))

    def _on_fetch_row_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._fetch_runs):
            dlg = RunErrorDialog(
                self._fetch_runs[row], "fetch", self._translator, parent=self
            )
            dlg.exec()

    def _on_classify_row_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._classify_runs):
            dlg = RunErrorDialog(
                self._classify_runs[row], "classify", self._translator, parent=self
            )
            dlg.exec()

    def retranslate_ui(self, translator: Translator) -> None:
        """Apply updated language catalog and RTL/LTR layout direction live."""
        self._translator = translator
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft
            if translator.is_rtl
            else Qt.LayoutDirection.LeftToRight
        )
        self.heading_lbl.setText(translator.tr("runs_heading"))
        self.refresh_btn.setText(translator.btn("btn_refresh"))
        self.stop_btn.setText(translator.btn("runs_btn_stop"))
        self.open_logs_btn.setText(translator.btn("runs_btn_logs"))
        self.hint_lbl.setText(translator.tr("runs_hint_click_row"))
        self.fetch_title_lbl.setText(translator.tr("runs_table_fetch"))
        self.classify_title_lbl.setText(translator.tr("runs_table_classify"))
        self.console_title_lbl.setText(translator.tr("runs_console_heading"))
        self.log_src_lbl.setText(translator.tr("runs_log_source"))
        self.autoscroll_cb.setText(translator.btn("runs_autoscroll"))
        self.clear_btn.setText(translator.btn("btn_clear"))

        self.fetch_table.setHorizontalHeaderLabels(
            [
                translator.tr("runs_col_started"),
                translator.tr("runs_col_duration"),
                translator.tr("runs_col_status"),
                translator.tr("runs_col_summary"),
            ]
        )
        self.classify_table.setHorizontalHeaderLabels(
            [
                translator.tr("runs_col_started"),
                translator.tr("runs_col_duration"),
                translator.tr("runs_col_status"),
                translator.tr("runs_col_backend"),
                translator.tr("runs_col_counts"),
            ]
        )

        # Keep combo selection intact while retranslating item labels.
        idx_live = self.log_selector.findData("live")
        if idx_live >= 0:
            self.log_selector.setItemText(idx_live, translator.tr("runs_log_live"))
        idx_app = self.log_selector.findData("jobscraper.log")
        if idx_app >= 0:
            self.log_selector.setItemText(idx_app, translator.tr("runs_log_app"))
        idx_con = self.log_selector.findData("console-output.log")
        if idx_con >= 0:
            self.log_selector.setItemText(idx_con, translator.tr("runs_log_console"))

        self._update_run_state_label()
