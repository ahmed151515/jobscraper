"""Offscreen Qt tests for Ticket 09: RunErrorDialog, RunsConsoleView, and SettingsView."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QCheckBox,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
)

from jobscraper import __version__  # noqa: E402
from jobscraper.backup import pre_classify_backup_path  # noqa: E402
from jobscraper.desktop.app import bootstrap_context  # noqa: E402
from jobscraper.desktop.i18n import Translator  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    app.setStyle("Fusion")
    return app


def _make_ctx(tmp_path: Path):
    return bootstrap_context(tmp_path / ".jobscraper", configure_logging=False)


# ---------------------------------------------------------------------------
# Slice 1: RunErrorDialog
# ---------------------------------------------------------------------------

def test_run_error_dialog_shows_full_error_and_pretty_sources_and_copies(qapp):
    from jobscraper.desktop.run_error_dialog import RunErrorDialog

    long_error = "E" * 1400 + " TAIL_MARKER_END"
    sources = {
        "whatsapp": {"ok": False, "channels_ok": 1, "channels_failed": 2, "new": 4},
        "wuzzuf": {"ok": True, "new": 12, "skipped_seen": 30, "filtered_out": 8},
    }
    run_data = {
        "id": 7,
        "status": "error",
        "started_at": 1700000000,
        "finished_at": 1700000015,
        "error": long_error,
        "sources": sources,
    }
    dlg = RunErrorDialog(run_data, "fetch", Translator("en"))
    try:
        editors = dlg.findChildren(QPlainTextEdit)
        combined = "\n".join(ed.toPlainText() for ed in editors)
        assert long_error in combined
        assert "TAIL_MARKER_END" in combined
        pretty = json.dumps(sources, indent=2, ensure_ascii=False, sort_keys=True)
        assert pretty in combined

        copy_btn = dlg.findChild(QPushButton, "copyRunErrorBtn")
        assert copy_btn is not None
        copy_btn.click()
        clip = qapp.clipboard().text()
        assert long_error in clip
        assert "skipped_seen" in clip
    finally:
        dlg.close()


# ---------------------------------------------------------------------------
# Slice 2: RunsConsoleView
# ---------------------------------------------------------------------------

def test_runs_console_tables_rtl_isolation_and_row_dialog(qapp, tmp_path, monkeypatch):
    from jobscraper.desktop.run_error_dialog import RunErrorDialog
    from jobscraper.desktop.views.runs import RunsConsoleView

    ctx = _make_ctx(tmp_path)
    full_fetch_err = "Fetch boom: " + ("X" * 900) + " FETCH_TAIL"
    fid = ctx.db.start_fetch_run()
    ctx.db.finish_fetch_run(
        fid,
        status="error",
        channels_total=3,
        channels_ok=2,
        channels_failed=1,
        new_posts=9,
        error=full_fetch_err,
        sources_total=2,
        sources_ok=1,
        sources_failed=1,
        sources_json=json.dumps(
            {
                "whatsapp": {
                    "ok": False,
                    "channels_ok": 2,
                    "channels_failed": 1,
                    "new": 4,
                },
                "wuzzuf": {
                    "ok": True,
                    "new": 5,
                    "skipped_seen": 19,
                    "filtered_out": 7,
                },
            }
        ),
    )

    cid = ctx.db.start_classify_run(backend="claude", model="claude-sonnet-4-5")
    ctx.db.finish_classify_run(
        cid,
        status="ok",
        total=10,
        matched=6,
        rejected=3,
        failed=1,
        error="partial timeout",
        backend="claude",
        model="claude-sonnet-4-5",
    )

    view = RunsConsoleView(ctx)
    try:
        view.refresh()

        assert view.fetch_table.rowCount() == 1
        assert view.classify_table.rowCount() == 1

        # Verify LTR isolate wrapping on dates/counts/models.
        fetch_started = view.fetch_table.item(0, 0).text()
        fetch_duration = view.fetch_table.item(0, 1).text()
        fetch_summary = view.fetch_table.item(0, 3).text()
        assert fetch_started.startswith("\u2066") and fetch_started.endswith("\u2069")
        assert fetch_duration.startswith("\u2066") and fetch_duration.endswith("\u2069")
        assert "WhatsApp" in fetch_summary
        assert "2 ok / 1 fail" in fetch_summary
        assert "Wuzzuf" in fetch_summary
        assert "new=5" in fetch_summary
        assert "skipped_seen=19" in fetch_summary
        assert "filtered_out=7" in fetch_summary
        assert "\u2066" in fetch_summary and "\u2069" in fetch_summary

        cls_backend = view.classify_table.item(0, 3).text()
        cls_counts = view.classify_table.item(0, 4).text()
        assert cls_backend.startswith("\u2066") and cls_backend.endswith("\u2069")
        assert "claude" in cls_backend and "claude-sonnet-4-5" in cls_backend
        assert cls_counts.startswith("\u2066") and cls_counts.endswith("\u2069")
        assert "6" in cls_counts and "3" in cls_counts and "1" in cls_counts

        # Clicking a fetch row opens RunErrorDialog with untruncated error.
        opened: list[RunErrorDialog] = []
        orig_exec = RunErrorDialog.exec

        def _fake_exec(self):
            opened.append(self)
            return 0

        monkeypatch.setattr(RunErrorDialog, "exec", _fake_exec)
        view.fetch_table.cellClicked.emit(0, 0)
        assert len(opened) == 1
        assert full_fetch_err in opened[0].error_edit.toPlainText()
        assert "skipped_seen" in opened[0].sources_edit.toPlainText()
        opened[0].close()

        # Clicking a classify row opens RunErrorDialog for classify run.
        view.classify_table.cellClicked.emit(0, 0)
        assert len(opened) == 2
        assert "partial timeout" in opened[1].error_edit.toPlainText()
        opened[1].close()
        monkeypatch.setattr(RunErrorDialog, "exec", orig_exec)

        # Arabic RTL retranslation.
        view.retranslate_ui(Translator("ar"))
        assert view.layoutDirection() == Qt.LayoutDirection.RightToLeft
        assert "\u2066" in view.classify_table.item(0, 3).text()
    finally:
        view.close()


def test_runs_console_streaming_stop_logs_and_open_folder(qapp, tmp_path, monkeypatch):
    from PySide6.QtGui import QDesktopServices
    from jobscraper.desktop.views.runs import RunsConsoleView

    ctx = _make_ctx(tmp_path)
    (ctx.paths.logs / "jobscraper.log").write_text(
        "\n".join(f"app-line-{i}" for i in range(1, 6)),
        encoding="utf-8",
    )
    (ctx.paths.logs / "console-output.log").write_text(
        "con-line-1\ncon-line-2\n",
        encoding="utf-8",
    )

    view = RunsConsoleView(ctx)
    try:
        assert view.console_edit.isReadOnly()
        assert not view.stop_btn.isEnabled()

        stopped = []
        view.stopRequested.connect(lambda: stopped.append(True))

        view.set_running(True)
        assert view.stop_btn.isEnabled()
        view.stop_btn.click()
        assert stopped == [True]

        view.set_running(False)
        assert not view.stop_btn.isEnabled()

        view.append_event(
            {
                "kind": "fetch",
                "phase": "source",
                "message": "Fetching Wuzzuf...",
                "data": {"source": "wuzzuf", "new": 4},
            }
        )
        view.append_line("raw diagnostic line")
        live_text = view.console_edit.toPlainText()
        assert "Fetching Wuzzuf..." in live_text
        assert "raw diagnostic line" in live_text

        # Toggle auto-scroll off/on.
        assert view.autoscroll_cb.isChecked()
        view.autoscroll_cb.setChecked(False)
        assert not view.autoscroll_cb.isChecked()

        # Switch log sources via selector.
        view.log_selector.setCurrentIndex(view.log_selector.findData("jobscraper.log"))
        assert "app-line-5" in view.console_edit.toPlainText()
        assert "raw diagnostic line" not in view.console_edit.toPlainText()

        view.log_selector.setCurrentIndex(
            view.log_selector.findData("console-output.log")
        )
        assert "con-line-2" in view.console_edit.toPlainText()

        # Switching back to live restores streamed lines.
        view.log_selector.setCurrentIndex(view.log_selector.findData("live"))
        assert "raw diagnostic line" in view.console_edit.toPlainText()

        # Clear empties live stream buffer.
        view.clear_btn.click()
        assert view.console_edit.toPlainText() == ""

        # Open Logs Folder calls QDesktopServices.openUrl safely.
        urls = []
        monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: urls.append(url) or True)
        view.open_logs_btn.click()
        assert len(urls) == 1
        assert Path(urls[0].toLocalFile()).resolve() == ctx.paths.logs.resolve()
    finally:
        view.close()


# ---------------------------------------------------------------------------
# Slice 3: SettingsView
# ---------------------------------------------------------------------------

def test_settings_appearance_language_and_no_notification_toggle(qapp, tmp_path):
    from jobscraper.desktop.views.settings import SettingsView

    ctx = _make_ctx(tmp_path)
    changes: list[tuple[str, str]] = []
    view = SettingsView(
        ctx,
        on_preferences_changed=lambda theme, lang: changes.append((theme, lang)),
    )
    try:
        # No notification toggle anywhere in SettingsView.
        for cb in view.findChildren(QCheckBox):
            assert "notif" not in cb.text().casefold()
            assert "إشعار" not in cb.text()
        for lbl in view.findChildren(QLabel):
            assert "notifications:" not in lbl.text().casefold()

        # Changing theme and language invokes callback live.
        view.theme_combo.setCurrentIndex(view.theme_combo.findData("light"))
        assert changes[-1] == ("light", "en")

        view.lang_combo.setCurrentIndex(view.lang_combo.findData("ar"))
        assert changes[-1] == ("light", "ar")

        # Retranslating does not emit spurious preference change callbacks.
        count_before = len(changes)
        view.retranslate_ui(Translator("ar"))
        assert view.layoutDirection() == Qt.LayoutDirection.RightToLeft
        assert len(changes) == count_before
    finally:
        view.close()


def test_settings_storage_backup_restore_and_readonly_warning(qapp, tmp_path, monkeypatch):
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QFileDialog
    from jobscraper.desktop.views.settings import SettingsView

    ctx = _make_ctx(tmp_path)
    data_dirs: list[str] = []
    restored_calls: list[bool] = []
    view = SettingsView(
        ctx,
        on_data_dir_changed=lambda p: data_dirs.append(p),
        on_backup_restored=lambda: restored_calls.append(True),
    )
    try:
        # Writable directory hides read-only warning banner.
        assert not view.readonly_banner.isVisibleTo(view)

        # Open Folder uses QDesktopServices.
        urls = []
        monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: urls.append(url) or True)
        view.open_folder_btn.click()
        assert len(urls) == 1
        assert Path(urls[0].toLocalFile()).resolve() == ctx.paths.root.resolve()

        # Change Folder calls callback with chosen directory.
        new_dir = str(tmp_path / "other_dir")
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: new_dir)
        view.change_folder_btn.click()
        assert data_dirs == [new_dir]

        # Seed a post, create rolling backup, then delete/modify DB and restore.
        ctx.db.upsert_source("wuzzuf", name="Wuzzuf", kind="wuzzuf", enabled=True)
        ctx.db.save_external_post(
            "wuzzuf",
            "wz-1",
            "hello backup",
            title="Backup Engineer",
        )
        backup_path = pre_classify_backup_path(ctx.paths)
        assert not backup_path.exists()

        view.backup_btn.click()
        assert backup_path.is_file()
        assert "no backups" not in view.backup_status_lbl.text().casefold()

        # Mutate live DB after backup.
        with ctx.db.transaction() as conn:
            conn.execute("DELETE FROM posts")
        assert ctx.db.counts().pending == 0

        # Invalid file rejected safely without replacing DB.
        bad_file = tmp_path / "not_a_db.db"
        bad_file.write_text("garbage", encoding="utf-8")
        warnings: list[str] = []
        monkeypatch.setattr(
            QMessageBox, "warning", lambda *a, **k: warnings.append(str(a[2]))
        )
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda *a, **k: (str(bad_file), ""),
        )
        view.restore_btn.click()
        assert warnings
        assert restored_calls == []

        # Valid backup cancelled in confirmation dialog does not restore.
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda *a, **k: (str(backup_path), ""),
        )
        monkeypatch.setattr(
            QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No
        )
        view.restore_btn.click()
        assert restored_calls == []
        assert ctx.db.counts().pending == 0

        # Valid backup confirmed restores SQLite cleanly and invokes callback.
        monkeypatch.setattr(
            QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes
        )
        view.restore_btn.click()
        assert restored_calls == [True]
        assert ctx.db.counts().pending == 1

        # Read-only directory warning banner shown when unwritable.
        monkeypatch.setattr(
            "jobscraper.desktop.views.settings.is_data_dir_writable", lambda _p: False
        )
        view.refresh()
        assert view.readonly_banner.isVisibleTo(view)
    finally:
        view.close()


def test_settings_mcp_snippet_diagnostics_and_legacy_secrets(qapp, tmp_path):
    from jobscraper.desktop.views.settings import SettingsView

    ctx = _make_ctx(tmp_path)
    view = SettingsView(ctx)
    try:
        # No legacy secrets.json yet -> banner hidden.
        assert not view.legacy_secrets_banner.isVisibleTo(view)

        # Write legacy plain-text secrets.json -> refresh shows warning banner.
        ctx.paths.secrets.write_text(
            json.dumps({"ai_api_key": "sk-legacy-test"}), encoding="utf-8"
        )
        view.refresh()
        assert view.legacy_secrets_banner.isVisibleTo(view)

        # MCP snippet parses as valid JSON with "mcp" arg and copies to clipboard.
        snippet = view.mcp_edit.toPlainText()
        parsed = json.loads(snippet)
        assert "mcpServers" in parsed
        server = parsed["mcpServers"]["jobscraper"]
        assert "mcp" in server["args"]
        assert "command" in server and server["command"]

        view.copy_mcp_btn.click()
        assert qapp.clipboard().text() == snippet

        # SKILL.md note present.
        assert "SKILL.md" in view.skill_lbl.text()

        # Diagnostics shows version, bundle type, and shortcuts cheatsheet.
        assert __version__ in view.version_lbl.text()
        assert "Source" in view.bundle_lbl.text() or "Frozen" in view.bundle_lbl.text()
        shortcuts_text = view.shortcuts_lbl.text()
        for key in ("Ctrl+K", "J", "K", "A", "X", "U", "F11"):
            assert key in shortcuts_text
    finally:
        view.close()
