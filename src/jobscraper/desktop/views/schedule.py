"""Native OS Schedule manager view (Task Scheduler / systemd --user)."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any, Callable, Mapping

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ... import scheduler as _default_scheduler
from ...config import Config, ConfigError
from ...scheduler import ScheduleStatus
from ..i18n import Translator, ltri
from ..schedule_dialog import SchedulePlanDialog
from ..widgets import FlowLayout, make_scroll_page, make_section_card
from ..workers import WorkerRunner

if TYPE_CHECKING:
    from ..app import AppContext

_MIN_INTERVAL = 5
_MAX_INTERVAL = 1440


class _SchedulerOpsAdapter:
    """Normalize dict, custom object, or default ``jobscraper.scheduler`` module."""

    def __init__(self, ops: Any = None) -> None:
        self._ops = ops

    def _resolve(self, name: str, fallback: Callable[..., Any]) -> Callable[..., Any]:
        if self._ops is None:
            return fallback
        if isinstance(self._ops, Mapping):
            fn = self._ops.get(name)
            return fn if callable(fn) else fallback
        fn = getattr(self._ops, name, None)
        return fn if callable(fn) else fallback

    def get_status(self, paths, config: Config) -> ScheduleStatus:
        fn = self._resolve("get_status", _default_scheduler.get_schedule_status)
        return fn(paths, config)

    def install(self, paths, config: Config) -> str:
        fn = self._resolve("install", _default_scheduler.install)
        return fn(paths, config)

    def remove(self, paths) -> str:
        fn = self._resolve("remove", _default_scheduler.remove)
        return fn(paths)

    def print_plan(self, paths, config: Config) -> str:
        fn = self._resolve("print_plan", _default_scheduler.print_plan)
        return fn(paths, config)


def _snapshot_config(cfg: Config) -> Config:
    return Config.from_dict(cfg.to_dict())


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class ScheduleView(QWidget):
    """OS Schedule tab managing native Task Scheduler / systemd --user timer."""

    statusChanged = Signal(object)

    def __init__(
        self,
        ctx: AppContext,
        *,
        runner: WorkerRunner | None = None,
        scheduler_ops: Any = None,
        on_status_changed: Callable[[ScheduleStatus], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._translator: Translator = ctx.translator
        self._runner = runner if runner is not None else WorkerRunner(self)
        self._owns_runner = runner is None
        self._ops = _SchedulerOpsAdapter(scheduler_ops)
        self._on_status_changed = on_status_changed
        self._status: ScheduleStatus | None = None
        self._busy = False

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
        self.heading_lbl.setWordWrap(True)
        header.addWidget(self.heading_lbl, stretch=1)

        self.btn_refresh = QPushButton()
        self.btn_refresh.setObjectName("scheduleRefreshBtn")
        self.btn_refresh.clicked.connect(self.refresh)
        header.addWidget(self.btn_refresh)
        lay.addLayout(header)

        # Error banner
        self.error_banner = QFrame()
        self.error_banner.setObjectName("dangerBox")
        err_lay = QHBoxLayout(self.error_banner)
        err_lay.setContentsMargins(12, 8, 12, 8)
        err_lay.setSpacing(8)
        self.error_lbl = QLabel()
        self.error_lbl.setObjectName("dangerText")
        self.error_lbl.setWordWrap(True)
        err_lay.addWidget(self.error_lbl, stretch=1)
        self.error_banner.setVisible(False)
        lay.addWidget(self.error_banner)

        # Info / success banner
        self.info_banner = QFrame()
        self.info_banner.setObjectName("okBox")
        info_lay = QHBoxLayout(self.info_banner)
        info_lay.setContentsMargins(12, 8, 12, 8)
        info_lay.setSpacing(8)
        self.info_lbl = QLabel()
        self.info_lbl.setObjectName("okText")
        self.info_lbl.setWordWrap(True)
        info_lay.addWidget(self.info_lbl, stretch=1)
        self.info_banner.setVisible(False)
        lay.addWidget(self.info_banner)

        # Moved portable path mismatch banner
        self.path_mismatch_banner = QFrame()
        self.path_mismatch_banner.setObjectName("warnBanner")
        pm_lay = QHBoxLayout(self.path_mismatch_banner)
        pm_lay.setContentsMargins(12, 8, 12, 8)
        pm_lay.setSpacing(10)
        self.path_mismatch_lbl = QLabel()
        self.path_mismatch_lbl.setObjectName("warnText")
        self.path_mismatch_lbl.setWordWrap(True)
        self.btn_repair = QPushButton()
        self.btn_repair.setObjectName("primaryBtn")
        self.btn_repair.clicked.connect(self._on_repair_clicked)
        pm_lay.addWidget(self.path_mismatch_lbl, stretch=1)
        pm_lay.addWidget(self.btn_repair)
        self.path_mismatch_banner.setVisible(False)
        lay.addWidget(self.path_mismatch_banner)

        # Interval mismatch banner
        self.interval_mismatch_banner = QFrame()
        self.interval_mismatch_banner.setObjectName("warnBanner")
        im_lay = QHBoxLayout(self.interval_mismatch_banner)
        im_lay.setContentsMargins(12, 8, 12, 8)
        im_lay.setSpacing(10)
        self.interval_mismatch_lbl = QLabel()
        self.interval_mismatch_lbl.setObjectName("warnText")
        self.interval_mismatch_lbl.setWordWrap(True)
        self.btn_apply_interval_banner = QPushButton()
        self.btn_apply_interval_banner.setObjectName("scheduleBannerApplyBtn")
        self.btn_apply_interval_banner.clicked.connect(self._on_install_clicked)
        im_lay.addWidget(self.interval_mismatch_lbl, stretch=1)
        im_lay.addWidget(self.btn_apply_interval_banner)
        self.interval_mismatch_banner.setVisible(False)
        lay.addWidget(self.interval_mismatch_banner)

        # Main status & controls card
        card, card_lay = make_section_card()
        self.card_heading_lbl = QLabel()
        self.card_heading_lbl.setObjectName("h2")
        self.card_heading_lbl.setWordWrap(True)
        card_lay.addWidget(self.card_heading_lbl)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)

        self._field_labels: dict[str, QLabel] = {}
        self._value_labels: dict[str, QLabel] = {}
        fields = (
            ("status", "sc_field_status"),
            ("platform", "sc_field_platform"),
            ("exe", "sc_field_exe"),
            ("data_dir", "sc_field_data_dir"),
            ("installed_interval", "sc_field_installed_interval"),
            ("config_interval", "sc_field_config_interval"),
            ("last_run", "sc_field_last_run"),
            ("exit_code", "sc_field_exit_code"),
            ("next_run", "sc_field_next_run"),
        )
        for row, (key, i18n_key) in enumerate(fields):
            lbl = QLabel()
            lbl.setObjectName("muted")
            lbl.setProperty("i18n_key", i18n_key)
            val = QLabel("—")
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            if key == "status":
                val.setObjectName("muted")
            grid.addWidget(lbl, row, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(val, row, 1, Qt.AlignmentFlag.AlignTop)
            self._field_labels[key] = lbl
            self._value_labels[key] = val

        self.status_badge_lbl = self._value_labels["status"]
        self.val_platform = self._value_labels["platform"]
        self.val_exe = self._value_labels["exe"]
        self.val_data_dir = self._value_labels["data_dir"]
        self.val_installed_interval = self._value_labels["installed_interval"]
        self.val_config_interval = self._value_labels["config_interval"]
        self.val_last_run = self._value_labels["last_run"]
        self.val_last_result = self._value_labels["exit_code"]
        self.val_next_run = self._value_labels["next_run"]
        card_lay.addLayout(grid)

        # Interval editor row
        interval_row = QHBoxLayout()
        interval_row.setSpacing(8)
        self.lbl_interval = QLabel()
        self.interval_spin = QSpinBox()
        self.interval_spin.setObjectName("scheduleIntervalSpin")
        self.interval_spin.setRange(_MIN_INTERVAL, _MAX_INTERVAL)
        self.interval_spin.setValue(
            max(_MIN_INTERVAL, min(_MAX_INTERVAL, int(ctx.config.fetch_interval_minutes)))
        )
        self.btn_save_interval = QPushButton()
        self.btn_save_interval.setObjectName("scheduleSaveIntervalBtn")
        self.btn_save_interval.clicked.connect(self._on_save_interval_clicked)
        interval_row.addWidget(self.lbl_interval)
        interval_row.addWidget(self.interval_spin)
        interval_row.addWidget(self.btn_save_interval)
        interval_row.addStretch()
        card_lay.addSpacing(4)
        card_lay.addLayout(interval_row)

        # Action buttons row (wrapping FlowLayout for 640px responsiveness)
        actions_wrap = QWidget()
        actions_flow = FlowLayout(actions_wrap, margin=0, spacing=8)
        self.btn_install = QPushButton()
        self.btn_install.setObjectName("primaryBtn")
        self.btn_install.clicked.connect(self._on_install_clicked)

        self.btn_view_plan = QPushButton()
        self.btn_view_plan.setObjectName("scheduleViewPlanBtn")
        self.btn_view_plan.clicked.connect(self._on_view_plan_clicked)

        self.btn_remove = QPushButton()
        self.btn_remove.setObjectName("dangerBtn")
        self.btn_remove.clicked.connect(self._on_remove_clicked)

        actions_flow.addWidget(self.btn_install)
        actions_flow.addWidget(self.btn_view_plan)
        actions_flow.addWidget(self.btn_remove)
        card_lay.addSpacing(4)
        card_lay.addWidget(actions_wrap)

        lay.addWidget(card)
        lay.addStretch()

        self.scroll = make_scroll_page(self.inner)
        outer.addWidget(self.scroll)

        self.retranslate_ui(self._translator)
        self._update_controls()
        self.refresh()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def current_status(self) -> ScheduleStatus | None:
        return self._status

    def is_busy(self) -> bool:
        return self._busy

    def refresh(self) -> None:
        """Fetch live OS schedule status on a background worker thread."""
        if self._busy:
            return
        self._clear_error()
        self._set_busy(True)
        paths = self.ctx.paths
        cfg = _snapshot_config(self.ctx.config)

        self._runner.start(
            lambda _cancel, _emit: self._ops.get_status(paths, cfg),
            name="schedule-status",
            on_result=self._handle_status_result,
            on_error=self._handle_error,
            on_finished=lambda: self._set_busy(False),
        )

    def retranslate_ui(self, translator: Translator) -> None:
        """Update all visible labels and layout direction for EN/AR."""
        self._translator = translator
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft
            if translator.is_rtl
            else Qt.LayoutDirection.LeftToRight
        )
        self.heading_lbl.setText(translator.tr("sc_heading"))
        self.card_heading_lbl.setText(translator.tr("sc_card_heading"))
        self.btn_refresh.setText(translator.btn("btn_refresh"))
        self.btn_repair.setText(translator.btn("sc_btn_repair"))
        self.btn_apply_interval_banner.setText(translator.btn("sc_btn_install"))
        self.lbl_interval.setText(translator.tr("sc_field_interval"))
        self.btn_save_interval.setText(translator.btn("sc_btn_save_interval"))
        self.btn_install.setText(translator.btn("sc_btn_install"))
        self.btn_view_plan.setText(translator.btn("sc_btn_view_plan"))
        self.btn_remove.setText(translator.btn("sc_btn_remove"))

        for lbl in self._field_labels.values():
            key = str(lbl.property("i18n_key"))
            lbl.setText(translator.tr(key))

        self._render_status()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._update_controls()

    def _update_controls(self) -> None:
        installed = bool(self._status and self._status.installed)
        ro = bool(self.ctx.read_only)
        enabled = not self._busy
        self.btn_refresh.setEnabled(enabled)
        self.btn_view_plan.setEnabled(enabled)
        self.interval_spin.setEnabled(enabled and not ro)
        self.btn_save_interval.setEnabled(enabled and not ro)
        self.btn_install.setEnabled(enabled and not ro)
        self.btn_apply_interval_banner.setEnabled(enabled and not ro)
        self.btn_repair.setEnabled(enabled and not ro)
        self.btn_remove.setEnabled(enabled and not ro and installed)

    def _show_error(self, message: str) -> None:
        self.info_banner.setVisible(False)
        self.error_lbl.setText(
            self._translator.tr("sc_error_prefix", error=message)
        )
        self.error_banner.setVisible(True)

    def _clear_error(self) -> None:
        self.error_banner.setVisible(False)

    def _show_info(self, message: str) -> None:
        self.error_banner.setVisible(False)
        self.info_lbl.setText(message)
        self.info_banner.setVisible(True)

    def _handle_status_result(self, status: ScheduleStatus) -> None:
        self._status = status
        self._render_status()
        self._update_controls()
        self.statusChanged.emit(status)
        if self._on_status_changed is not None:
            self._on_status_changed(status)

    def _handle_error(self, message: str) -> None:
        self._show_error(message)

    def _fmt_interval(self, minutes: int | None) -> str:
        if minutes is None:
            return self._translator.tr("sc_value_none")
        return ltri(self._translator.tr("sc_interval_minutes_fmt", minutes=minutes))

    def _fmt_opt(self, value: str | None) -> str:
        if not value:
            return self._translator.tr("sc_value_none")
        return ltri(str(value))

    def _render_status(self) -> None:
        tr = self._translator
        st = self._status
        cfg_interval = self.ctx.config.fetch_interval_minutes

        if st is None:
            self.status_badge_lbl.setText(tr.tr("sc_loading"))
            self.status_badge_lbl.setObjectName("muted")
            _repolish(self.status_badge_lbl)
            self.val_platform.setText(tr.tr("sc_value_none"))
            self.val_exe.setText(tr.tr("sc_value_none"))
            self.val_data_dir.setText(tr.tr("sc_value_none"))
            self.val_installed_interval.setText(tr.tr("sc_value_none"))
            self.val_config_interval.setText(self._fmt_interval(cfg_interval))
            self.val_last_run.setText(tr.tr("sc_value_none"))
            self.val_last_result.setText(tr.tr("sc_value_none"))
            self.val_next_run.setText(tr.tr("sc_value_none"))
            self.path_mismatch_banner.setVisible(False)
            self.interval_mismatch_banner.setVisible(False)
            return

        if not st.installed:
            state_text = tr.tr("sc_status_missing")
            state_obj = "muted"
        elif st.interval_mismatch or st.path_mismatch:
            state_text = tr.tr("sc_status_mismatch")
            state_obj = "warnText"
        else:
            state_text = tr.tr("sc_status_installed")
            state_obj = "okText"

        self.status_badge_lbl.setText(state_text)
        self.status_badge_lbl.setObjectName(state_obj)
        _repolish(self.status_badge_lbl)

        self.val_platform.setText(self._fmt_opt(st.platform))
        self.val_exe.setText(self._fmt_opt(st.executable_path))
        self.val_data_dir.setText(self._fmt_opt(st.data_dir_path))
        self.val_installed_interval.setText(
            self._fmt_interval(st.installed_interval_minutes)
        )
        self.val_config_interval.setText(self._fmt_interval(st.config_interval_minutes or cfg_interval))
        self.val_last_run.setText(self._fmt_opt(st.last_run_at))
        self.val_last_result.setText(self._fmt_opt(st.last_run_result))
        self.val_next_run.setText(self._fmt_opt(st.next_run_at))

        # Moved portable path mismatch banner
        if st.installed and st.path_mismatch:
            old_path = (
                st.data_dir_path
                or st.executable_path
                or tr.tr("sc_value_unknown")
            )
            new_path = str(self.ctx.paths.root)
            self.path_mismatch_lbl.setText(
                tr.tr("sc_path_mismatch",
                    old=ltri(old_path),
                    new=ltri(new_path),
                )
            )
            self.path_mismatch_banner.setVisible(True)
        else:
            self.path_mismatch_banner.setVisible(False)

        # Interval mismatch banner
        if st.installed and st.interval_mismatch:
            self.interval_mismatch_lbl.setText(
                tr.tr("sc_interval_mismatch",
                    installed=ltri(str(st.installed_interval_minutes)),
                    configured=ltri(str(st.config_interval_minutes or cfg_interval)),
                )
            )
            self.interval_mismatch_banner.setVisible(True)
        else:
            self.interval_mismatch_banner.setVisible(False)

    def _on_save_interval_clicked(self) -> None:
        if self.ctx.read_only:
            return
        new_interval = int(self.interval_spin.value())
        old_interval = self.ctx.config.fetch_interval_minutes
        self.ctx.config.fetch_interval_minutes = new_interval
        try:
            self.ctx.save_config()
        except ConfigError as exc:
            self.ctx.config.fetch_interval_minutes = old_interval
            self.error_lbl.setText(
                self._translator.tr("sc_config_error", error=str(exc))
            )
            self.error_banner.setVisible(True)
            return

        # Recompute mismatch immediately WITHOUT rewriting the OS task.
        if self._status is not None:
            installed = self._status.installed
            inst_int = self._status.installed_interval_minutes
            mismatch = bool(installed and inst_int is not None and inst_int != new_interval)
            self._status = replace(
                self._status,
                config_interval_minutes=new_interval,
                interval_mismatch=mismatch,
            )
            self._render_status()
            self.statusChanged.emit(self._status)
            if self._on_status_changed is not None:
                self._on_status_changed(self._status)
        else:
            self._render_status()

        self._show_info(
            self._translator.tr("sc_interval_saved", minutes=new_interval)
        )

    def _run_install(self, success_msg: str) -> None:
        if self._busy or self.ctx.read_only:
            return
        self._clear_error()
        self._set_busy(True)
        paths = self.ctx.paths
        cfg = _snapshot_config(self.ctx.config)

        def _work(_cancel, _emit):
            self._ops.install(paths, cfg)
            return self._ops.get_status(paths, cfg)

        self._runner.start(
            _work,
            name="schedule-install",
            on_result=lambda st: (
                self._handle_status_result(st),
                self._show_info(success_msg),
            ),
            on_error=self._handle_error,
            on_finished=lambda: self._set_busy(False),
        )

    def _on_install_clicked(self) -> None:
        minutes = int(self.ctx.config.fetch_interval_minutes)
        self._run_install(self._translator.tr("sc_installed_msg", minutes=minutes))

    def _on_repair_clicked(self) -> None:
        self._run_install(self._translator.tr("sc_repaired_msg"))

    def _on_view_plan_clicked(self) -> None:
        if self._busy:
            return
        self._clear_error()
        self._set_busy(True)
        paths = self.ctx.paths
        cfg = _snapshot_config(self.ctx.config)

        def _open_dialog(plan_text: str) -> None:
            dlg = SchedulePlanDialog(plan_text, self._translator, self)
            dlg.exec()

        self._runner.start(
            lambda _cancel, _emit: self._ops.print_plan(paths, cfg),
            name="schedule-plan",
            on_result=_open_dialog,
            on_error=self._handle_error,
            on_finished=lambda: self._set_busy(False),
        )

    def _confirm_remove(self) -> bool:
        tr = self._translator
        reply = QMessageBox.question(
            self,
            tr.tr("sc_remove_confirm_title"),
            tr.tr("sc_remove_confirm_body"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return reply == QMessageBox.StandardButton.Yes

    def _on_remove_clicked(self) -> None:
        if self._busy or self.ctx.read_only:
            return
        if not self._confirm_remove():
            return
        self._clear_error()
        self._set_busy(True)
        paths = self.ctx.paths
        cfg = _snapshot_config(self.ctx.config)

        def _work(_cancel, _emit):
            self._ops.remove(paths)
            return self._ops.get_status(paths, cfg)

        self._runner.start(
            _work,
            name="schedule-remove",
            on_result=lambda st: (
                self._handle_status_result(st),
                self._show_info(self._translator.tr("sc_removed_msg")),
            ),
            on_error=self._handle_error,
            on_finished=lambda: self._set_busy(False),
        )
