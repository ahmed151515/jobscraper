from __future__ import annotations

from jobscraper import paths as paths_module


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


def test_git_ignore_check_probes_a_file_inside_target(tmp_path, monkeypatch):
    from types import SimpleNamespace

    captured: dict[str, list[str]] = {}

    def fake_run(args, **kwargs):
        captured["args"] = args
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(paths_module, "_git_worktree", lambda base: base)
    monkeypatch.setattr(paths_module.subprocess, "run", fake_run)

    ignored = paths_module._git_ignores(tmp_path, tmp_path / ".jobscraper")

    assert ignored is True
    assert captured["args"][-1].endswith("whatsapp-session.db")
