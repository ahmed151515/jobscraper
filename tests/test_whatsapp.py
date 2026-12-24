from __future__ import annotations

from pathlib import Path

import pytest

from jobscraper import whatsapp


def test_silenced_output_tolerates_missing_streams(monkeypatch):
    monkeypatch.setattr(whatsapp.sys, "stdout", None)
    monkeypatch.setattr(whatsapp.sys, "stderr", None)

    with whatsapp._silenced_fd_output():
        pass


def test_client_outdated_sets_clear_error_and_fatal(tmp_path: Path):
    session = whatsapp.WhatsAppSession(tmp_path / "whatsapp-session.db")
    session._on_client_outdated(None, object())

    assert session.fatal.is_set()
    assert "405" in str(session.error)
    assert "outdated" in str(session.error).lower()

    # Subsequent disconnect must not mask the Client outdated error.
    session._on_disconnected(None, object())
    assert "outdated" in str(session.error).lower()


def test_client_outdated_overrides_generic_disconnect(tmp_path: Path):
    session = whatsapp.WhatsAppSession(tmp_path / "whatsapp-session.db")
    session._on_disconnected(None, object())
    assert "disconnected" in str(session.error).lower()

    session._on_client_outdated(None, object())
    assert "outdated" in str(session.error).lower()


def test_client_outdated_ignored_after_connected_session_stops(tmp_path: Path):
    session = whatsapp.WhatsAppSession(tmp_path / "whatsapp-session.db")
    session.connected.set()
    session._stopping = True
    session._on_client_outdated(None, object())

    assert not session.fatal.is_set()
    assert session.error is None


def test_client_outdated_survives_stop_after_generic_disconnect(tmp_path: Path):
    session = whatsapp.WhatsAppSession(tmp_path / "whatsapp-session.db")
    session._on_disconnected(None, object())
    session._stopping = True
    session._on_client_outdated(None, object())

    assert "405" in str(session.error)
    assert "outdated" in str(session.error).lower()


def test_start_surfaces_outdated_when_disconnect_precedes_it(monkeypatch, tmp_path: Path):
    handlers = {}

    class FakeEvent:
        def qr(self, fn):
            return fn

        def __call__(self, ev_type):
            def register(fn):
                handlers[ev_type] = fn
                return fn

            return register

    class FakeClient:
        def __init__(self, path, uuid=None):
            self.event = FakeEvent()

        def connect(self):
            handlers[whatsapp.DisconnectedEv](self, object())

        def stop(self):
            handlers[whatsapp.ClientOutdatedEv](self, object())

    monkeypatch.setattr(whatsapp, "NewClient", FakeClient)
    session_db = tmp_path / "whatsapp-session.db"
    session_db.write_bytes(b"sqlite")
    session = whatsapp.WhatsAppSession(session_db, allow_qr=True, timeout=1.0)

    with pytest.raises(whatsapp.WhatsAppError, match="405"):
        session.start()
    assert "outdated" in str(session.error).lower()


def test_start_registers_client_outdated_handler(monkeypatch, tmp_path: Path):
    registered = []

    class FakeEvent:
        def qr(self, fn):
            return fn

        def __call__(self, ev_type):
            def register(fn):
                registered.append(ev_type)
                return fn

            return register

    class FakeClient:
        def __init__(self, path, uuid=None):
            self.event = FakeEvent()

        def connect(self):
            pass

        def stop(self):
            pass

    monkeypatch.setattr(whatsapp, "NewClient", FakeClient)
    session_db = tmp_path / "whatsapp-session.db"
    session_db.write_bytes(b"sqlite")
    session = whatsapp.WhatsAppSession(session_db, allow_qr=True, timeout=0.05)

    with pytest.raises(whatsapp.WhatsAppError):
        session.start()

    assert whatsapp.ClientOutdatedEv in registered
