from __future__ import annotations

from jobscraper import whatsapp


def test_silenced_output_tolerates_missing_streams(monkeypatch):
    monkeypatch.setattr(whatsapp.sys, "stdout", None)
    monkeypatch.setattr(whatsapp.sys, "stderr", None)

    with whatsapp._silenced_fd_output():
        pass
