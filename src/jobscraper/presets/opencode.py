"""OpenCode v1+v2 local CLI preset with isolated config and fail-closed checks."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Callable, Mapping

from ..ai import (
    SYSTEM_INSTRUCTION,
    AIConfig,
    AIError,
    AIFatalError,
    AITimeoutError,
    build_classification_prompt,
    parse_classification_json,
)
from ..cli_runner import CommandResult, SubprocessRunner, find_executable, run_cli_command
from ..models import AIResult

OPENCODE_ISOLATION = "best-effort, no Windows OS sandbox"
AGENT_NAME = "js-classifier"
V1_DENIED_TOOLS = (
    "bash",
    "read",
    "write",
    "edit",
    "glob",
    "grep",
    "webfetch",
    "websearch",
    "task",
    "todowrite",
    "question",
)

_FORBIDDEN_FLAGS = ("--dangerously-skip-permissions", "--auto")
_SIDECAR_SEMVER_RE = re.compile(
    r"^v?(\d+)\.(\d+)\.(\d+)(?:-[A-Za-z0-9._]+)?$", re.IGNORECASE
)
_VERSION_SEMVER_RE = re.compile(r"(?<!\d)v?(\d+)\.\d+\.\d+(?!\d)", re.IGNORECASE)
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

_FATAL_ERROR_RE = re.compile(
    r"(?:"
    r"\b401\b|\b403\b|\b429\b"
    r"|\bunauthorized\b|\bunauthenticated\b"
    r"|\bexpired\b|\binvalid[\s_-]*api[\s_-]*key\b|\bapi[\s_-]*key\b"
    r"|\bnot\s+logged\s+in\b|\blogin\s+required\b|\bauth(?:entication|orization)?\b|\bcredential(?:s)?\b|\boauth\b"
    r"|\brate[\s_-]*limit(?:ed|s)?\b|\btoo\s+many\s+requests\b"
    r"|\bquota\b|\binsufficient[\s_-]*quota\b|\bresource[\s_-]*exhausted\b"
    r"|\busage[\s_-]*limit(?:[\s_-]*reached)?\b|\blimit\s+reached\b|\bbilling\b"
    r"|\bpermission\s+denied\b|\buntrusted\b|\bsandbox\b|\bforbidden\b|\bpolicy\b"
    r")",
    re.IGNORECASE,
)

_EXIT_AUTH_FAILURE = 41

_VERSION_CACHE: dict[tuple[str, int], int] = {}
_ISOLATION_CACHE: set[tuple[str, int, str]] = set()


def _parse_sidecar_semver(name: str) -> tuple[int, int, int] | None:
    match = _SIDECAR_SEMVER_RE.match(name.strip())
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def _discover_sidecar_fallbacks() -> tuple[Path, ...]:
    fallbacks: list[Path] = []
    # Check npm @opencode/cli native binary next to opencode.cmd / global npm prefix.
    raw_path = os.environ.get("PATH", "")
    if raw_path:
        for entry in raw_path.split(os.pathsep):
            if not entry:
                continue
            directory = Path(entry)
            try:
                if any(
                    (directory / name).exists()
                    for name in ("opencode.cmd", "opencode.ps1", "opencode")
                ):
                    fallbacks.append(
                        directory
                        / "node_modules"
                        / "@opencode"
                        / "cli"
                        / "bin"
                        / "opencode.exe"
                    )
            except OSError:
                continue

    app_data = os.environ.get("APPDATA", "")
    if app_data:
        fallbacks.append(
            Path(app_data)
            / "npm"
            / "node_modules"
            / "@opencode"
            / "cli"
            / "bin"
            / "opencode.exe"
        )

    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if local_app_data:
        fallbacks.append(Path(local_app_data) / "OpenCode" / "opencode-cli.exe")

    if app_data:
        sidecar_root = Path(app_data) / "ai.opencode.desktop" / "cli"
        try:
            entries = list(sidecar_root.iterdir()) if sidecar_root.is_dir() else []
        except OSError:
            entries = []
        versioned: list[tuple[tuple[int, int, int], Path]] = []
        for entry in entries:
            try:
                if not entry.is_dir():
                    continue
            except OSError:
                continue
            semver = _parse_sidecar_semver(entry.name)
            if semver is None:
                continue
            versioned.append((semver, entry / "opencode-cli.exe"))
        versioned.sort(key=lambda item: item[0], reverse=True)
        fallbacks.extend(path for _, path in versioned)
    return tuple(fallbacks)


def resolve_opencode_binary(binary_path: str = "") -> Path | None:
    """Resolve the OpenCode native CLI executable without running prompts.

    Order: explicit `binary_path` -> `PATH` (skipping Windows `.cmd`/`.ps1`/`.bat`
    wrappers) -> `%LOCALAPPDATA%\\OpenCode\\opencode-cli.exe` (v1 desktop) ->
    highest-semver `%APPDATA%\\ai.opencode.desktop\\cli\\<ver>\\opencode-cli.exe`
    (v2 desktop sidecar).
    """
    if (binary_path or "").strip():
        return find_executable(binary_path, (), (), skip_wrappers=True)
    return find_executable(
        "",
        ("opencode-cli.exe", "opencode.exe", "opencode"),
        _discover_sidecar_fallbacks(),
        skip_wrappers=True,
    )


def _binary_cache_key(binary: Path) -> tuple[str, int] | None:
    try:
        resolved = str(binary.resolve())
        mtime_ns = binary.stat().st_mtime_ns
    except OSError:
        return None
    return (resolved, mtime_ns)


def _parse_major_version(output: str) -> int | None:
    match = _VERSION_SEMVER_RE.search(output)
    if not match:
        return None
    return int(match.group(1))


def detect_opencode_major_version(
    binary: Path,
    *,
    runner: SubprocessRunner | None = None,
    timeout: float = 10.0,
) -> int:
    """Probe `<binary> --version` and return the major version integer."""
    cache_key = _binary_cache_key(binary) if runner is None else None
    if cache_key is not None and cache_key in _VERSION_CACHE:
        return _VERSION_CACHE[cache_key]

    result = run_cli_command(
        [str(binary), "--version"],
        stdin_text=None,
        timeout=timeout,
        runner=runner,
    )
    if result.timed_out:
        raise AIFatalError(
            f"OpenCode version probe timed out after {timeout:g} seconds"
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()[:300]
        raise AIFatalError(
            f"OpenCode --version failed (exit {result.returncode}): {detail}"
        )

    raw_version = (result.stdout or "").strip() or (result.stderr or "").strip()
    major = _parse_major_version(raw_version)
    if major is None:
        raise AIFatalError(
            f"Could not parse OpenCode version from output: {raw_version[:200]!r}"
        )

    if cache_key is not None:
        _VERSION_CACHE[cache_key] = major
    return major


def build_isolated_opencode_config(major_version: int) -> dict[str, Any]:
    """Generate a zero-MCP, deny-all `opencode.json` for v1 or v2+."""
    if major_version < 2:
        permission_map = {"*": "deny"}
        for tool in V1_DENIED_TOOLS:
            permission_map[tool] = "deny"
        return {
            "$schema": "https://opencode.ai/config.json",
            "permission": permission_map,
            "mcp": {},
            "agent": {
                AGENT_NAME: {
                    "mode": "primary",
                    "steps": 1,
                    "permission": {"*": "deny"},
                }
            },
        }

    deny_rule = {"action": "*", "resource": "*", "effect": "deny"}
    return {
        "$schema": "https://opencode.ai/config.json",
        "permissions": [dict(deny_rule)],
        "policies": [
            {"action": "tool.use", "resource": "*", "effect": "deny"},
        ],
        "mcp": {"servers": {}},
        "agents": {
            AGENT_NAME: {
                "mode": "primary",
                "steps": 1,
                "permissions": [dict(deny_rule)],
            }
        },
    }


def build_isolation_env(
    config_dir: Path,
    base_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Build isolated OpenCode env vars while preserving user auth paths."""
    env = dict(os.environ if base_env is None else base_env)
    env["OPENCODE_CONFIG_DIR"] = str(config_dir)
    env["OPENCODE_DISABLE_PROJECT_CONFIG"] = "1"
    env["OPENCODE_DISABLE_EXTERNAL_SKILLS"] = "1"
    env["OPENCODE_DISABLE_CLAUDE_CODE"] = "1"
    env["OPENCODE_DISABLE_MODELS_FETCH"] = "1"
    return env


