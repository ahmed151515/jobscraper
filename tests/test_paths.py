from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from jobscraper import paths as paths_module


def _git():
    executable = shutil.which("git")
    if executable is None:
        pytest.skip("git is not installed")
    return executable


def _project(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    return project


def _legacy(tmp_path):
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    (legacy / "config.json").write_text("legacy", encoding="utf-8")
    (legacy / "data.db").write_bytes(b"legacy-data")
    (legacy / "whatsapp-session.db").write_bytes(b"session")
    (legacy / "logs").mkdir()
    (legacy / "logs" / "jobscraper.log").write_text("old", encoding="utf-8")
    return legacy


def test_legacy_import_copies_missing_files_without_overwriting(tmp_path, monkeypatch):
    project = _project(tmp_path)
    target = project / ".jobscraper"
    target.mkdir()
    (target / "config.json").write_text("mine", encoding="utf-8")

    legacy = _legacy(tmp_path)
    monkeypatch.setattr(paths_module, "_legacy_data_root", lambda: legacy)
    monkeypatch.chdir(project)

    created = paths_module.AppPaths.create()

    assert (created.root / "config.json").read_text(encoding="utf-8") == "mine"
    assert (created.root / "data.db").read_bytes() == b"legacy-data"
    assert (created.root / "whatsapp-session.db").read_bytes() == b"session"
    assert (
        created.root / "logs" / "jobscraper.log"
    ).read_text(encoding="utf-8") == "old"


def test_legacy_import_skips_unignored_git_worktree(tmp_path, monkeypatch):
    project = _project(tmp_path)
    (project / ".git").mkdir()
    legacy = _legacy(tmp_path)
    monkeypatch.setattr(paths_module, "_legacy_data_root", lambda: legacy)
    monkeypatch.setattr(paths_module, "_git_ignores", lambda base, target: False)
    monkeypatch.chdir(project)

    created = paths_module.AppPaths.create()

    assert not (created.root / "whatsapp-session.db").exists()
    assert not (created.root / "config.json").exists()


def test_legacy_import_runs_in_ignored_git_worktree(tmp_path, monkeypatch):
    project = _project(tmp_path)
    (project / ".git").mkdir()
    legacy = _legacy(tmp_path)
    monkeypatch.setattr(paths_module, "_legacy_data_root", lambda: legacy)
    monkeypatch.setattr(paths_module, "_git_ignores", lambda base, target: True)
    monkeypatch.chdir(project)

    created = paths_module.AppPaths.create()

    assert (created.root / "whatsapp-session.db").read_bytes() == b"session"


def test_legacy_import_ignores_non_project_folder(tmp_path, monkeypatch):
    plain = tmp_path / "plain"
    plain.mkdir()
    legacy = _legacy(tmp_path)
    monkeypatch.setattr(paths_module, "_legacy_data_root", lambda: legacy)
    monkeypatch.chdir(plain)

    created = paths_module.AppPaths.create()

    assert not (created.root / "whatsapp-session.db").exists()


def test_legacy_import_without_session_copies_config_and_data(
    tmp_path, monkeypatch
):
    project = _project(tmp_path)
    legacy = _legacy(tmp_path)
    (legacy / "whatsapp-session.db").unlink()
    monkeypatch.setattr(paths_module, "_legacy_data_root", lambda: legacy)
    monkeypatch.chdir(project)

    created = paths_module.AppPaths.create()

    assert (created.root / "config.json").read_text(encoding="utf-8") == "legacy"
    assert (created.root / "data.db").read_bytes() == b"legacy-data"
    assert not (created.root / "whatsapp-session.db").exists()


def test_legacy_import_runs_once_without_session(tmp_path, monkeypatch):
    project = _project(tmp_path)
    legacy = _legacy(tmp_path)
    (legacy / "whatsapp-session.db").unlink()
    monkeypatch.setattr(paths_module, "_legacy_data_root", lambda: legacy)
    monkeypatch.chdir(project)

    created = paths_module.AppPaths.create()
    (created.root / "config.json").unlink()

    paths_module.AppPaths.create()

    assert not (created.root / "config.json").exists()
    assert (created.root / ".legacy-imported").exists()


def test_legacy_import_does_not_leave_a_partial_session(tmp_path, monkeypatch):
    project = _project(tmp_path)
    legacy = _legacy(tmp_path)
    real_copy = paths_module.shutil.copy2

    def interrupted(source, target):
        if Path(source).name == "whatsapp-session.db":
            Path(target).write_bytes(b"partial")
            raise OSError("interrupted")
        real_copy(source, target)

    monkeypatch.setattr(paths_module.shutil, "copy2", interrupted)
    monkeypatch.setattr(paths_module, "_legacy_data_root", lambda: legacy)
    monkeypatch.chdir(project)

    created = paths_module.AppPaths.create()

    assert not (created.root / "whatsapp-session.db").exists()
    assert not (created.root / "whatsapp-session.db.importing").exists()


def test_legacy_import_copies_session_last(tmp_path, monkeypatch):
    project = _project(tmp_path)
    legacy = _legacy(tmp_path)
    copied: list[str] = []
    real_copy = paths_module.shutil.copy2

    def record(source, target):
        copied.append(Path(source).name)
        real_copy(source, target)

    monkeypatch.setattr(paths_module.shutil, "copy2", record)
    monkeypatch.setattr(paths_module, "_legacy_data_root", lambda: legacy)
    monkeypatch.chdir(project)

    paths_module.AppPaths.create()

    assert copied[-1] == "whatsapp-session.db"


def test_legacy_import_skips_when_only_child_file_is_ignored(
    tmp_path, monkeypatch
):
    project = _project(tmp_path)
    subprocess.run([_git(), "-C", str(project), "init", "-q"], check=True)
    (project / ".gitignore").write_text(
        "whatsapp-session.db\n", encoding="utf-8"
    )
    legacy = _legacy(tmp_path)
    monkeypatch.setattr(paths_module, "_legacy_data_root", lambda: legacy)
    monkeypatch.chdir(project)

    created = paths_module.AppPaths.create()

    assert not (created.root / "config.json").exists()
    assert not (created.root / "whatsapp-session.db").exists()


def test_legacy_import_runs_when_data_directory_is_ignored(
    tmp_path, monkeypatch
):
    project = _project(tmp_path)
    subprocess.run([_git(), "-C", str(project), "init", "-q"], check=True)
    (project / ".gitignore").write_text(".jobscraper/\n", encoding="utf-8")
    legacy = _legacy(tmp_path)
    monkeypatch.setattr(paths_module, "_legacy_data_root", lambda: legacy)
    monkeypatch.chdir(project)

    created = paths_module.AppPaths.create()

    assert (created.root / "whatsapp-session.db").read_bytes() == b"session"


@pytest.mark.skipif(
    paths_module.os.name != "nt", reason="Windows subprocess flags only"
)
def test_git_ignores_uses_create_no_window_on_windows(tmp_path, monkeypatch):
    project = _project(tmp_path)
    (project / ".git").mkdir()
    target = project / ".jobscraper"
    target.mkdir()
    captured: dict[str, object] = {}

    def fake_run(cmd, **kwargs):
        captured["kwargs"] = kwargs
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(paths_module.subprocess, "run", fake_run)

    assert paths_module._git_ignores(project, target) is True
    assert captured["kwargs"]["creationflags"] == subprocess.CREATE_NO_WINDOW
