"""Offscreen Qt tests for Ticket 07: OS Schedule Manager & SchedulePlanDialog."""

from __future__ import annotations

import os
import time
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget  # noqa: E402

from jobscraper.config import load_config  # noqa: E402
from jobscraper.desktop.app import bootstrap_context  # noqa: E402
from jobscraper.desktop.i18n import Translator, ltri  # noqa: E402
from jobscraper.desktop.schedule_dialog import SchedulePlanDialog  # noqa: E402
from jobscraper.desktop.views.schedule import ScheduleView  # noqa: E402
from jobscraper.scheduler import ScheduleStatus, SchedulerError  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    app.setStyle("Fusion")
    return app


def _wait_idle(qapp, view: ScheduleView, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while view.is_busy() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    for _ in range(5):
        qapp.processEvents()


class FakeSchedulerOps:
    """Injectable scheduler double matching jobscraper.scheduler contracts."""

    def __init__(
        self,
        status: ScheduleStatus,
        *,
        plan_text: str = "FAKE PLAN TEXT",
        fail_status: Exception | None = None,
        fail_install: Exception | None = None,
        fail_remove: Exception | None = None,
        fail_plan: Exception | None = None,
    ) -> None:
        self._status = status
        self._plan_text = plan_text
        self.fail_status = fail_status
        self.fail_install = fail_install
        self.fail_remove = fail_remove
        self.fail_plan = fail_plan
        self.status_calls = 0
        self.install_calls: list[int] = []
        self.remove_calls = 0
        self.plan_calls = 0

    def get_status(self, paths, config) -> ScheduleStatus:
        self.status_calls += 1
        if self.fail_status is not None:
            raise self.fail_status
        return self._status

    def install(self, paths, config) -> str:
        self.install_calls.append(config.fetch_interval_minutes)
        if self.fail_install is not None:
            raise self.fail_install
        self._status = ScheduleStatus(
            installed=True,
            platform=self._status.platform,
            executable_path="/new/bin/jsw.exe",
            data_dir_path=str(paths.root),
            installed_interval_minutes=config.fetch_interval_minutes,
            config_interval_minutes=config.fetch_interval_minutes,
            interval_mismatch=False,
            path_mismatch=False,
            state="Ready",
            last_run_at=self._status.last_run_at,
            last_run_result=self._status.last_run_result,
            next_run_at="2026-12-23 12:30:00",
            plan_text=self._plan_text,
        )
        return f"Installed every {config.fetch_interval_minutes} minutes."

    def remove(self, paths) -> str:
        self.remove_calls += 1
        if self.fail_remove is not None:
            raise self.fail_remove
        self._status = ScheduleStatus(
            installed=False,
            platform=self._status.platform,
            config_interval_minutes=self._status.config_interval_minutes,
            plan_text=self._plan_text,
        )
        return "Schedule removed."

    def print_plan(self, paths, config) -> str:
        self.plan_calls += 1
        if self.fail_plan is not None:
            raise self.fail_plan
        return self._plan_text


def _make_view(
    qapp,
    tmp_path,
    ops: Any,
    *,
    on_status_changed=None,
) -> tuple[Any, ScheduleView]:
    ctx = bootstrap_context(tmp_path / ".jobscraper")
    view = ScheduleView(
        ctx,
        scheduler_ops=ops,
        on_status_changed=on_status_changed,
    )
    view.show()
    _wait_idle(qapp, view)
    return ctx, view


def test_schedule_plan_dialog_displays_readonly_and_copies(qapp):
    sample_plan = (
        "# jobscraper-fetch.timer\n"
        "OnUnitActiveSec=15min\n"
        "*/15 * * * * cd /tmp/js && /usr/bin/js --data-dir /tmp/js fetch"
    )
    dlg = SchedulePlanDialog(sample_plan, Translator("en"))
    dlg.show()
    qapp.processEvents()

    assert dlg.plan_edit.isReadOnly() is True
    assert dlg.plan_edit.toPlainText() == sample_plan
    assert dlg.plan_edit.layoutDirection() == Qt.LayoutDirection.LeftToRight

    QApplication.clipboard().clear()
    dlg.btn_copy.click()
    qapp.processEvents()
    assert QApplication.clipboard().text() == sample_plan
    assert dlg.copied_lbl.isVisible() is True

    dlg.btn_close.click()
    qapp.processEvents()
    assert dlg.result() == SchedulePlanDialog.DialogCode.Accepted


def test_schedule_view_not_installed_state(qapp, tmp_path):
    ops = FakeSchedulerOps(
        ScheduleStatus(
            installed=False,
            platform="windows",
            config_interval_minutes=15,
        )
    )
    _ctx, view = _make_view(qapp, tmp_path, ops)

    assert view.status_badge_lbl.text() == "Not installed"
    assert view.path_mismatch_banner.isVisible() is False
    assert view.interval_mismatch_banner.isVisible() is False
    assert view.error_banner.isVisible() is False
    assert view.btn_remove.isEnabled() is False
    assert view.btn_install.isEnabled() is True
    view.close()


def test_schedule_view_installed_state_shows_rtl_safe_details(qapp, tmp_path):
    data_dir = str((tmp_path / ".jobscraper").resolve())
    ops = FakeSchedulerOps(
        ScheduleStatus(
            installed=True,
            platform="windows",
            executable_path=r"C:\Tools\JobScraper\jsw.exe",
            data_dir_path=data_dir,
            installed_interval_minutes=15,
            config_interval_minutes=15,
            interval_mismatch=False,
            path_mismatch=False,
            state="Ready",
            last_run_at="2026-12-23 11:00:00",
            last_run_result="0",
            next_run_at="2026-12-23 11:15:00",
        )
    )
    _ctx, view = _make_view(qapp, tmp_path, ops)

    assert view.status_badge_lbl.text() == "Installed"
    assert view.val_exe.text() == ltri(r"C:\Tools\JobScraper\jsw.exe")
    assert view.val_data_dir.text() == ltri(data_dir)
    assert view.val_installed_interval.text() == ltri("15 min")
    assert view.val_config_interval.text() == ltri("15 min")
    assert view.val_last_run.text() == ltri("2026-12-23 11:00:00")
    assert view.val_last_result.text() == ltri("0")
    assert view.val_next_run.text() == ltri("2026-12-23 11:15:00")
    assert view.path_mismatch_banner.isVisible() is False
    assert view.interval_mismatch_banner.isVisible() is False
    assert view.btn_remove.isEnabled() is True
    view.close()


def test_schedule_view_interval_save_does_not_rewrite_os_task_and_flags_mismatch(
    qapp, tmp_path
):
    ops = FakeSchedulerOps(
        ScheduleStatus(
            installed=True,
            platform="windows",
            executable_path=r"C:\Tools\JobScraper\jsw.exe",
            data_dir_path=str((tmp_path / ".jobscraper").resolve()),
            installed_interval_minutes=15,
            config_interval_minutes=15,
            interval_mismatch=False,
            path_mismatch=False,
        )
    )
    ctx, view = _make_view(qapp, tmp_path, ops)

    assert view.interval_mismatch_banner.isVisible() is False
    view.interval_spin.setValue(30)
    view.btn_save_interval.click()
    qapp.processEvents()

    # Config saved, OS task NOT silently rewritten.
    assert load_config(ctx.paths).fetch_interval_minutes == 30
    assert ops.install_calls == []
    assert view.status_badge_lbl.text() == "Mismatch"
    assert view.interval_mismatch_banner.isVisible() is True
    assert view.path_mismatch_banner.isVisible() is False
    assert "15" in view.interval_mismatch_lbl.text()
    assert "30" in view.interval_mismatch_lbl.text()

    # Clicking Install / Apply Interval syncs OS task and clears mismatch banner.
    view.btn_apply_interval_banner.click()
    _wait_idle(qapp, view)

    assert ops.install_calls == [30]
    assert view.status_badge_lbl.text() == "Installed"
    assert view.interval_mismatch_banner.isVisible() is False
    view.close()


def test_schedule_view_moved_path_mismatch_and_repair_button(qapp, tmp_path):
    old_data_dir = r"C:\OldPortable\.jobscraper"
    ops = FakeSchedulerOps(
        ScheduleStatus(
            installed=True,
            platform="windows",
            executable_path=r"C:\OldPortable\jsw.exe",
            data_dir_path=old_data_dir,
            installed_interval_minutes=15,
            config_interval_minutes=15,
            interval_mismatch=False,
            path_mismatch=True,
        )
    )
    _ctx, view = _make_view(qapp, tmp_path, ops)

    assert view.status_badge_lbl.text() == "Mismatch"
    assert view.path_mismatch_banner.isVisible() is True
    assert view.interval_mismatch_banner.isVisible() is False
    assert old_data_dir in view.path_mismatch_lbl.text()

    view.btn_repair.click()
    _wait_idle(qapp, view)

    assert ops.install_calls == [15]
    assert view.status_badge_lbl.text() == "Installed"
    assert view.path_mismatch_banner.isVisible() is False
    view.close()


def test_schedule_view_view_plan_opens_dialog_with_copyable_text(
    qapp, tmp_path, monkeypatch
):
    plan = "<Task><Interval>PT15M</Interval></Task>"
    ops = FakeSchedulerOps(
        ScheduleStatus(installed=False, platform="windows", config_interval_minutes=15),
        plan_text=plan,
    )
    captured: list[str] = []

    def _fake_exec(self: SchedulePlanDialog) -> int:
        captured.append(self.plan_edit.toPlainText())
        self.btn_copy.click()
        return int(SchedulePlanDialog.DialogCode.Accepted)

    monkeypatch.setattr(SchedulePlanDialog, "exec", _fake_exec)

    _ctx, view = _make_view(qapp, tmp_path, ops)
    QApplication.clipboard().clear()
    view.btn_view_plan.click()
    _wait_idle(qapp, view)

    assert ops.plan_calls == 1
    assert captured == [plan]
    assert QApplication.clipboard().text() == plan
    view.close()


def test_schedule_view_remove_confirmation_cancel_and_confirm(
    qapp, tmp_path, monkeypatch
):
    ops = FakeSchedulerOps(
        ScheduleStatus(
            installed=True,
            platform="linux",
            executable_path="/opt/js/js",
            data_dir_path=str((tmp_path / ".jobscraper").resolve()),
            installed_interval_minutes=15,
            config_interval_minutes=15,
        )
    )
    _ctx, view = _make_view(qapp, tmp_path, ops)

    # Cancel -> no removal.
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.No,
    )
    view.btn_remove.click()
    _wait_idle(qapp, view)
    assert ops.remove_calls == 0
    assert view.status_badge_lbl.text() == "Installed"

    # Confirm -> removes and refreshes to Not installed.
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    view.btn_remove.click()
    _wait_idle(qapp, view)
    assert ops.remove_calls == 1
    assert view.status_badge_lbl.text() == "Not installed"
    assert view.btn_remove.isEnabled() is False
    view.close()