def _is_v2_wildcard_deny_rule(rule: Any) -> bool:
    return (
        isinstance(rule, dict)
        and rule.get("action") == "*"
        and rule.get("resource") == "*"
        and rule.get("effect") == "deny"
    )


def _has_v1_deny_permission(permission: Any) -> bool:
    if isinstance(permission, dict):
        if permission.get("*") != "deny":
            return False
        for _tool, action in permission.items():
            if action != "deny":
                return False
        return True
    if isinstance(permission, list) and permission:
        has_wildcard_deny = False
        for rule in permission:
            if not isinstance(rule, dict):
                return False
            if rule.get("action") != "deny":
                return False
            if rule.get("permission") == "*" and rule.get("pattern", "*") == "*":
                has_wildcard_deny = True
        return has_wildcard_deny
    return False


def _has_v2_deny_permissions(permissions: Any) -> bool:
    if not isinstance(permissions, list) or not permissions:
        return False
    last_wildcard_idx = -1
    for idx, rule in enumerate(permissions):
        if _is_v2_wildcard_deny_rule(rule):
            last_wildcard_idx = idx
    if last_wildcard_idx == -1:
        return False
    # v2 permissions are last-match-wins; allow trailing rules only if they also deny.
    return all(
        isinstance(rule, dict) and rule.get("effect") == "deny"
        for rule in permissions[last_wildcard_idx + 1 :]
    )


