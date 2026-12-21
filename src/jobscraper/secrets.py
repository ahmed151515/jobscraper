"""OS keyring secret storage and legacy `secrets.json` detection."""

from __future__ import annotations

import hashlib
import json
import os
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


def keyring_service_name(paths: AppPaths) -> str:
    """Return the keyring service name scoped to the resolved data directory."""
    resolved = str(paths.root.resolve())
    digest = hashlib.sha256(resolved.encode("utf-8")).hexdigest()[:16]
    return f"{KEYRING_SERVICE_PREFIX}:{digest}"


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


def delete_api_key(
    paths: AppPaths,
    *,
    backend: KeyringBackend | None = None,
) -> None:
    """Delete the AI API key from the OS keyring if present."""
    active = _resolve_backend(backend)
    service = keyring_service_name(paths)
    try:
        active.delete_password(service, API_KEY_ACCOUNT)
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


def get_api_key(
    paths: AppPaths,
    *,
    backend: KeyringBackend | None = None,
) -> str:
    """Return the AI API key from `JOBSCRAPER_AI_API_KEY` or the OS keyring."""
    env = os.environ.get(ENV_API_KEY, "").strip()
    if env:
        return env
    active = _resolve_backend(backend)
    service = keyring_service_name(paths)
    try:
        value = active.get_password(service, API_KEY_ACCOUNT)
    except Exception as exc:
        raise _keyring_error(
            "failed to read AI API key from OS keyring", exc
        ) from exc
    return str(value or "").strip()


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