def test_schedule_view_surfaces_scheduler_errors_cleanly(qapp, tmp_path):
    ops = FakeSchedulerOps(
        ScheduleStatus(installed=False, platform="linux", config_interval_minutes=15),
        fail_status=SchedulerError("systemctl was not found"),
    )
    _ctx, view = _make_view(qapp, tmp_path, ops)

    assert view.error_banner.isVisible() is True
    assert "systemctl was not found" in view.error_lbl.text()
    view.close()


def test_schedule_view_retranslate_rtl_and_no_inline_stylesheets(qapp, tmp_path):
    ops = FakeSchedulerOps(
        ScheduleStatus(
            installed=True,
            platform="windows",
            executable_path=r"C:\Moved\jsw.exe",
            data_dir_path=r"C:\Moved\.jobscraper",
            installed_interval_minutes=15,
            config_interval_minutes=30,
            interval_mismatch=True,
            path_mismatch=True,
        )
    )
    _ctx, view = _make_view(qapp, tmp_path, ops)

    # Verify Arabic RTL switches direction while preserving LTR isolates on paths.
    view.retranslate_ui(Translator("ar"))
    qapp.processEvents()
    assert view.layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert view.status_badge_lbl.text() == "غير متطابقة"
    assert ltri(r"C:\Moved\jsw.exe") == view.val_exe.text()
    assert ltri(r"C:\Moved\.jobscraper") == view.val_data_dir.text()

    # Verify NO inline setStyleSheet() on scroll-area inner widgets.
    assert view.inner.styleSheet() == ""
    for child in view.inner.findChildren(QWidget):
        assert child.styleSheet() == "", (
            f"Unexpected inline styleSheet on {child.objectName() or type(child).__name__}"
        )
    view.close()


def test_schedule_view_dict_scheduler_ops_and_status_callback(qapp, tmp_path):
    seen: list[ScheduleStatus] = []
    status = ScheduleStatus(
        installed=True,
        platform="linux",
        executable_path="/usr/local/bin/js",
        data_dir_path=str((tmp_path / ".jobscraper").resolve()),
        installed_interval_minutes=20,
        config_interval_minutes=20,
    )
    ops_dict = {
        "get_status": lambda _p, _c: status,
        "install": lambda _p, _c: "installed",
        "remove": lambda _p: "removed",
        "print_plan": lambda _p, _c: "plan",
    }
    _ctx, view = _make_view(qapp, tmp_path, ops_dict, on_status_changed=seen.append)

    assert len(seen) == 1
    assert seen[0] == status
    assert view.status_badge_lbl.text() == "Installed"
    view.close()