def _has_v2_tool_use_deny_policy(policies: Any) -> bool:
    if not isinstance(policies, list):
        return False
    return any(
        isinstance(policy, dict)
        and policy.get("action") == "tool.use"
        and policy.get("resource") == "*"
        and policy.get("effect") == "deny"
        for policy in policies
    )


def _parse_debug_json(
    result: CommandResult,
    label: str,
    *,
    allow_list: bool = False,
) -> Any:
    if result.timed_out:
        raise AIFatalError(f"OpenCode `{label}` timed out while verifying isolation")
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()[:300]
        raise AIFatalError(
            f"OpenCode `{label}` failed (exit {result.returncode}): {detail}"
        )
    try:
        parsed = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise AIFatalError(
            f"OpenCode `{label}` returned invalid JSON: {exc}"
        ) from exc
    if isinstance(parsed, dict):
        return parsed
    if allow_list and isinstance(parsed, list):
        return parsed
    expected = "a JSON object or array" if allow_list else "a JSON object"
    raise AIFatalError(f"OpenCode `{label}` did not return {expected}")


def _extract_isolated_config_doc(
    config_data: Any,
    config_dir: Path,
) -> dict[str, Any]:
    if isinstance(config_data, dict):
        return config_data
    if not isinstance(config_data, list):
        raise AIFatalError("OpenCode debug config returned unexpected JSON shape")
    target = str((config_dir / "opencode.json").resolve()).lower()
    matched: dict[str, Any] | None = None
    for entry in config_data:
        if not isinstance(entry, dict) or entry.get("type") != "document":
            continue
        raw_path = entry.get("path")
        info = entry.get("info")
        if not isinstance(raw_path, str) or not isinstance(info, dict):
            continue
        try:
            normalized = str(Path(raw_path).resolve()).lower()
        except OSError:
            normalized = raw_path.lower()
        if normalized == target:
            matched = info
    if matched is None:
        raise AIFatalError(
            "OpenCode debug config did not load isolated opencode.json (possible #54786 silent config ignore)"
        )
    return matched


def _extract_debug_agent(data: Any, major_version: int) -> dict[str, Any] | None:
    if isinstance(data, list):
        for entry in data:
            if isinstance(entry, dict) and (
                entry.get("id") == AGENT_NAME or entry.get("name") == AGENT_NAME
            ):
                return entry
        return None
    if not isinstance(data, dict):
        return None
    if AGENT_NAME in data and isinstance(data[AGENT_NAME], dict):
        return data[AGENT_NAME]
    agents_key = "agents" if major_version >= 2 else "agent"
    nested = data.get(agents_key)
    if isinstance(nested, dict) and isinstance(nested.get(AGENT_NAME), dict):
        return nested[AGENT_NAME]
    name = data.get("id") or data.get("name")
    if name is not None and name != AGENT_NAME:
        return None
    if any(key in data for key in ("permission", "permissions", "mode", "name", "id")):
        return data
    return None


