"""Offscreen Qt tests for Ticket 06: WhatsApp Channels, QRLinkDialog, and Wuzzuf views."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from filelock import FileLock  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from jobscraper.desktop.app import bootstrap_context  # noqa: E402
from jobscraper.desktop.qr_dialog import QRLinkDialog, render_qr_pixmap  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    app.setStyle("Fusion")
    return app


def _wait_until(qapp, predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return predicate()


class _FakeQRSession:
    """Thread-safe fake WhatsAppSession matching the real constructor contract."""

    def __init__(
        self,
        session_db: Path,
        *,
        allow_qr: bool = False,
        timeout: float | None = 30.0,
        qr_callback=None,
        emit_qr_bytes: bytes | None = b"2@fake-whatsapp-qr-payload,abc123",
        auto_connect: bool = False,
        identity: str = "201001234567@s.whatsapp.net",
        push_name: str = "Test Phone",
        error_on_start: BaseException | None = None,
    ) -> None:
        self.session_db = Path(session_db)
        self.allow_qr = allow_qr
        self.timeout = timeout
        self.qr_callback = qr_callback
        self._emit_qr_bytes = emit_qr_bytes
        self._auto_connect = auto_connect
        self._identity = identity
        self._push_name = push_name
        self._error_on_start = error_on_start
        self.stopped = threading.Event()
        self.started = threading.Event()

    def start(self):
        self.started.set()
        if self._error_on_start is not None:
            raise self._error_on_start
        if self.allow_qr and self._emit_qr_bytes and self.qr_callback is not None:
            self.qr_callback(self._emit_qr_bytes)
        if self._auto_connect:
            self.session_db.parent.mkdir(parents=True, exist_ok=True)
            self.session_db.write_bytes(b"fake-session")
            return self
        # Block until stopped or cancelled (matches neonize handshake loop).
        self.stopped.wait(timeout=5.0)
        raise RuntimeError("WhatsApp connection stopped")

    def stop(self) -> None:
        self.stopped.set()

    def my_jid(self) -> str:
        return self._identity

    def push_name(self) -> str:
        return self._push_name


def test_render_qr_pixmap_produces_crisp_non_null_image(qapp):
    pix = render_qr_pixmap(b"2@jobscraper-qr-test", size=220)
    assert not pix.isNull()
    assert pix.width() >= 180
    assert pix.height() >= 180


def test_qr_dialog_renders_qr_countdown_refresh_and_cancels_cleanly(qapp, tmp_path):
    ctx = bootstrap_context(tmp_path / ".jobscraper")
    sessions: list[_FakeQRSession] = []

    def factory(session_db, *, allow_qr=False, timeout=30.0, qr_callback=None):
        s = _FakeQRSession(
            session_db,
            allow_qr=allow_qr,
            timeout=timeout,
            qr_callback=qr_callback,
            auto_connect=False,
        )
        sessions.append(s)
        return s

    dlg = QRLinkDialog(ctx, session_factory=factory, timeout_seconds=90)
    dlg.show()

    assert _wait_until(qapp, lambda: len(sessions) == 1 and sessions[0].started.is_set())
    assert _wait_until(
        qapp,
        lambda: dlg.qr_label.pixmap() is not None and not dlg.qr_label.pixmap().isNull(),
    )
    assert "90" in dlg.expiry_lbl.text() or "89" in dlg.expiry_lbl.text()

    # Refresh QR stops the first session cleanly and starts a fresh attempt.
    dlg.refresh_btn.click()
    assert _wait_until(qapp, lambda: sessions[0].stopped.is_set())
    assert _wait_until(qapp, lambda: len(sessions) == 2 and sessions[1].started.is_set())

    # Closing early stops the active session and leaves no running worker thread.
    dlg.close()
    assert _wait_until(qapp, lambda: sessions[1].stopped.is_set())
    assert not dlg.is_worker_running()


def test_qr_dialog_honors_whatsapp_lock(qapp, tmp_path):
    ctx = bootstrap_context(tmp_path / ".jobscraper")
    called = False

    def factory(session_db, **kwargs):
        nonlocal called
        called = True
        return _FakeQRSession(session_db, **kwargs)

    lock = FileLock(str(ctx.paths.lock("whatsapp.lock")))
    lock.acquire(timeout=0)
    try:
        dlg = QRLinkDialog(ctx, session_factory=factory, timeout_seconds=60)
        dlg.show()
        assert _wait_until(qapp, lambda: "busy" in dlg.status_lbl.text().lower() or "whatsapp.lock" in dlg.status_lbl.text().lower())
        assert called is False
        dlg.close()
        assert not dlg.is_worker_running()
    finally:
        lock.release()


def test_qr_dialog_accepts_on_successful_link(qapp, tmp_path):
    ctx = bootstrap_context(tmp_path / ".jobscraper")

    def factory(session_db, *, allow_qr=False, timeout=30.0, qr_callback=None):
        return _FakeQRSession(
            session_db,
            allow_qr=allow_qr,
            timeout=timeout,
            qr_callback=qr_callback,
            auto_connect=True,
            identity="201111111111@s.whatsapp.net",
            push_name="Secondary",
        )

    dlg = QRLinkDialog(ctx, session_factory=factory, timeout_seconds=60)
    dlg.show()
    assert _wait_until(qapp, lambda: dlg.linked_identity is not None)
    assert "201111111111@s.whatsapp.net" in dlg.linked_identity
    assert dlg.result() == dlg.DialogCode.Accepted
    assert ctx.paths.session_db.exists()
    assert not dlg.is_worker_running()


# ---------------------------------------------------------------------------
# WhatsAppSourcesView
# ---------------------------------------------------------------------------


def test_whatsapp_view_fetch_only_banner_table_search_and_bulk_toggle(qapp, tmp_path):
    from PySide6.QtWidgets import QCheckBox

    from jobscraper.desktop.i18n import Translator, ltri
    from jobscraper.desktop.views.sources_whatsapp import WhatsAppSourcesView
    from jobscraper.models import ChannelInfo, FetchedItem

    ctx = bootstrap_context(tmp_path / ".jobscraper")
    # Seed session file so linked state is active by default here.
    ctx.paths.session_db.write_bytes(b"session-bytes")
    ctx.db.sync_channels(
        [
            ChannelInfo(jid="111@newsletter", name="Cairo Tech Jobs", subscribers=100),
            ChannelInfo(jid="222@newsletter", name="Remote Python Feed", subscribers=50),
            ChannelInfo(jid="333@newsletter", name="Broken Channel", subscribers=5),
        ]
    )
    ctx.db.save_page(
        "111@newsletter",
        [
            FetchedItem(
                channel_jid="111@newsletter",
                server_id=42,
                text="Python role Cairo",
                has_message=True,
            )
        ],
        fetched_at=1_700_000_000,
    )
    ctx.db.set_channel_enabled("111@newsletter", True)
    ctx.db.set_channel_enabled("222@newsletter", False)
    ctx.db.set_channel_enabled("333@newsletter", True)
    ctx.db.set_channel_error("333@newsletter", "Channel fetch timeout")

    changed_calls: list[int] = []
    view = WhatsAppSourcesView(ctx, on_changed=lambda: changed_calls.append(1))
    view.show()
    qapp.processEvents()

    # Honest fetch-only notice & secondary-number warning + last fetch timestamp.
    notice = view.fetch_only_lbl.text().lower()
    assert "fetch-only" in notice
    assert "secondary" in notice
    assert "last fetch" in view.last_fetch_lbl.text().lower()
    assert "never" not in view.last_fetch_lbl.text().lower()
    assert view.recovery_banner.isVisible() is False

    # Table rows: Enabled, Name, JID (ltri), Cursor, Posts, Status
    assert view.table.rowCount() == 3
    rows_by_name = {}
    for r in range(view.table.rowCount()):
        name = view.table.item(r, 1).text()
        rows_by_name[name] = {
            "jid": view.table.item(r, 2).text(),
            "cursor": view.table.item(r, 3).text(),
            "posts": view.table.item(r, 4).text(),
            "status": view.table.item(r, 5).text(),
        }
    assert rows_by_name["Cairo Tech Jobs"]["jid"] == ltri("111@newsletter")
    assert "42" in rows_by_name["Cairo Tech Jobs"]["cursor"]
    assert "1" in rows_by_name["Cairo Tech Jobs"]["posts"]
    assert rows_by_name["Cairo Tech Jobs"]["status"] == "OK"
    assert rows_by_name["Remote Python Feed"]["status"] == "Disabled"
    assert "Channel fetch timeout" in rows_by_name["Broken Channel"]["status"]

    # Search filter hides non-matching channels.
    view.search_edit.setText("python")
    qapp.processEvents()
    visible_rows = [
        r for r in range(view.table.rowCount()) if not view.table.isRowHidden(r)
    ]
    assert len(visible_rows) == 1
    assert view.table.item(visible_rows[0], 1).text() == "Remote Python Feed"
    view.search_edit.clear()
    qapp.processEvents()

    # Enable All / Disable All update DB and trigger on_changed.
    view.disable_all_btn.click()
    qapp.processEvents()
    assert all(ch["enabled"] == 0 for ch in ctx.db.list_channels())
    assert len(changed_calls) >= 1

    view.enable_all_btn.click()
    qapp.processEvents()
    assert all(ch["enabled"] == 1 for ch in ctx.db.list_channels())

    # Toggle individual checkbox persists.
    cell_widget = view.table.cellWidget(0, 0)
    cb = cell_widget.findChild(QCheckBox)
    assert cb is not None and cb.isChecked() is True
    cb.setChecked(False)
    qapp.processEvents()
    target_name = view.table.item(0, 1).text()
    toggled = next(ch for ch in ctx.db.list_channels() if ch["name"] == target_name)
    assert toggled["enabled"] == 0

    # Retranslate to Arabic RTL cleanly.
    view.retranslate_ui(Translator("ar"))
    qapp.processEvents()
    assert view.layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert "واتساب" in view.heading_lbl.text()


def test_whatsapp_view_not_linked_and_logged_out_recovery_banners(qapp, tmp_path):
    from jobscraper.desktop.views.sources_whatsapp import WhatsAppSourcesView
    from jobscraper.models import ChannelInfo

    ctx = bootstrap_context(tmp_path / ".jobscraper")
    view = WhatsAppSourcesView(ctx)
    view.show()
    qapp.processEvents()

    # Missing session_db -> Not linked recovery banner visible.
    assert view.recovery_banner.isVisible() is True
    assert "not linked" in view.recovery_lbl.text().lower()

    # Present session_db with logged out error -> Logged out banner visible.
    ctx.paths.session_db.write_bytes(b"session-bytes")
    ctx.db.sync_channels([ChannelInfo(jid="999@newsletter", name="Alerts", subscribers=1)])
    ctx.db.set_channel_error("999@newsletter", "WhatsApp session logged out")
    view.refresh()
    qapp.processEvents()
    assert view.recovery_banner.isVisible() is True
    assert "logged out" in view.recovery_lbl.text().lower()


def test_whatsapp_view_sync_channels_and_lock_handling(qapp, tmp_path):
    from jobscraper.desktop.views.sources_whatsapp import WhatsAppSourcesView
    from jobscraper.models import ChannelInfo

    ctx = bootstrap_context(tmp_path / ".jobscraper")
    ctx.paths.session_db.write_bytes(b"session-bytes")

    class _FakeSyncSession:
        def __init__(self, session_db, **kwargs):
            self.session_db = session_db

        def start(self):
            return self

        def list_channels(self):
            return [
                ChannelInfo(jid="555@newsletter", name="Synced Channel", subscribers=99)
            ]

        def stop(self):
            pass

    view = WhatsAppSourcesView(ctx, session_factory=_FakeSyncSession)
    view.show()
    qapp.processEvents()

    # Held whatsapp.lock disables Sync and Link QR buttons.
    view.set_locks({"fetch.lock": False, "classify.lock": False, "whatsapp.lock": True})
    assert view.sync_btn.isEnabled() is False
    assert view.link_btn.isEnabled() is False

    view.set_locks({"fetch.lock": False, "classify.lock": False, "whatsapp.lock": False})
    assert view.sync_btn.isEnabled() is True
    assert view.link_btn.isEnabled() is True

    # Sync pulls followed channels in background thread and refreshes table.
    view.sync_btn.click()
    assert _wait_until(qapp, lambda: view.table.rowCount() == 1)
    assert view.table.item(0, 1).text() == "Synced Channel"
    assert len(ctx.db.list_channels()) == 1


# ---------------------------------------------------------------------------
# WuzzufSourcesView
# ---------------------------------------------------------------------------


def test_wuzzuf_view_dynamic_filters_strict_modes_and_roundtrip_save(qapp, tmp_path):
    from PySide6.QtWidgets import QDoubleSpinBox, QSpinBox

    from jobscraper.config import load_config, save_config
    from jobscraper.desktop.i18n import Translator
    from jobscraper.desktop.views.sources_wuzzuf import WuzzufSourcesView

    ctx = bootstrap_context(tmp_path / ".jobscraper")
    # Set unrelated config keys to prove save preserves them.
    ctx.config.fetch_interval_minutes = 30
    ctx.config.filter_keywords = ["python", "fastapi"]
    ctx.config.ai_model = "gpt-4o-mini"
    ctx.config.desktop.theme = "light"
    ctx.config.wuzzuf.max_experience_years = None
    save_config(ctx.paths, ctx.config)

    # Seed an observed Wuzzuf post so observed_source_values populates dropdowns.
    ctx.db.upsert_source("wuzzuf", name="Wuzzuf", kind="wuzzuf", enabled=True)
    ctx.db.save_external_post(
        "wuzzuf",
        "job-1",
        "Senior Backend Engineer in Maadi",
        title="Senior Backend Engineer",
        location="Maadi, Cairo, Egypt",
        work_mode="hybrid",
        career_level="Experienced",
        work_type="Full Time",
        categories="IT/Software Development, Engineering",
    )

    changed_calls: list[int] = []
    view = WuzzufSourcesView(ctx, on_changed=lambda: changed_calls.append(1))
    view.show()
    qapp.processEvents()

    # Check widget types & scroll-page hygiene (no inline setStyleSheet inside inner).
    assert isinstance(view.max_new_spin, QSpinBox)
    assert isinstance(view.page_size_spin, QSpinBox)
    assert isinstance(view.delay_spin, QDoubleSpinBox)
    assert view.inner.styleSheet() == ""
    assert view.scroll.widget() is view.inner

    # All 6 multi-select dropdowns + max_experience_years exist dynamically.
    expected_multi = {
        "countries",
        "cities",
        "work_modes",
        "career_levels",
        "work_types",
        "work_roles",
    }
    assert set(view.dropdowns.keys()) == expected_multi
    for field_name in ("countries", "cities", "career_levels", "work_types", "work_roles"):
        assert view.dropdowns[field_name].allow_custom is True
    assert view.dropdowns["work_modes"].allow_custom is False
    assert view.dropdowns["work_modes"].add_custom_value("teleport") is False

    # Observed city ("Cairo") and work role ("IT/Software Development") were merged.
    assert view.dropdowns["cities"].add_custom_value("Giza") is True
    assert "Cairo" in {opt["value"] for opt in view.dropdowns["cities"]._options}
    assert "IT/Software Development" in {
        opt["value"] for opt in view.dropdowns["work_roles"]._options
    }

    # Initial max_experience_years is None -> No limit checked, spin disabled.
    assert view.max_exp_no_limit_cb.isChecked() is True
    assert view.max_exp_spin.isEnabled() is False

    # Edit fields including float delay and max_experience_years = 0 (distinct from None!).
    view.enabled_cb.setChecked(True)
    view.max_new_spin.setValue(150)
    view.page_size_spin.setValue(40)
    view.delay_spin.setValue(1.75)
    view.dropdowns["countries"].set_values(["EG"])
    view.dropdowns["work_modes"].set_values(["remote", "hybrid"])
    view.dropdowns["work_types"].set_values(["full_time"])
    view.max_exp_no_limit_cb.setChecked(False)
    view.max_exp_spin.setValue(0)
    assert view.max_exp_spin.isEnabled() is True

    view.save_btn.click()
    qapp.processEvents()
    assert len(changed_calls) == 1

    reloaded = load_config(ctx.paths)
    assert reloaded.wuzzuf.enabled is True
    assert reloaded.wuzzuf.max_new_per_run == 150
    assert reloaded.wuzzuf.page_size == 40
    assert reloaded.wuzzuf.request_delay_seconds == pytest.approx(1.75)
    assert reloaded.wuzzuf.countries == ["EG"]
    assert reloaded.wuzzuf.cities == ["Giza"]
    assert reloaded.wuzzuf.work_modes == ["remote", "hybrid"]
    assert reloaded.wuzzuf.work_types == ["full_time"]
    assert reloaded.wuzzuf.max_experience_years == 0
    assert reloaded.wuzzuf.max_experience_years is not None

    # Unrelated config keys remain intact.
    assert reloaded.fetch_interval_minutes == 30
    assert reloaded.filter_keywords == ["python", "fastapi"]
    assert reloaded.ai_model == "gpt-4o-mini"
    assert reloaded.desktop.theme == "light"

    # Switch back to No limit (None) and verify round-trip.
    view.max_exp_no_limit_cb.setChecked(True)
    view.save_btn.click()
    qapp.processEvents()
    reloaded2 = load_config(ctx.paths)
    assert reloaded2.wuzzuf.max_experience_years is None

    # Retranslate to Arabic RTL cleanly.
    view.retranslate_ui(Translator("ar"))
    qapp.processEvents()
    assert view.layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert "وظّف" in view.heading_lbl.text()


def test_wuzzuf_view_rescan_confirmation_and_cursor_reset(qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from jobscraper.desktop.views.sources_wuzzuf import WuzzufSourcesView
    from jobscraper.wuzzuf import MAX_PAGES

    ctx = bootstrap_context(tmp_path / ".jobscraper")
    ctx.config.wuzzuf.page_size = 30
    ctx.db.upsert_source("wuzzuf", name="Wuzzuf", kind="wuzzuf", enabled=True)
    ctx.db.update_source_state("wuzzuf", cursor="2026-01-01T00:00:00Z")

    view = WuzzufSourcesView(ctx)
    view.show()
    qapp.processEvents()

    captured_text: list[str] = []

    def _decline(_parent, _title, text, *_args, **_kwargs):
        captured_text.append(text)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", _decline)
    view.rescan_btn.click()
    qapp.processEvents()

    assert captured_text
    assert f"{MAX_PAGES * 30}" in captured_text[0]
    assert "30" in captured_text[0]
    assert ctx.db.get_source("wuzzuf")["cursor"] == "2026-01-01T00:00:00Z"

    def _confirm(_parent, _title, text, *_args, **_kwargs):
        captured_text.append(text)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", _confirm)
    view.rescan_btn.click()
    qapp.processEvents()
    assert ctx.db.get_source("wuzzuf")["cursor"] is None


