"""Runtime configuration, secrets, and the filter fingerprint."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .hashing import filter_fingerprint
from .paths import AppPaths
from .secrets import (
    API_KEY_ACCOUNT,
    ENV_API_KEY,
    KEYRING_SERVICE_PREFIX,
    KeyringBackend,
    api_key_source,
    delete_api_key,
    get_api_key,
    keyring_service_name,
    legacy_secrets_warning,
    load_secrets,
    save_api_key,
)

CONFIG_VERSION = 1
DEFAULT_INTERVAL = 15
DEFAULT_AI_BACKEND = "api"
DEFAULT_AI_TIMEOUT = 180
DEFAULT_AI_BATCH_SIZE = 10
MIN_AI_BATCH_SIZE = 1
MAX_AI_BATCH_SIZE = 50
MIN_AI_TIMEOUT = 5
MAX_AI_TIMEOUT = 600
DEFAULT_WEB_PORT = 8765
DEFAULT_WUZZUF_MAX_NEW_PER_RUN = 200
MIN_WUZZUF_MAX_NEW_PER_RUN = 1
MAX_WUZZUF_MAX_NEW_PER_RUN = 1000
DEFAULT_WUZZUF_PAGE_SIZE = 25
MIN_WUZZUF_PAGE_SIZE = 10
MAX_WUZZUF_PAGE_SIZE = 50
DEFAULT_WUZZUF_REQUEST_DELAY_SECONDS = 1.0

AI_BACKENDS: dict[str, str] = {
    "api": "zero-tool",
    "claude": "zero-tool",
    "codex": "best-effort",
    "opencode": "best-effort, no Windows OS sandbox",
    "agy": "best-effort",
}
CLI_AI_BACKENDS: tuple[str, ...] = tuple(
    name for name in AI_BACKENDS if name != "api"
)


class ConfigError(RuntimeError):
    """Configuration is missing, invalid, or incomplete."""


@dataclass
class WuzzufSourceConfig:
    enabled: bool = False
    max_new_per_run: int = DEFAULT_WUZZUF_MAX_NEW_PER_RUN
    page_size: int = DEFAULT_WUZZUF_PAGE_SIZE
    request_delay_seconds: float = DEFAULT_WUZZUF_REQUEST_DELAY_SECONDS


def _parse_wuzzuf_config(data: dict[str, Any]) -> WuzzufSourceConfig:
    if "sources" not in data:
        return WuzzufSourceConfig()
    sources = data["sources"]
    if not isinstance(sources, dict):
        raise ConfigError("config.json `sources` must be an object")
    if "wuzzuf" not in sources:
        return WuzzufSourceConfig()
    raw = sources["wuzzuf"]
    if not isinstance(raw, dict):
        raise ConfigError("config.json `sources.wuzzuf` must be an object")

    enabled = raw.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigError("config.json sources.wuzzuf.enabled must be a boolean")

    max_new = raw.get("max_new_per_run", DEFAULT_WUZZUF_MAX_NEW_PER_RUN)
    if isinstance(max_new, bool) or not isinstance(max_new, int):
        raise ConfigError(
            "config.json sources.wuzzuf.max_new_per_run must be an integer"
        )

    page_size = raw.get("page_size", DEFAULT_WUZZUF_PAGE_SIZE)
    if isinstance(page_size, bool) or not isinstance(page_size, int):
        raise ConfigError("config.json sources.wuzzuf.page_size must be an integer")

    delay = raw.get("request_delay_seconds", DEFAULT_WUZZUF_REQUEST_DELAY_SECONDS)
    if isinstance(delay, bool) or not isinstance(delay, (int, float)):
        raise ConfigError(
            "config.json sources.wuzzuf.request_delay_seconds must be a number"
        )

    return WuzzufSourceConfig(
        enabled=enabled,
        max_new_per_run=max_new,
        page_size=page_size,
        request_delay_seconds=float(delay),
    )


@dataclass
class Config:
    schema_version: int = CONFIG_VERSION
    fetch_interval_minutes: int = DEFAULT_INTERVAL
    classify_when: str = "on_fetch"
    filter_mode: str = "keywords"
    filter_keywords: list[str] = field(default_factory=list)
    filter_ai_prompt: str = ""
    filter_version: int = 1
    filter_fingerprint: str = ""
    ai_backend: str = DEFAULT_AI_BACKEND
    ai_base_url: str = "http://127.0.0.1:11434/v1"
    ai_model: str = ""
    ai_binary_path: str = ""
    ai_timeout_seconds: int = DEFAULT_AI_TIMEOUT
    ai_batch_size: int = DEFAULT_AI_BATCH_SIZE
    web_host: str = "127.0.0.1"
    web_port: int = DEFAULT_WEB_PORT
    wuzzuf: WuzzufSourceConfig = field(default_factory=WuzzufSourceConfig)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "fetch": {"interval_minutes": self.fetch_interval_minutes},
            "classify": {"when": self.classify_when},
            "filter": {
                "mode": self.filter_mode,
                "keywords": list(self.filter_keywords),
                "ai_prompt": self.filter_ai_prompt,
                "version": self.filter_version,
                "fingerprint": self.filter_fingerprint,
            },
            "ai": {
                "backend": self.ai_backend,
                "base_url": self.ai_base_url,
                "model": self.ai_model,
                "binary_path": self.ai_binary_path,
                "timeout_seconds": self.ai_timeout_seconds,
                "batch_size": self.ai_batch_size,
            },
            "web": {"host": self.web_host, "port": self.web_port},
            "sources": {
                "wuzzuf": {
                    "enabled": self.wuzzuf.enabled,
                    "max_new_per_run": self.wuzzuf.max_new_per_run,
                    "page_size": self.wuzzuf.page_size,
                    "request_delay_seconds": self.wuzzuf.request_delay_seconds,
                }
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Config":
        if not isinstance(data, dict):
            raise ConfigError("config.json must contain a JSON object")
        try:
            fetch = data.get("fetch", {}) or {}
            classify = data.get("classify", {}) or {}
            filt = data.get("filter", {}) or {}
            ai = data.get("ai", {}) or {}
            web = data.get("web", {}) or {}
            for name, value in (
                ("fetch", fetch),
                ("classify", classify),
                ("filter", filt),
                ("ai", ai),
                ("web", web),
            ):
                if not isinstance(value, dict):
                    raise ConfigError(f"config.json `{name}` must be an object")
            keywords = filt.get("keywords", []) or []
            if not isinstance(keywords, list):
                raise ConfigError("config.json filter.keywords must be an array")
            raw_backend = ai.get("backend", DEFAULT_AI_BACKEND)
            if raw_backend is None:
                raw_backend = DEFAULT_AI_BACKEND
            if not isinstance(raw_backend, str):
                raise ConfigError("config.json ai.backend must be a string")
            ai_backend = raw_backend.strip()
            raw_binary = ai.get("binary_path", "")
            ai_binary_path = "" if raw_binary is None else str(raw_binary)
            raw_timeout = ai.get("timeout_seconds", DEFAULT_AI_TIMEOUT)
            if isinstance(raw_timeout, bool):
                raise ConfigError("config.json ai.timeout_seconds must be an integer")
            raw_batch = ai.get("batch_size", DEFAULT_AI_BATCH_SIZE)
            if isinstance(raw_batch, bool):
                raise ConfigError("config.json ai.batch_size must be an integer")
            wuzzuf = _parse_wuzzuf_config(data)
            return cls(
                schema_version=int(data.get("schema_version", CONFIG_VERSION)),
                fetch_interval_minutes=int(
                    fetch.get("interval_minutes", DEFAULT_INTERVAL)
                ),
                classify_when=str(classify.get("when", "on_fetch")),
                filter_mode=str(filt.get("mode", "keywords")),
                filter_keywords=[str(value) for value in keywords],
                filter_ai_prompt=str(filt.get("ai_prompt", "") or ""),
                filter_version=int(filt.get("version", 1)),
                filter_fingerprint=str(filt.get("fingerprint", "") or ""),
                ai_backend=ai_backend,
                ai_base_url=str(ai.get("base_url", "") or ""),
                ai_model=str(ai.get("model", "") or ""),
                ai_binary_path=ai_binary_path,
                ai_timeout_seconds=int(raw_timeout),
                ai_batch_size=int(raw_batch),
                web_host=str(web.get("host", "127.0.0.1") or "127.0.0.1"),
                web_port=int(web.get("port", DEFAULT_WEB_PORT)),
                wuzzuf=wuzzuf,
            )
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"invalid config.json: {exc}") from exc

    def current_filter_fingerprint(self) -> str:
        return filter_fingerprint(
            self.filter_mode, self.filter_keywords, self.filter_ai_prompt
        )


def _atomic_write_json(path: Path, data: dict[str, Any], mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        if os.name != "nt":
            try:
                path.chmod(mode)
            except OSError:
                pass
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def save_config(paths: AppPaths, config: Config) -> None:
    validate_config(config)
    _atomic_write_json(paths.config, config.to_dict())


def load_config(
    paths: AppPaths,
    *,
    create: bool = False,
    detect_manual_changes: bool = True,
) -> Config:
    if not paths.config.exists():
        if not create:
            raise ConfigError(
                f"config.json not found at {paths.config}. Run `js init` first."
            )
        config = Config(filter_fingerprint="")
        config.filter_fingerprint = config.current_filter_fingerprint()
        save_config(paths, config)
        return config

    try:
        raw = json.loads(paths.config.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"cannot read {paths.config}: {exc}") from exc

    config = Config.from_dict(raw)
    validate_config(config)

    computed = config.current_filter_fingerprint()
    changed = False
    if not config.filter_fingerprint:
        config.filter_fingerprint = computed
        changed = True
    elif detect_manual_changes and config.filter_fingerprint != computed:
        config.filter_version += 1
        config.filter_fingerprint = computed
        changed = True

    if changed:
        save_config(paths, config)
    return config


def validate_config(config: Config, *, require_filter: bool = False) -> None:
    if config.schema_version != CONFIG_VERSION:
        raise ConfigError(
            f"unsupported config schema_version {config.schema_version}; "
            f"expected {CONFIG_VERSION}"
        )
    if not isinstance(config.fetch_interval_minutes, int) or not (
        5 <= config.fetch_interval_minutes <= 1440
    ):
        raise ConfigError("fetch.interval_minutes must be an integer from 5 to 1440")
    if config.classify_when not in {"on_fetch", "manual"}:
        raise ConfigError("classify.when must be `on_fetch` or `manual`")
    if config.filter_mode not in {"keywords", "ai"}:
        raise ConfigError("filter.mode must be `keywords` or `ai`")
    if not isinstance(config.filter_keywords, list) or not all(
        isinstance(value, str) for value in config.filter_keywords
    ):
        raise ConfigError("filter.keywords must be a JSON array of strings")
    if not isinstance(config.filter_ai_prompt, str):
        raise ConfigError("filter.ai_prompt must be a string")
    if not isinstance(config.filter_version, int) or config.filter_version < 1:
        raise ConfigError("filter.version must be a positive integer")
    if not isinstance(config.ai_backend, str) or config.ai_backend not in AI_BACKENDS:
        supported = ", ".join(AI_BACKENDS)
        raise ConfigError(
            f"unsupported ai.backend `{config.ai_backend}`; expected one of: {supported}"
        )
    if (
        not isinstance(config.ai_base_url, str)
        or not isinstance(config.ai_model, str)
        or not isinstance(config.ai_binary_path, str)
    ):
        raise ConfigError("ai.base_url, ai.model, and ai.binary_path must be strings")
    if (
        isinstance(config.ai_timeout_seconds, bool)
        or not isinstance(config.ai_timeout_seconds, int)
        or not (MIN_AI_TIMEOUT <= config.ai_timeout_seconds <= MAX_AI_TIMEOUT)
    ):
        raise ConfigError(
            f"ai.timeout_seconds must be an integer from {MIN_AI_TIMEOUT} to {MAX_AI_TIMEOUT}"
        )
    if (
        isinstance(config.ai_batch_size, bool)
        or not isinstance(config.ai_batch_size, int)
        or not (MIN_AI_BATCH_SIZE <= config.ai_batch_size <= MAX_AI_BATCH_SIZE)
    ):
        raise ConfigError(
            f"ai.batch_size must be an integer from {MIN_AI_BATCH_SIZE} to {MAX_AI_BATCH_SIZE}"
        )
    if not config.web_host:
        raise ConfigError("web.host must not be empty")
    if not isinstance(config.web_port, int) or not (1 <= config.web_port <= 65535):
        raise ConfigError("web.port must be an integer from 1 to 65535")
    if not isinstance(config.wuzzuf, WuzzufSourceConfig):
        raise ConfigError("sources.wuzzuf must be a WuzzufSourceConfig")
    if not isinstance(config.wuzzuf.enabled, bool):
        raise ConfigError("sources.wuzzuf.enabled must be a boolean")
    if (
        isinstance(config.wuzzuf.max_new_per_run, bool)
        or not isinstance(config.wuzzuf.max_new_per_run, int)
        or not (
            MIN_WUZZUF_MAX_NEW_PER_RUN
            <= config.wuzzuf.max_new_per_run
            <= MAX_WUZZUF_MAX_NEW_PER_RUN
        )
    ):
        raise ConfigError(
            f"sources.wuzzuf.max_new_per_run must be an integer from "
            f"{MIN_WUZZUF_MAX_NEW_PER_RUN} to {MAX_WUZZUF_MAX_NEW_PER_RUN}"
        )
    if (
        isinstance(config.wuzzuf.page_size, bool)
        or not isinstance(config.wuzzuf.page_size, int)
        or not (
            MIN_WUZZUF_PAGE_SIZE <= config.wuzzuf.page_size <= MAX_WUZZUF_PAGE_SIZE
        )
    ):
        raise ConfigError(
            f"sources.wuzzuf.page_size must be an integer from "
            f"{MIN_WUZZUF_PAGE_SIZE} to {MAX_WUZZUF_PAGE_SIZE}"
        )
    if (
        isinstance(config.wuzzuf.request_delay_seconds, bool)
        or not isinstance(config.wuzzuf.request_delay_seconds, (int, float))
        or not math.isfinite(config.wuzzuf.request_delay_seconds)
        or config.wuzzuf.request_delay_seconds < 0.0
    ):
        raise ConfigError(
            "sources.wuzzuf.request_delay_seconds must be a finite number >= 0"
        )

    if require_filter:
        if config.filter_mode == "keywords":
            if not effective_keywords(config):
                raise ConfigError(
                    "Keyword mode needs at least one keyword. Run `js filter set`."
                )
        else:
            if not config.filter_ai_prompt.strip():
                raise ConfigError(
                    "AI mode needs a prompt. Run `js filter ai --edit`."
                )
            if config.ai_backend == "api" and (
                not config.ai_base_url.strip() or not config.ai_model.strip()
            ):
                raise ConfigError(
                    "AI mode needs ai.base_url and ai.model. Run `js config set`."
                )


def effective_keywords(config: Config) -> list[str]:
    return [value.strip() for value in config.filter_keywords if value.strip()]


def set_config_value(config: Config, key: str, value: str) -> str | None:
    """Set one supported dotted setting from a CLI string.

    Returns an optional warning message to display to the user.
    """
    key = key.strip()
    warning: str | None = None
    if key == "fetch.interval_minutes":
        try:
            config.fetch_interval_minutes = int(value)
        except ValueError as exc:
            raise ConfigError("fetch.interval_minutes must be an integer") from exc
    elif key == "classify.when":
        config.classify_when = value.strip()
    elif key == "ai.backend":
        backend = value.strip()
        if backend not in AI_BACKENDS:
            supported = ", ".join(AI_BACKENDS)
            raise ConfigError(
                f"unsupported ai.backend `{backend}`; expected one of: {supported}"
            )
        config.ai_backend = backend
        if backend != "api" and config.classify_when == "on_fetch":
            config.classify_when = "manual"
            warning = (
                f"Warning: switched classify.when to `manual` for CLI backend "
                f"`{backend}` to avoid accidental quota burn during scheduled fetches. "
                "To re-enable automatic classification on fetch, run: "
                "js config set classify.when on_fetch"
            )
    elif key == "ai.base_url":
        config.ai_base_url = value.strip()
    elif key == "ai.model":
        config.ai_model = value.strip()
    elif key == "ai.binary_path":
        config.ai_binary_path = value.strip()
    elif key == "ai.timeout_seconds":
        try:
            config.ai_timeout_seconds = int(value)
        except ValueError as exc:
            raise ConfigError("ai.timeout_seconds must be an integer") from exc
    elif key == "ai.batch_size":
        try:
            config.ai_batch_size = int(value)
        except ValueError as exc:
            raise ConfigError("ai.batch_size must be an integer") from exc
    elif key == "web.host":
        config.web_host = value.strip()
    elif key == "web.port":
        try:
            config.web_port = int(value)
        except ValueError as exc:
            raise ConfigError("web.port must be an integer") from exc
    elif key == "filter.mode":
        set_filter_mode(config, value.strip())
        return None
    elif key == "filter.keywords":
        values = [part.strip() for part in value.split(",") if part.strip()]
        set_filter_keywords(config, values)
        return None
    elif key == "filter.ai_prompt":
        set_filter_prompt(config, value)
        return None
    else:
        raise ConfigError(
            "unknown setting. Supported: fetch.interval_minutes, classify.when, "
            "filter.mode, filter.keywords, filter.ai_prompt, ai.backend, "
            "ai.base_url, ai.model, ai.binary_path, ai.timeout_seconds, "
            "ai.batch_size, web.host, web.port, ai.api_key"
        )
    validate_config(config)
    return warning


def _touch_filter(config: Config) -> None:
    computed = config.current_filter_fingerprint()
    if computed != config.filter_fingerprint:
        config.filter_version += 1
        config.filter_fingerprint = computed


def set_filter_keywords(config: Config, keywords: list[str]) -> None:
    cleaned = []
    seen = set()
    for keyword in keywords:
        keyword = keyword.strip()
        if keyword and keyword not in seen:
            cleaned.append(keyword)
            seen.add(keyword)
    config.filter_keywords = cleaned
    _touch_filter(config)
    validate_config(config)


def set_filter_prompt(config: Config, prompt: str) -> None:
    config.filter_ai_prompt = prompt.strip()
    _touch_filter(config)
    validate_config(config)


def set_filter_mode(config: Config, mode: str) -> None:
    if mode not in {"keywords", "ai"}:
        raise ConfigError("filter mode must be `keywords` or `ai`")
    if mode == config.filter_mode:
        return
    if mode == "keywords" and not effective_keywords(config):
        raise ConfigError("cannot switch to keyword mode without keywords")
    if mode == "ai":
        if not config.filter_ai_prompt.strip():
            raise ConfigError("cannot switch to AI mode without an AI prompt")
        if config.ai_backend == "api" and (
            not config.ai_base_url.strip() or not config.ai_model.strip()
        ):
            raise ConfigError(
                "cannot switch to AI mode without ai.base_url and ai.model"
            )
    config.filter_mode = mode
    _touch_filter(config)
    validate_config(config)


def editor_command() -> list[str]:
    value = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if value:
        return [value]
    if os.name == "nt":
        notepad = shutil.which("notepad")
        if notepad:
            return [notepad]
    for candidate in ("nano", "vi"):
        found = shutil.which(candidate)
        if found:
            return [found]
    raise ConfigError("no terminal editor found; set VISUAL or EDITOR")


def edit_text_in_editor(initial: str) -> str:
    """Open a temporary text file in the user's editor and return its content."""
    fd, name = tempfile.mkstemp(prefix="jobscraper-edit-", suffix=".txt")
    path = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(initial)
            handle.flush()
        command = editor_command()
        result = subprocess.run([*command, str(path)])
        if result.returncode != 0:
            raise ConfigError(f"editor exited with code {result.returncode}")
        return path.read_text(encoding="utf-8")
    finally:
        try:
            path.unlink()
        except OSError:
            pass


def edit_config_file(paths: AppPaths) -> Config:
    original = paths.config.read_text(encoding="utf-8")
    edited = edit_text_in_editor(original)
    try:
        old_config = Config.from_dict(json.loads(original))
        config = Config.from_dict(json.loads(edited))
        validate_config(config)
        old_fingerprint = old_config.current_filter_fingerprint()
        new_fingerprint = config.current_filter_fingerprint()
        if new_fingerprint != old_fingerprint:
            config.filter_version = max(
                config.filter_version, old_config.filter_version + 1
            )
        config.filter_fingerprint = new_fingerprint
        save_config(paths, config)
        return config
    except (json.JSONDecodeError, ConfigError) as exc:
        raise ConfigError(
            f"invalid config; the old file was kept: {exc}"
        ) from exc