def _verify_config_isolation(config_data: dict[str, Any], major_version: int) -> None:
    if major_version < 2:
        if not _has_v1_deny_permission(config_data.get("permission")):
            raise AIFatalError(
                "OpenCode debug config is missing deny-all v1 permission rules"
            )
        agents = config_data.get("agent")
        if not isinstance(agents, dict) or not isinstance(agents.get(AGENT_NAME), dict):
            raise AIFatalError(
                f"OpenCode debug config is missing agent '{AGENT_NAME}' (possible #54786 silent config ignore)"
            )
        agent_cfg = agents[AGENT_NAME]
        if not _has_v1_deny_permission(agent_cfg.get("permission")):
            raise AIFatalError(
                f"OpenCode agent '{AGENT_NAME}' in debug config lacks deny-all permission"
            )
        mcp = config_data.get("mcp")
        if isinstance(mcp, dict) and any(
            not (isinstance(entry, dict) and entry.get("enabled") is False)
            for entry in mcp.values()
        ):
            raise AIFatalError("OpenCode debug config contains active MCP servers")
        return

    if not _has_v2_deny_permissions(config_data.get("permissions")):
        raise AIFatalError(
            "OpenCode debug config is missing deny-all v2 permissions rule"
        )
    if not _has_v2_tool_use_deny_policy(config_data.get("policies")):
        raise AIFatalError(
            "OpenCode debug config is missing v2 tool.use deny policy"
        )
    agents = config_data.get("agents")
    if not isinstance(agents, dict) or not isinstance(agents.get(AGENT_NAME), dict):
        raise AIFatalError(
            f"OpenCode debug config is missing agent '{AGENT_NAME}' (possible #54786 silent config ignore)"
        )
    agent_cfg = agents[AGENT_NAME]
    if not _has_v2_deny_permissions(agent_cfg.get("permissions")):
        raise AIFatalError(
            f"OpenCode agent '{AGENT_NAME}' in debug config lacks deny-all permissions"
        )
    mcp = config_data.get("mcp")
    if isinstance(mcp, dict):
        servers = mcp.get("servers")
        if isinstance(servers, dict) and any(
            not (isinstance(entry, dict) and entry.get("disabled") is True)
            for entry in servers.values()
        ):
            raise AIFatalError("OpenCode debug config contains active MCP servers")


def _verify_agent_isolation(agent_data: Any, major_version: int) -> None:
    extracted = _extract_debug_agent(agent_data, major_version)
    if extracted is None:
        raise AIFatalError(
            f"OpenCode debug agent did not resolve '{AGENT_NAME}' (possible #54786 silent config ignore)"
        )
    if major_version < 2:
        if not _has_v1_deny_permission(extracted.get("permission")):
            raise AIFatalError(
                f"OpenCode debug agent '{AGENT_NAME}' is missing deny-all v1 permission"
            )
        return
    if not _has_v2_deny_permissions(extracted.get("permissions")):
        raise AIFatalError(
            f"OpenCode debug agent '{AGENT_NAME}' is missing deny-all v2 permissions"
        )


def _config_file_hash(config_dir: Path) -> str:
    config_file = config_dir / "opencode.json"
    if not config_file.is_file():
        raise AIFatalError(f"Isolated OpenCode config file missing: {config_file}")
    return hashlib.sha256(config_file.read_bytes()).hexdigest()


def verify_opencode_isolation(
    binary: Path,
    major_version: int,
    config_dir: Path,
    env: Mapping[str, str],
    *,
    runner: SubprocessRunner | None = None,
    timeout: float = 15.0,
) -> None:
    """Verify isolated config and agent deny rules via `debug config`/`debug agent(s)`."""
    config_hash = _config_file_hash(config_dir)
    cache_key = (str(binary), major_version, config_hash)
    if runner is None and cache_key in _ISOLATION_CACHE:
        return

    config_argv = [str(binary), "debug", "config"]
    if major_version >= 2:
        config_argv.append("--standalone")
    config_result = run_cli_command(
        config_argv,
        stdin_text=None,
        timeout=timeout,
        env=env,
        cwd=None,
        runner=runner,
    )
    raw_config_data = _parse_debug_json(
        config_result, "debug config", allow_list=major_version >= 2
    )
    config_data = (
        _extract_isolated_config_doc(raw_config_data, config_dir)
        if major_version >= 2
        else raw_config_data
    )
    _verify_config_isolation(config_data, major_version)

    agent_argv = (
        [str(binary), "debug", "agents", "--standalone"]
        if major_version >= 2
        else [str(binary), "debug", "agent", AGENT_NAME]
    )
    agent_label = "debug agents" if major_version >= 2 else f"debug agent {AGENT_NAME}"
    agent_result = run_cli_command(
        agent_argv,
        stdin_text=None,
        timeout=timeout,
        env=env,
        cwd=None,
        runner=runner,
    )
    agent_data = _parse_debug_json(
        agent_result, agent_label, allow_list=major_version >= 2
    )
    _verify_agent_isolation(agent_data, major_version)

    if runner is None:
        _ISOLATION_CACHE.add(cache_key)


