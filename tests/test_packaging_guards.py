"""Tests for packaging/verify_archive.py release guard checks."""

from __future__ import annotations

import importlib.util
import io
import tarfile
import zipfile
from pathlib import Path

import pytest

_GUARD_PATH = Path(__file__).resolve().parents[1] / "packaging" / "verify_archive.py"


def _load_guard():
    spec = importlib.util.spec_from_file_location("verify_archive", _GUARD_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = _load_guard()


def _write_zip(path: Path, members: list[str]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for member in members:
            zf.writestr(member, b"ok")
    return path


def _write_targz(path: Path, members: list[str]) -> Path:
    with tarfile.open(path, "w:gz") as tf:
        for member in members:
            data = b"ok"
            info = tarfile.TarInfo(name=member)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return path


def test_clean_cli_zip_and_targz_pass(tmp_path: Path) -> None:
    win = _write_zip(
        tmp_path / "job-scraper-0.1.1-windows-x64.zip",
        [
            "JobScraper/js.exe",
            "JobScraper/jsw.exe",
            "JobScraper/_internal/python311.dll",
            "JobScraper/_internal/jobscraper/migrations/003_review_outcome_and_observability.sql",
        ],
    )
    linux = _write_targz(
        tmp_path / "job-scraper-0.1.1-linux-x64.tar.gz",
        [
            "JobScraper/js",
            "JobScraper/_internal/libmagic.so.1",
            "JobScraper/_internal/magic.mgc",
        ],
    )
    assert guard.verify_archive_contents(win, kind="cli") == []
    assert guard.verify_archive_contents(linux, kind="cli") == []


def test_clean_desktop_zip_and_targz_pass(tmp_path: Path) -> None:
    win = _write_zip(
        tmp_path / "job-scraper-desktop-0.1.1-windows-x64.zip",
        [
            "JobScraperDesktop/JobScraperDesktop.exe",
            "JobScraperDesktop/js.exe",
            "JobScraperDesktop/jsw.exe",
            "JobScraperDesktop/_internal/PySide6/Qt6Core.dll",
            "JobScraperDesktop/_internal/PySide6/Qt6Widgets.dll",
        ],
    )
    linux = _write_targz(
        tmp_path / "job-scraper-desktop-0.1.1-linux-x64.tar.gz",
        [
            "JobScraperDesktop/JobScraperDesktop",
            "JobScraperDesktop/js",
            "JobScraperDesktop/_internal/PySide6/Qt/lib/libQt6Core.so.6",
        ],
    )
    assert guard.verify_archive_contents(win, kind="desktop") == []
    assert guard.verify_archive_contents(linux, kind="desktop") == []


@pytest.mark.parametrize(
    "bad_member,expected_fragment",
    [
        ("JobScraper/.jobscraper/config.json", ".jobscraper"),
        ("JobScraper/data.db", ".db"),
        ("JobScraper/_internal/whatsapp-session.db", ".db"),
        ("JobScraper/secrets.json", "secrets.json"),
        ("JobScraper/logs/console-output.log", ".log"),
        ("JobScraper/_internal/PySide6/Qt6Core.dll", "Qt/PySide6"),
        ("JobScraper/_internal/shiboken6/shiboken6.abi3.so", "Qt/PySide6"),
        ("JobScraper/_internal/libQt6Widgets.so.6", "Qt/PySide6"),
    ],
)
def test_cli_archive_rejects_leaks_and_qt(
    tmp_path: Path, bad_member: str, expected_fragment: str
) -> None:
    archive = _write_zip(
        tmp_path / "bad-cli.zip",
        ["JobScraper/js.exe", "JobScraper/jsw.exe", bad_member],
    )
    errors = guard.verify_archive_contents(archive, kind="cli")
    assert any(expected_fragment in err for err in errors), errors


def test_desktop_archive_rejects_leaks_and_missing_qt(tmp_path: Path) -> None:
    archive = _write_zip(
        tmp_path / "bad-desktop.zip",
        [
            "JobScraperDesktop/JobScraperDesktop.exe",
            "JobScraperDesktop/js.exe",
            "JobScraperDesktop/jsw.exe",
            "JobScraperDesktop/.jobscraper/data.db",
            "JobScraperDesktop/secrets.json",
            "JobScraperDesktop/jobscraper.log",
        ],
    )
    errors = guard.verify_archive_contents(archive, kind="desktop")
    assert any(".jobscraper" in err for err in errors)
    assert any("secrets.json" in err for err in errors)
    assert any(".log" in err for err in errors)
    assert any("PySide6" in err for err in errors)


def test_version_parity_and_mismatch(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    init_py = tmp_path / "__init__.py"
    pyproject.write_text('[project]\nname = "job-scraper"\nversion = "0.1.1"\n', encoding="utf-8")
    init_py.write_text('__version__ = "0.1.1"\n', encoding="utf-8")

    assert guard.verify_versions("v0.1.1", pyproject, init_py) == []
    assert guard.verify_versions("0.1.1", pyproject, init_py) == []

    mismatch_tag = guard.verify_versions("v0.2.0", pyproject, init_py)
    assert len(mismatch_tag) == 2
    assert any("pyproject.toml=0.1.1" in err for err in mismatch_tag)

    init_py.write_text('__version__ = "0.1.2"\n', encoding="utf-8")
    drift = guard.verify_versions("v0.1.1", pyproject, init_py)
    assert any("0.1.2" in err for err in drift)
    assert guard.main(["--tag", "v0.1.1", "--pyproject", str(pyproject), "--init", str(init_py), "--check-versions-only"]) == 1
