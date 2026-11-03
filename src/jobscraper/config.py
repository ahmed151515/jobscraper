"""Runtime configuration, secrets, and the filter fingerprint."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .hashing import filter_fingerprint
from .paths import AppPaths

CONFIG_VERSION = 1
DEFAULT_INTERVAL = 15
DEFAULT_AI_TIMEOUT = 180
DEFAULT_WEB_PORT = 8765


class ConfigError(RuntimeError):
    """Configuration is missing, invalid, or incomplete."""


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
    ai_base_url: str = "http://127.0.0.1:11434/v1"
    ai_model: str = ""
    ai_timeout_seconds: int = DEFAULT_AI_TIMEOUT
    web_host: str = "127.0.0.1"
    web_port: int = DEFAULT_WEB_PORT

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
                "base_url": self.ai_base_url,
                "model": self.ai_model,
                "timeout_seconds": self.ai_timeout_seconds,
            },
            "web": {"host": self.web_host, "port": self.web_port},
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
                ai_base_url=str(ai.get("base_url", "") or ""),
                ai_model=str(ai.get("model", "") or ""),
                ai_timeout_seconds=int(
                    ai.get("timeout_seconds", DEFAULT_AI_TIMEOUT)
                ),
                web_host=str(web.get("host", "127.0.0.1") or "127.0.0.1"),
                web_port=int(web.get("port", DEFAULT_WEB_PORT)),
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
    if not isinstance(config.ai_base_url, str) or not isinstance(
        config.ai_model, str
    ):
        raise ConfigError("ai.base_url and ai.model must be strings")
    if not isinstance(config.ai_timeout_seconds, int) or not (
        5 <= config.ai_timeout_seconds <= 600
    ):
        raise ConfigError("ai.timeout_seconds must be an integer from 5 to 600")
    if not config.web_host:
        raise ConfigError("web.host must not be empty")
    if not isinstance(config.web_port, int) or not (1 <= config.web_port <= 65535):
        raise ConfigError("web.port must be an integer from 1 to 65535")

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
            if not config.ai_base_url.strip() or not config.ai_model.strip():
                raise ConfigError(
                    "AI mode needs ai.base_url and ai.model. Run `js config set`."
                )


def effective_keywords(config: Config) -> list[str]:
    return [value.strip() for value in config.filter_keywords if value.strip()]


def set_config_value(config: Config, key: str, value: str) -> None:
    """Set one supported dotted setting from a CLI string."""
    key = key.strip()
    if key == "fetch.interval_minutes":
        try:
            config.fetch_interval_minutes = int(value)
        except ValueError as exc:
            raise ConfigError("fetch.interval_minutes must be an integer") from exc
    elif key == "classify.when":
        config.classify_when = value.strip()
    elif key == "ai.base_url":
        config.ai_base_url = value.strip()
    elif key == "ai.model":
        config.ai_model = value.strip()
    elif key == "ai.timeout_seconds":
        try:
            config.ai_timeout_seconds = int(value)
        except ValueError as exc:
            raise ConfigError("ai.timeout_seconds must be an integer") from exc
    elif key == "web.host":
        config.web_host = value.strip()
    elif key == "web.port":
        try:
            config.web_port = int(value)
        except ValueError as exc:
            raise ConfigError("web.port must be an integer") from exc
    elif key == "filter.mode":
        set_filter_mode(config, value.strip())
        return
    elif key == "filter.keywords":
        values = [part.strip() for part in value.split(",") if part.strip()]
        set_filter_keywords(config, values)
        return
    elif key == "filter.ai_prompt":
        set_filter_prompt(config, value)
        return
    else:
        raise ConfigError(
            "unknown setting. Supported: fetch.interval_minutes, classify.when, "
            "filter.mode, filter.keywords, filter.ai_prompt, ai.base_url, "
            "ai.model, ai.timeout_seconds, web.host, web.port, ai.api_key"
        )
    validate_config(config)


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
        if not config.ai_base_url.strip() or not config.ai_model.strip():
            raise ConfigError(
                "cannot switch to AI mode without ai.base_url and ai.model"
            )
    config.filter_mode = mode
    _touch_filter(config)
    validate_config(config)


def load_secrets(paths: AppPaths) -> dict[str, Any]:
    if not paths.secrets.exists():
        return {}
    try:
        data = json.loads(paths.secrets.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_api_key(paths: AppPaths, api_key: str) -> None:
    data = load_secrets(paths)
    if api_key:
        data["ai_api_key"] = api_key
    else:
        data.pop("ai_api_key", None)
    _atomic_write_json(paths.secrets, data, mode=0o600)


def get_api_key(paths: AppPaths) -> str:
    env = os.environ.get("JOBSCRAPER_AI_API_KEY", "").strip()
    if env:
        return env
    return str(load_secrets(paths).get("ai_api_key", "") or "").strip()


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