def _format_error_payload(payload: Any) -> str:
    if isinstance(payload, str):
        return payload.strip()
    if isinstance(payload, dict):
        parts: list[str] = []
        for key in ("name", "code", "message", "detail"):
            val = payload.get(key)
            if val:
                parts.append(str(val))
        nested = payload.get("data")
        if isinstance(nested, dict) and nested.get("message"):
            parts.append(str(nested["message"]))
        if parts:
            return ": ".join(parts)
        return json.dumps(payload, ensure_ascii=False)[:300]
    if payload is None:
        return ""
    return str(payload).strip()


def _raise_classified_error(message: str, returncode: int = 0) -> None:
    detail = message.strip() or f"OpenCode exited with status {returncode}"
    if returncode == _EXIT_AUTH_FAILURE or _FATAL_ERROR_RE.search(detail):
        raise AIFatalError(f"OpenCode fatal error: {detail[:500]}")
    raise AIError(f"OpenCode error: {detail[:500]}")


def _extract_tool_name(event: dict[str, Any]) -> str:
    part = event.get("part")
    if isinstance(part, dict):
        for key in ("tool", "name"):
            val = part.get(key)
            if val:
                return str(val)
    for key in ("tool", "name"):
        val = event.get(key)
        if val:
            return str(val)
    return "unknown"


def _parse_ndjson_events(stdout: str, returncode: int) -> str:
    text_chunks: list[str] = []
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue

        event_type = event.get("type")
        part = event.get("part")
        part_dict = part if isinstance(part, dict) else None
        part_type = part_dict.get("type") if part_dict is not None else None

        if event_type == "tool_use" or part_type == "tool_use":
            tool_name = _extract_tool_name(event)
            raise AIFatalError(
                f"OpenCode emitted forbidden tool_use event ({tool_name})"
            )

        if event_type == "error" or ("error" in event and event["error"]):
            msg = _format_error_payload(event.get("error")) or _format_error_payload(
                event.get("message") or (part_dict.get("message") if part_dict else None)
            )
            _raise_classified_error(msg or "OpenCode error event", returncode)

        if part_type == "error" and part_dict is not None:
            msg = _format_error_payload(
                part_dict.get("error")
                or part_dict.get("message")
                or part_dict.get("text")
            )
            _raise_classified_error(msg or "OpenCode part error event", returncode)

        if event_type == "text":
            chunk = part_dict.get("text") if part_dict is not None else None
            if not isinstance(chunk, str):
                chunk = event.get("text")
            if isinstance(chunk, str):
                text_chunks.append(chunk)

    return "".join(text_chunks)


