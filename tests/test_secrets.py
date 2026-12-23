from __future__ import annotations

import hashlib
import shutil
import uuid

import pytest

from jobscraper.paths import AppPaths
from jobscraper.secrets import (
    API_KEY_ACCOUNT,
    delete_api_key,
    get_api_key,
    keyring_service_name,
    save_api_key,
)


class FakeKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self.store.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self.store[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        if (service_name, username) not in self.store:
            from keyring.errors import PasswordDeleteError

            raise PasswordDeleteError("missing")
        del self.store[(service_name, username)]


def test_keyring_save_read_delete_scoped_by_instance_id(tmp_path, monkeypatch):
    monkeypatch.delenv("JOBSCRAPER_AI_API_KEY", raising=False)
    backend = FakeKeyring()
    paths_a = AppPaths.create(tmp_path / "project-a" / ".jobscraper")
    paths_b = AppPaths.create(tmp_path / "project-b" / ".jobscraper")

    save_api_key(paths_a, "key-a", backend=backend)
    save_api_key(paths_b, "key-b", backend=backend)

    assert get_api_key(paths_a, backend=backend) == "key-a"
    assert get_api_key(paths_b, backend=backend) == "key-b"
    assert not paths_a.secrets.exists()
    assert not paths_b.secrets.exists()

    instance_a = paths_a.instance_id.read_text(encoding="utf-8").strip()
    instance_b = paths_b.instance_id.read_text(encoding="utf-8").strip()
    assert str(uuid.UUID(instance_a)) == instance_a
    assert str(uuid.UUID(instance_b)) == instance_b
    assert instance_a != instance_b
    assert keyring_service_name(paths_a) == f"jobscraper:{instance_a}"
    assert keyring_service_name(paths_b) == f"jobscraper:{instance_b}"
    assert backend.store[(f"jobscraper:{instance_a}", API_KEY_ACCOUNT)] == "key-a"

    save_api_key(paths_a, "", backend=backend)
    assert get_api_key(paths_a, backend=backend) == ""
    assert get_api_key(paths_b, backend=backend) == "key-b"

    delete_api_key(paths_a, backend=backend)  # deleting missing entry is a no-op


def test_moving_data_dir_preserves_saved_api_key_via_instance_id(tmp_path, monkeypatch):
    monkeypatch.delenv("JOBSCRAPER_AI_API_KEY", raising=False)
    backend = FakeKeyring()
    original = AppPaths.create(tmp_path / "old-location" / ".jobscraper")
    save_api_key(original, "portable-key", backend=backend)
    original_service = keyring_service_name(original)

    moved_dir = tmp_path / "new-location" / ".jobscraper"
    shutil.move(str(original.root), str(moved_dir))
    moved = AppPaths.create(moved_dir)

    assert get_api_key(moved, backend=backend) == "portable-key"
    assert keyring_service_name(moved) == original_service


def test_legacy_fallback_returns_key_even_when_instance_id_write_fails(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("JOBSCRAPER_AI_API_KEY", raising=False)
    backend = FakeKeyring()
    paths = AppPaths.create(tmp_path / "readonly-legacy" / ".jobscraper").ensure()
    legacy_digest = hashlib.sha256(str(paths.root.resolve()).encode("utf-8")).hexdigest()[:16]
    legacy_service = f"jobscraper:{legacy_digest}"
    backend.store[(legacy_service, API_KEY_ACCOUNT)] = "legacy-readonly-key"

    def deny_write(*args, **kwargs):
        raise PermissionError("read-only")

    monkeypatch.setattr("jobscraper.secrets._write_instance_id", deny_write)

    assert get_api_key(paths, backend=backend) == "legacy-readonly-key"
    assert backend.store[(legacy_service, API_KEY_ACCOUNT)] == "legacy-readonly-key"


def test_legacy_path_hash_keyring_entry_falls_back_and_migrates(tmp_path, monkeypatch):
    monkeypatch.delenv("JOBSCRAPER_AI_API_KEY", raising=False)
    backend = FakeKeyring()
    paths = AppPaths.create(tmp_path / "upgraded" / ".jobscraper").ensure()
    legacy_digest = hashlib.sha256(str(paths.root.resolve()).encode("utf-8")).hexdigest()[:16]
    legacy_service = f"jobscraper:{legacy_digest}"
    backend.store[(legacy_service, API_KEY_ACCOUNT)] = "legacy-secret"

    assert get_api_key(paths, backend=backend) == "legacy-secret"
    assert paths.instance_id.exists()
    new_service = keyring_service_name(paths)
    assert new_service != legacy_service
    assert backend.store[(new_service, API_KEY_ACCOUNT)] == "legacy-secret"
    assert (legacy_service, API_KEY_ACCOUNT) not in backend.store

    # Survives subsequent move after migration
    moved_dir = tmp_path / "upgraded-moved" / ".jobscraper"
    shutil.move(str(paths.root), str(moved_dir))
    moved = AppPaths.create(moved_dir)
    assert get_api_key(moved, backend=backend) == "legacy-secret"


def test_delete_api_key_clears_legacy_entry_too(tmp_path, monkeypatch):
    monkeypatch.delenv("JOBSCRAPER_AI_API_KEY", raising=False)
    backend = FakeKeyring()
    paths = AppPaths.create(tmp_path / "legacy-del" / ".jobscraper").ensure()
    legacy_digest = hashlib.sha256(str(paths.root.resolve()).encode("utf-8")).hexdigest()[:16]
    legacy_service = f"jobscraper:{legacy_digest}"
    backend.store[(legacy_service, API_KEY_ACCOUNT)] = "old-key"

    delete_api_key(paths, backend=backend)

    assert (legacy_service, API_KEY_ACCOUNT) not in backend.store
    assert get_api_key(paths, backend=backend) == ""


class BrokenKeyring:
    def get_password(self, service_name: str, username: str) -> str | None:
        raise RuntimeError("keyring locked")

    def set_password(self, service_name: str, username: str, password: str) -> None:
        raise RuntimeError("keyring locked")

    def delete_password(self, service_name: str, username: str) -> None:
        raise RuntimeError("keyring locked")


def test_env_var_overrides_keyring_even_when_keyring_fails(app_paths, monkeypatch):
    from jobscraper.secrets import api_key_source

    monkeypatch.setenv("JOBSCRAPER_AI_API_KEY", "env-override")

    assert get_api_key(app_paths, backend=BrokenKeyring()) == "env-override"
    assert api_key_source(app_paths, backend=BrokenKeyring()) == "environment"


def test_api_key_source_reports_keyring_and_none(app_paths, monkeypatch):
    from jobscraper.secrets import api_key_source

    monkeypatch.delenv("JOBSCRAPER_AI_API_KEY", raising=False)
    backend = FakeKeyring()

    assert api_key_source(app_paths, backend=backend) == "none"
    save_api_key(app_paths, "stored-key", backend=backend)
    assert api_key_source(app_paths, backend=backend) == "keyring"


def test_unavailable_or_failing_keyring_fails_closed_without_plaintext_fallback(
    app_paths, monkeypatch
):
    from jobscraper.config import ConfigError

    monkeypatch.delenv("JOBSCRAPER_AI_API_KEY", raising=False)

    with pytest.raises(ConfigError, match="JOBSCRAPER_AI_API_KEY"):
        save_api_key(app_paths, "secret-value", backend=BrokenKeyring())
    assert not app_paths.secrets.exists()

    with pytest.raises(ConfigError, match="JOBSCRAPER_AI_API_KEY"):
        get_api_key(app_paths, backend=BrokenKeyring())

    with pytest.raises(ConfigError, match="JOBSCRAPER_AI_API_KEY"):
        delete_api_key(app_paths, backend=BrokenKeyring())


def test_default_backend_rejects_fail_and_null_keyrings(app_paths, monkeypatch):
    import keyring
    from keyring.backends import fail, null

    from jobscraper.config import ConfigError

    monkeypatch.delenv("JOBSCRAPER_AI_API_KEY", raising=False)

    for unavailable in (fail.Keyring(), null.Keyring()):
        monkeypatch.setattr(keyring, "get_keyring", lambda b=unavailable: b)
        with pytest.raises(ConfigError, match="JOBSCRAPER_AI_API_KEY"):
            save_api_key(app_paths, "secret-value")
        assert not app_paths.secrets.exists()


def test_legacy_secrets_warning_detects_without_modifying_or_leaking(app_paths):
    import json

    from jobscraper.secrets import legacy_secrets_warning

    assert legacy_secrets_warning(app_paths) is None

    original = json.dumps({"ai_api_key": "plain-text-secret"})
    app_paths.secrets.write_text(original, encoding="utf-8")

    warning = legacy_secrets_warning(app_paths)
    assert warning is not None
    assert "js config set ai.api_key -" in warning
    assert "delete" in warning.lower()
    assert "secrets.json" in warning
    assert "plain-text-secret" not in warning
    assert app_paths.secrets.read_text(encoding="utf-8") == original

    app_paths.secrets.write_text(json.dumps({"ai_api_key": "   "}), encoding="utf-8")
    assert legacy_secrets_warning(app_paths) is None


def test_config_reexports_secret_helpers(app_paths, monkeypatch):
    from jobscraper import config as config_module

    monkeypatch.delenv("JOBSCRAPER_AI_API_KEY", raising=False)
    backend = FakeKeyring()
    config_module.save_api_key(app_paths, "reexport-key", backend=backend)
    assert config_module.get_api_key(app_paths, backend=backend) == "reexport-key"
    assert config_module.api_key_source(app_paths, backend=backend) == "keyring"
    config_module.delete_api_key(app_paths, backend=backend)
    assert config_module.api_key_source(app_paths, backend=backend) == "none"
    assert config_module.legacy_secrets_warning(app_paths) is None
