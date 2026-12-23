"""OS keyring secret storage and legacy `secrets.json` detection."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import uuid
from typing import Any, Protocol

from .paths import AppPaths

ENV_API_KEY = "JOBSCRAPER_AI_API_KEY"
KEYRING_SERVICE_PREFIX = "jobscraper"
API_KEY_ACCOUNT = "ai_api_key"


class KeyringBackend(Protocol):
    """Minimal credential store interface matching the `keyring` module."""

    def get_password(self, service_name: str, username: str) -> str | None: ...

    def set_password(self, service_name: str, username: str, password: str) -> None: ...

    def delete_password(self, service_name: str, username: str) -> None: ...


def _keyring_error(reason: str, exc: BaseException | None = None) -> Exception:
    from .config import ConfigError

    detail = f": {exc}" if exc is not None else ""
    return ConfigError(
        f"{reason}{detail}. Set {ENV_API_KEY} in your environment instead."
    )


def _default_keyring_backend() -> KeyringBackend:
    try:
        import keyring
        from keyring.backends import fail, null
    except Exception as exc:
        raise _keyring_error("OS keyring library is unavailable", exc) from exc
    try:
        active = keyring.get_keyring()
    except Exception as exc:
        raise _keyring_error("OS keyring backend could not be initialized", exc) from exc
    if isinstance(active, (fail.Keyring, null.Keyring)):
        raise _keyring_error("OS keyring backend is unavailable")
    return active


def _resolve_backend(backend: KeyringBackend | None) -> KeyringBackend:
    return backend if backend is not None else _default_keyring_backend()


def read_instance_id(paths: AppPaths) -> str | None:
    """Return the validated non-secret UUID stored in ``.jobscraper/instance_id``."""
    try:
        raw = paths.instance_id.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not raw:
        return None
    try:
        return str(uuid.UUID(raw))
    except ValueError:
        return None


def _write_instance_id(paths: AppPaths, instance_id: str) -> None:
    paths.root.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        prefix=".instance_id.", suffix=".tmp", dir=str(paths.root)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(f"{instance_id}\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, paths.instance_id)
        if os.name != "nt":
            try:
                paths.instance_id.chmod(0o644)
            except OSError:
                pass
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def get_or_create_instance_id(paths: AppPaths) -> str:
    """Read or initialize the non-secret random UUID identifying this data directory."""
    existing = read_instance_id(paths)
    if existing is not None:
        return existing
    created = str(uuid.uuid4())
    _write_instance_id(paths, created)
    return created


def legacy_keyring_service_name(paths: AppPaths) -> str:
    """Return the legacy keyring service name hashed from the resolved data path."""
    resolved = str(paths.root.resolve())
    digest = hashlib.sha256(resolved.encode("utf-8")).hexdigest()[:16]
    return f"{KEYRING_SERVICE_PREFIX}:{digest}"


def keyring_service_name(paths: AppPaths) -> str:
    """Return the keyring service name scoped to this data directory's ``instance_id``."""
    return f"{KEYRING_SERVICE_PREFIX}:{get_or_create_instance_id(paths)}"


def _delete_ignoring_missing(backend: KeyringBackend, service: str) -> None:
    try:
        backend.delete_password(service, API_KEY_ACCOUNT)
    except Exception as exc:
        try:
            from keyring.errors import PasswordDeleteError
        except Exception:
            PasswordDeleteError = None  # type: ignore[assignment,misc]
        if PasswordDeleteError is not None and isinstance(exc, PasswordDeleteError):
            return
        raise _keyring_error(
            "failed to delete AI API key from OS keyring", exc
        ) from exc


def load_secrets(paths: AppPaths) -> dict[str, Any]:
    """Read legacy plain-text `secrets.json` if present (read-only)."""
    if not paths.secrets.exists():
        return {}
    try:
        data = json.loads(paths.secrets.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_api_key(
    paths: AppPaths,
    api_key: str,
    *,
    backend: KeyringBackend | None = None,
) -> None:
    """Save the AI API key to the OS keyring, or delete it when empty."""
    cleaned = api_key.strip()
    if not cleaned:
        delete_api_key(paths, backend=backend)
        return
    active = _resolve_backend(backend)
    service = keyring_service_name(paths)
    try:
        active.set_password(service, API_KEY_ACCOUNT, cleaned)
    except Exception as exc:
        raise _keyring_error("failed to save AI API key to OS keyring", exc) from exc
    legacy_service = legacy_keyring_service_name(paths)
    if legacy_service != service:
        try:
            _delete_ignoring_missing(active, legacy_service)
        except Exception:
            pass


def delete_api_key(
    paths: AppPaths,
    *,
    backend: KeyringBackend | None = None,
) -> None:
    """Delete the AI API key from the OS keyring (including any legacy entry)."""
    active = _resolve_backend(backend)
    instance_id = read_instance_id(paths)
    if instance_id is not None:
        _delete_ignoring_missing(active, f"{KEYRING_SERVICE_PREFIX}:{instance_id}")
    _delete_ignoring_missing(active, legacy_keyring_service_name(paths))


def get_api_key(
    paths: AppPaths,
    *,
    backend: KeyringBackend | None = None,
) -> str:
    """Return the AI API key from `JOBSCRAPER_AI_API_KEY` or the OS keyring.

    Falls back once to the legacy path-hashed keyring entry and migrates it to
    `jobscraper:<instance_id>` when found.
    """
    env = os.environ.get(ENV_API_KEY, "").strip()
    if env:
        return env
    active = _resolve_backend(backend)
    instance_id = read_instance_id(paths)
    if instance_id is not None:
        service = f"{KEYRING_SERVICE_PREFIX}:{instance_id}"
        try:
            value = active.get_password(service, API_KEY_ACCOUNT)
        except Exception as exc:
            raise _keyring_error(
                "failed to read AI API key from OS keyring", exc
            ) from exc
        cleaned = str(value or "").strip()
        if cleaned:
            return cleaned

    legacy_service = legacy_keyring_service_name(paths)
    try:
        legacy_value = active.get_password(legacy_service, API_KEY_ACCOUNT)
    except Exception as exc:
        raise _keyring_error(
            "failed to read AI API key from OS keyring", exc
        ) from exc
    cleaned_legacy = str(legacy_value or "").strip()
    if not cleaned_legacy:
        return ""

    # Best-effort one-time migration to instance_id-scoped service.
    try:
        target_id = instance_id or get_or_create_instance_id(paths)
        target_service = f"{KEYRING_SERVICE_PREFIX}:{target_id}"
        active.set_password(target_service, API_KEY_ACCOUNT, cleaned_legacy)
    except Exception:
        pass
    else:
        try:
            _delete_ignoring_missing(active, legacy_service)
        except Exception:
            pass
    return cleaned_legacy


def api_key_source(
    paths: AppPaths,
    *,
    backend: KeyringBackend | None = None,
) -> str:
    """Return `'environment'`, `'keyring'`, or `'none'` without exposing the key."""
    if os.environ.get(ENV_API_KEY, "").strip():
        return "environment"
    if get_api_key(paths, backend=backend):
        return "keyring"
    return "none"


def legacy_secrets_warning(paths: AppPaths) -> str | None:
    """Return a migration warning if legacy `secrets.json` holds `ai_api_key`."""
    data = load_secrets(paths)
    if not str(data.get("ai_api_key", "") or "").strip():
        return None
    return (
        f"Warning: legacy plain-text API key found in {paths.secrets}. "
        "Move it to the OS keyring with `js config set ai.api_key -` "
        "and then delete the legacy file."
    )