class OpenCodeCLIClient:
    """Headless OpenCode v1+v2 CLI classifier client."""

    isolation = OPENCODE_ISOLATION

    def __init__(
        self,
        config: AIConfig,
        *,
        runner: SubprocessRunner | None = None,
        resolver: Callable[[str], Path | None] = resolve_opencode_binary,
    ) -> None:
        self.config = config
        self._runner = runner
        self._resolver = resolver
        self._version_cache: dict[tuple[str, int], int] = {}
        self._isolation_cache: set[tuple[str, int, str]] = set()

    def _get_major_version(self, binary: Path) -> int:
        key = _binary_cache_key(binary)
        if key is not None and key in self._version_cache:
            return self._version_cache[key]
        major = detect_opencode_major_version(binary, runner=self._runner)
        if key is not None:
            self._version_cache[key] = major
        return major

    def _ensure_isolation(
        self,
        binary: Path,
        major_version: int,
        config_dir: Path,
        env: Mapping[str, str],
    ) -> None:
        config_hash = _config_file_hash(config_dir)
        key = (str(binary), major_version, config_hash)
        if key in self._isolation_cache:
            return
        verify_opencode_isolation(
            binary,
            major_version,
            config_dir,
            env,
            runner=self._runner,
        )
        self._isolation_cache.add(key)

    def _build_run_argv(
        self,
        binary: Path,
        empty_dir: Path,
        major_version: int,
    ) -> list[str]:
        if major_version >= 2:
            # Verified against OpenCode v2.6.6: no --pure or --dir flags;
            # cwd=empty_dir sets the working directory.
            argv = [
                str(binary),
                "run",
                "--standalone",
                "--archived",
                "--agent",
                AGENT_NAME,
                "--format",
                "json",
            ]
        else:
            argv = [
                str(binary),
                "run",
                "--pure",
                "--dir",
                str(empty_dir),
                "--agent",
                AGENT_NAME,
                "--format",
                "json",
            ]
        model = (self.config.model or "").strip()
        if model:
            argv.extend(["--model", model])
        for forbidden in _FORBIDDEN_FLAGS:
            if forbidden in argv:
                raise AIFatalError(f"Refusing to pass forbidden flag: {forbidden}")
        return argv

    def classify_batch(self, posts: list[dict[str, Any]]) -> list[AIResult]:
        if not posts:
            return []

        binary = self._resolver(self.config.binary_path)
        if binary is None:
            hint = (
                f"Configured binary '{self.config.binary_path}' was not found"
                if (self.config.binary_path or "").strip()
                else "OpenCode CLI binary was not found on PATH or desktop install paths"
            )
            raise AIFatalError(hint)

        major_version = self._get_major_version(binary)
        isolated_config = build_isolated_opencode_config(major_version)
        prompt = (
            f"{SYSTEM_INSTRUCTION}\n\n"
            f"{build_classification_prompt(self.config.criteria, posts)}"
        )

        with (
            tempfile.TemporaryDirectory(prefix="jobscraper-opencode-cfg-") as cfg_tmp,
            tempfile.TemporaryDirectory(prefix="jobscraper-opencode-run-") as run_tmp,
        ):
            config_dir = Path(cfg_tmp)
            empty_dir = Path(run_tmp)
            (config_dir / "opencode.json").write_text(
                json.dumps(isolated_config, indent=2),
                encoding="utf-8",
            )
            env = build_isolation_env(config_dir)
            self._ensure_isolation(binary, major_version, config_dir, env)

            argv = self._build_run_argv(binary, empty_dir, major_version)
            result = run_cli_command(
                argv,
                stdin_text=prompt,
                timeout=self.config.timeout,
                env=env,
                cwd=empty_dir,
                runner=self._runner,
            )

        if result.timed_out:
            raise AITimeoutError(
                f"OpenCode timed out after {self.config.timeout:g} seconds "
                "(headless hangs may indicate rate-limit (429) or expired auth)"
            )

        combined_text = _parse_ndjson_events(result.stdout, result.returncode)

        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()[:500]
            _raise_classified_error(detail, result.returncode)

        if not combined_text.strip():
            raise AIError("OpenCode returned no text output")

        return parse_classification_json(combined_text, len(posts))


def parse_opencode_models_output(text: str) -> list[str]:
    """Parse plain-text `opencode models` output into unique `provider/model` IDs."""
    seen: set[str] = set()
    models: list[str] = []
    for raw_line in text.splitlines():
        cleaned = _ANSI_RE.sub("", raw_line).strip()
        if not cleaned or cleaned.count("/") != 1:
            continue
        if any(ch.isspace() for ch in cleaned):
            continue
        provider, model = cleaned.split("/", 1)
        if not provider or not model:
            continue
        if cleaned not in seen:
            seen.add(cleaned)
            models.append(cleaned)
    return models


def list_opencode_models(
    binary: Path | None = None,
    *,
    binary_path: str = "",
    timeout: float = 15.0,
    runner: SubprocessRunner | None = None,
) -> list[str]:
    """Run `opencode models` with models.dev fetch disabled and return model IDs."""
    resolved = binary if binary is not None else resolve_opencode_binary(binary_path)
    if resolved is None:
        raise AIFatalError("OpenCode CLI binary was not found")

    env = dict(os.environ)
    env["OPENCODE_DISABLE_MODELS_FETCH"] = "1"
    result = run_cli_command(
        [str(resolved), "models"],
        stdin_text=None,
        timeout=timeout,
        env=env,
        runner=runner,
    )
    if result.timed_out:
        raise AITimeoutError(
            f"OpenCode models listing timed out after {timeout:g} seconds"
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()[:300]
        _raise_classified_error(detail, result.returncode)
    return parse_opencode_models_output(result.stdout)
