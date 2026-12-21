"""Interactive `js ai` configuration picker and live model discovery."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from copy import copy
from pathlib import Path
from typing import Any, Callable

from .ai import AIError, resolve_backend_binary
from .cli_runner import SubprocessRunner
from .config import (
    AI_BACKENDS,
    ENV_API_KEY,
    Config,
    ConfigError,
    get_api_key,
    save_api_key,
    save_config,
    set_config_value,
)
from .paths import AppPaths
from .presets.agy import AGY_ISOLATION_NOTE, list_agy_models
from .presets.opencode import list_opencode_models

CLAUDE_MODEL_ALIASES: tuple[str, ...] = ("sonnet", "opus", "haiku")
CLI_DEFAULT_SENTINEL = ""
MANUAL_MODEL_SENTINEL = "__manual__"
DEFAULT_API_BASE_URL = "http://127.0.0.1:11434/v1"
MODEL_FETCH_TIMEOUT = 10.0

BACKEND_LABELS: dict[str, str] = {
    "api": "API (OpenAI-compatible)",
    "claude": "claude",
    "codex": "codex",
    "opencode": "opencode",
    "agy": "agy",
}

ISOLATION_NOTES: dict[str, str] = {
    "codex": (
        "Note: codex read-only sandbox does not guarantee read isolation "
        "under unelevated Windows tokens."
    ),
    "opencode": (
        "Note: OpenCode has no native Windows OS sandbox; automated runs "
        "use isolated config and deny-all policy checks."
    ),
    "agy": f"Note: {AGY_ISOLATION_NOTE}",
}

SelectFn = Callable[[str, list[tuple[str, str]], str | None], str | None]
TextFn = Callable[[str, str], str | None]
PasswordFn = Callable[[str], str | None]


def _models_url(base_url: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if not base:
        return ""
    if base.endswith("/v1"):
        return base + "/models"
    without_scheme = base.split("://", 1)[-1]
    if "/" not in without_scheme:
        return base + "/v1/models"
    return base + "/models"


def fetch_api_models(
    base_url: str,
    *,
    api_key: str = "",
    timeout: float = MODEL_FETCH_TIMEOUT,
    opener: Callable[..., Any] | None = None,
) -> list[str]:
    """Fetch OpenAI-compatible `GET {base}/models`, returning `[]` on any error."""
    url = _models_url(base_url)
    if not url:
        return []
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json"},
        method="GET",
    )
    key = (api_key or "").strip()
    if key:
        request.add_header("Authorization", f"Bearer {key}")
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
        payload = json.loads(body)
    except (
        urllib.error.HTTPError,
        urllib.error.URLError,
        TimeoutError,
        OSError,
        json.JSONDecodeError,
        ValueError,
        TypeError,
    ):
        return []
    if not isinstance(payload, dict):
        return []
    data = payload.get("data")
    if not isinstance(data, list):
        return []
    seen: set[str] = set()
    models: list[str] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        raw_id = entry.get("id")
        if not isinstance(raw_id, str):
            continue
        model_id = raw_id.strip()
        if model_id and model_id not in seen:
            seen.add(model_id)
            models.append(model_id)
    return models


def discover_backend_models(
    backend: str,
    *,
    base_url: str = "",
    api_key: str = "",
    binary_path: str = "",
    binary: Path | None = None,
    timeout: float = MODEL_FETCH_TIMEOUT,
    runner: SubprocessRunner | None = None,
    opener: Callable[..., Any] | None = None,
) -> list[str]:
    """Return discovered model IDs for a backend without burning quota."""
    if backend == "api":
        return fetch_api_models(
            base_url,
            api_key=api_key,
            timeout=timeout,
            opener=opener,
        )
    if backend == "opencode":
        try:
            return list_opencode_models(
                binary=binary,
                binary_path=binary_path,
                timeout=timeout,
                runner=runner,
            )
        except (AIError, OSError, ValueError):
            return []
    if backend == "agy":
        try:
            return list_agy_models(
                binary=binary,
                binary_path=binary_path,
                timeout=timeout,
                runner=runner,
            )
        except (AIError, OSError, ValueError):
            return []
    if backend == "claude":
        return list(CLAUDE_MODEL_ALIASES)
    if backend == "codex":
        return []
    return []


def _questionary_options() -> dict[str, Any]:
    from .cli import _picker_output

    output = _picker_output()
    return {"output": output} if output is not None else {}


def _prompt_select_tty(
    prompt: str,
    choices: list[tuple[str, str]],
    default: str | None = None,
) -> str | None:
    import questionary

    q_choices = [
        questionary.Choice(title=label, value=value)
        for label, value in choices
    ]
    values = [value for _label, value in choices]
    kwargs = _questionary_options()
    if default is not None and default in values:
        kwargs["default"] = default
    return questionary.select(prompt, choices=q_choices, **kwargs).ask()


def _prompt_select_text(
    prompt: str,
    choices: list[tuple[str, str]],
    default: str | None,
    *,
    input_fn: Callable[[str], str],
    print_fn: Callable[[str], None],
) -> str | None:
    print_fn(prompt)
    default_index: int | None = None
    for index, (label, value) in enumerate(choices, 1):
        marker = " *" if default is not None and value == default else ""
        if marker:
            default_index = index
        print_fn(f"  {index}. {label}{marker}")
    hint = f" [{default_index}]" if default_index is not None else ""
    while True:
        raw = input_fn(f"Enter number{hint} (or q to cancel): ").strip()
        if not raw:
            if default is not None:
                return default
            return None
        if raw.lower() in {"q", "quit", "cancel"}:
            return None
        if raw.isdigit():
            idx = int(raw)
            if 1 <= idx <= len(choices):
                return choices[idx - 1][1]
        for _label, value in choices:
            if raw == value:
                return value
        print_fn(f"Invalid selection: {raw}. Enter a number from 1 to {len(choices)}.")


def _prompt_text_tty(prompt: str, default: str = "") -> str | None:
    import questionary

    return questionary.text(
        prompt,
        default=default,
        **_questionary_options(),
    ).ask()


def _prompt_text_plain(
    prompt: str,
    default: str,
    *,
    input_fn: Callable[[str], str],
) -> str | None:
    suffix = f" [{default}]" if default else ""
    raw = input_fn(f"{prompt}{suffix}: ").strip()
    if not raw:
        return default
    return raw


def _prompt_password_tty(prompt: str) -> str | None:
    import questionary

    return questionary.password(
        prompt,
        **_questionary_options(),
    ).ask()


def _prompt_password_plain(
    prompt: str,
    *,
    input_fn: Callable[[str], str],
) -> str | None:
    return input_fn(f"{prompt}: ")


def _effective_api_key_for_discovery(paths: AppPaths, entered_key: str) -> str:
    if entered_key:
        return entered_key
    env_key = os.environ.get(ENV_API_KEY, "").strip()
    if env_key:
        return env_key
    try:
        return get_api_key(paths)
    except ConfigError:
        return ""


def _build_backend_choices(
    config: Config,
    *,
    binary_resolver: Callable[[str, str], Path | None],
) -> tuple[list[tuple[str, str]], dict[str, Path | None]]:
    choices: list[tuple[str, str]] = []
    resolved_binaries: dict[str, Path | None] = {}
    for name, isolation in AI_BACKENDS.items():
        base_label = BACKEND_LABELS.get(name, name)
        if name == "api":
            configured = bool(config.ai_base_url.strip() and config.ai_model.strip())
            status_tag = " [configured]" if configured else ""
            label = f"{base_label}{status_tag} ({isolation})"
        else:
            try:
                binary = binary_resolver(name, config.ai_binary_path)
            except OSError:
                binary = None
            resolved_binaries[name] = binary
            status_tag = "[installed]" if binary is not None else "[not found]"
            label = f"{base_label:<8} {status_tag} ({isolation})"
        choices.append((label, name))
    return choices, resolved_binaries


def _select_model(
    backend: str,
    config: Config,
    *,
    live_models: list[str],
    allow_default: bool,
    ask_select: SelectFn,
    ask_text: TextFn,
    print_fn: Callable[[str], None],
) -> str | None:
    choices: list[tuple[str, str]] = []
    if allow_default:
        choices.append(("(CLI default)", CLI_DEFAULT_SENTINEL))
    choices.extend((model_id, model_id) for model_id in live_models)
    choices.append(("(enter manually)", MANUAL_MODEL_SENTINEL))

    current_model = config.ai_model if config.ai_backend == backend else ""
    if not allow_default and not live_models:
        print_fn("Could not fetch models from endpoint; enter a model ID manually.")
        return ask_text("Model ID", current_model)

    if current_model and current_model in live_models:
        default_choice: str | None = current_model
    elif allow_default:
        default_choice = CLI_DEFAULT_SENTINEL
    else:
        default_choice = live_models[0]

    picked = ask_select("Select model:", choices, default_choice)
    if picked is None:
        return None
    if picked == MANUAL_MODEL_SENTINEL:
        prompt = "Model ID" if not allow_default else "Model ID (blank for CLI default)"
        return ask_text(prompt, current_model)
    return picked


def _cancel(print_fn: Callable[[str], None]) -> bool:
    print_fn("Cancelled. No changes saved.")
    return False


def run_ai_picker(
    paths: AppPaths,
    config: Config,
    *,
    is_tty: bool | None = None,
    select_fn: SelectFn | None = None,
    text_fn: TextFn | None = None,
    password_fn: PasswordFn | None = None,
    input_fn: Callable[[str], str] = input,
    print_fn: Callable[[str], None] = print,
    binary_resolver: Callable[[str, str], Path | None] = resolve_backend_binary,
    runner: SubprocessRunner | None = None,
    opener: Callable[..., Any] | None = None,
) -> bool:
    """Interactively configure `ai.*` settings; returns False on cancel."""
    interactive = (
        bool(sys.stdin.isatty() and sys.stdout.isatty())
        if is_tty is None
        else is_tty
    )

    if select_fn is not None:
        ask_select = select_fn
    elif interactive:
        ask_select = _prompt_select_tty
    else:
        ask_select = lambda prompt, choices, default=None: _prompt_select_text(
            prompt, choices, default, input_fn=input_fn, print_fn=print_fn
        )

    if text_fn is not None:
        ask_text = text_fn
    elif interactive:
        ask_text = _prompt_text_tty
    else:
        ask_text = lambda prompt, default="": _prompt_text_plain(
            prompt, default, input_fn=input_fn
        )

    if password_fn is not None:
        ask_password = password_fn
    elif interactive:
        ask_password = _prompt_password_tty
    else:
        ask_password = lambda prompt: _prompt_password_plain(
            prompt, input_fn=input_fn
        )

    backend_choices, resolved_binaries = _build_backend_choices(
        config, binary_resolver=binary_resolver
    )
    default_backend = config.ai_backend if config.ai_backend in AI_BACKENDS else "api"

    try:
        backend = ask_select("Select AI backend:", backend_choices, default_backend)
        if backend is None:
            return _cancel(print_fn)
        if backend not in AI_BACKENDS:
            raise ConfigError(f"unsupported ai.backend `{backend}`")

        base_url = config.ai_base_url
        entered_key = ""
        selected_model: str

        if backend == "api":
            raw_url = ask_text(
                "API base URL",
                config.ai_base_url or DEFAULT_API_BASE_URL,
            )
            if raw_url is None:
                return _cancel(print_fn)
            base_url = raw_url.strip()
            if not base_url:
                raise ConfigError("ai.base_url must not be empty")

            raw_key = ask_password("API key (optional; leave blank for local servers)")
            if raw_key is None:
                return _cancel(print_fn)
            entered_key = raw_key.strip()

            discovery_key = _effective_api_key_for_discovery(paths, entered_key)
            live_models = discover_backend_models(
                "api",
                base_url=base_url,
                api_key=discovery_key,
                timeout=MODEL_FETCH_TIMEOUT,
                opener=opener,
            )
            picked_model = _select_model(
                "api",
                config,
                live_models=live_models,
                allow_default=False,
                ask_select=ask_select,
                ask_text=ask_text,
                print_fn=print_fn,
            )
            if picked_model is None:
                return _cancel(print_fn)
            selected_model = picked_model.strip()
            if not selected_model:
                raise ConfigError("ai.model is required for the api backend")
        else:
            binary = resolved_binaries.get(backend)
            if binary is None:
                raise ConfigError(
                    f"AI backend `{backend}` binary not found. "
                    "Install it or set ai.binary_path before selecting it."
                )
            live_models = discover_backend_models(
                backend,
                binary=binary,
                binary_path=config.ai_binary_path,
                timeout=MODEL_FETCH_TIMEOUT,
                runner=runner,
            )
            picked_model = _select_model(
                backend,
                config,
                live_models=live_models,
                allow_default=True,
                ask_select=ask_select,
                ask_text=ask_text,
                print_fn=print_fn,
            )
            if picked_model is None:
                return _cancel(print_fn)
            selected_model = picked_model.strip()
    except (KeyboardInterrupt, EOFError):
        return _cancel(print_fn)

    # Validate on a copy before writing either keyring or config.json.
    staged = copy(config)
    warning = set_config_value(staged, "ai.backend", backend)
    if backend == "api":
        set_config_value(staged, "ai.base_url", base_url)
    set_config_value(staged, "ai.model", selected_model)

    if backend == "api" and entered_key:
        save_api_key(paths, entered_key)

    config.ai_backend = staged.ai_backend
    config.ai_base_url = staged.ai_base_url
    config.ai_model = staged.ai_model
    config.classify_when = staged.classify_when
    save_config(paths, config)

    print_fn(f"Saved AI backend: {backend} ({AI_BACKENDS[backend]})")
    if backend == "api":
        print_fn(f"Endpoint: {config.ai_base_url}")
        print_fn(f"Model: {config.ai_model}")
        if entered_key:
            print_fn("API key: saved to OS keyring.")
    else:
        print_fn(f"Model: {config.ai_model or '(default)'}")
    if warning:
        print_fn(warning)
    note = ISOLATION_NOTES.get(backend)
    if note:
        print_fn(note)
    return True
