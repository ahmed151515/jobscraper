"""OpenAI Codex CLI classifier preset (`best-effort`)."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Callable, Mapping

from ..ai import (
    CLASSIFICATION_JSON_SCHEMA,
    SYSTEM_INSTRUCTION,
    AIConfig,
    AIError,
    AIFatalError,
    AITimeoutError,
    build_classification_prompt,
    parse_classification_json,
)
from ..cli_runner import SubprocessRunner, find_executable, run_cli_command
from ..models import AIResult

CODEX_ISOLATION = "best-effort"
CODEX_ISOLATION_NOTE = (
    "read-only does not guarantee read isolation under unelevated Windows tokens"
)

_WINDOWS_WRAPPER_SUFFIXES = frozenset({".cmd", ".ps1", ".bat"})
_NODE_NAMES = frozenset({"node.exe", "node"})
_VENDORED_WIN_REL = Path(
    "node_modules/@openai/codex/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/codex/codex.exe"
)

_FATAL_ERROR_RE = re.compile(
    r"(?:"
    r"features\.shell_tool|"
    r"shell_tool|"
    r"unknown\s+(?:feature|option|flag)|"
    r"unrecognized\s+(?:feature|option|flag)|"
    r"unexpected\s+argument|"
    r"invalid\s+(?:option|flag|feature)|"
    r"\bsandbox\b|"
    r"not\s+logged\s+in|"
    r"\blogin\b|"
    r"\bunauth(?:orized)?\b|"
    r"\bauthentication\b|"
    r"\bexpired\b|"
    r"\bcredential(?:s)?\b|"
    r"\b401\b|"
    r"\b403\b|"
    r"\b429\b|"
    r"rate[\s_-]*limit|"
    r"turn_rate_limit_exceeded|"
    r"usage_limit_reached|"
    r"resource_exhausted|"
    r"\bquota\b|"
    r"\buntrusted\b|"
    r"\bpermission\b"
    r")",
    re.IGNORECASE,
)


def _is_usable_codex_binary(path: Path) -> bool:
    try:
        if not path.exists() or not path.is_file():
            return False
    except OSError:
        return False
    name = path.name.lower()
    if name in _NODE_NAMES:
        return False
    if os.name == "nt":
        return path.suffix.lower() not in _WINDOWS_WRAPPER_SUFFIXES
    return os.access(path, os.X_OK)


def _candidate_npm_roots() -> list[Path]:
    roots: list[Path] = []

    def _add(root: Path) -> None:
        if root not in roots:
            roots.append(root)

    raw_path = os.environ.get("PATH", "")
    if raw_path:
        for entry in raw_path.split(os.pathsep):
            if not entry:
                continue
            directory = Path(entry)
            try:
                has_codex = any(
                    (directory / name).exists()
                    for name in ("codex.cmd", "codex.ps1", "codex")
                )
            except OSError:
                continue
            if has_codex:
                _add(directory)

    appdata = os.environ.get("APPDATA", "").strip()
    if appdata:
        _add(Path(appdata) / "npm")

    _add(Path.home() / "AppData" / "Roaming" / "npm")

    for env_key in ("NPM_CONFIG_PREFIX", "npm_config_prefix"):
        prefix = os.environ.get(env_key, "").strip()
        if prefix:
            _add(Path(prefix))
            if os.name != "nt":
                _add(Path(prefix) / "lib")

    return roots


def _find_vendored_codex_binary() -> Path | None:
    target_name = "codex.exe" if os.name == "nt" else "codex"
    for root in _candidate_npm_roots():
        exact = root / _VENDORED_WIN_REL
        if _is_usable_codex_binary(exact):
            return exact

        pkg_dir = root / "node_modules" / "@openai" / "codex"
        try:
            if not pkg_dir.is_dir():
                continue
            matches = sorted(
                path
                for path in pkg_dir.rglob(target_name)
                if path.name.lower() == target_name and _is_usable_codex_binary(path)
            )
        except OSError:
            continue
        if matches:
            return matches[0]
    return None


def resolve_codex_binary(binary_path: str = "") -> Path | None:
    """Resolve native `codex.exe`, skipping `.cmd`/`.ps1`/`.bat` and `node.exe`."""
    explicit = (binary_path or "").strip()
    if explicit:
        candidate = Path(explicit).expanduser()
        return candidate if _is_usable_codex_binary(candidate) else None

    found = find_executable("", ("codex.exe", "codex"), skip_wrappers=True)
    if found is not None and _is_usable_codex_binary(found):
        return found

    return _find_vendored_codex_binary()


def _find_rg_path_dir(binary: Path) -> Path | None:
    parent_sibling = binary.parent.parent / "path"
    if parent_sibling.is_dir():
        has_rg = (parent_sibling / "rg.exe").exists() or (parent_sibling / "rg").exists()
        if binary.parent.name.lower() == "codex" or has_rg:
            return parent_sibling
    direct_sibling = binary.parent / "path"
    if direct_sibling.is_dir():
        return direct_sibling
    return None


def codex_env_with_rg(
    binary: Path,
    base_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Return an env dict with Codex's sibling `path/` dir prepended to PATH when present."""
    env = dict(base_env) if base_env is not None else dict(os.environ)
    rg_dir = _find_rg_path_dir(binary)
    if rg_dir is None:
        return env

    path_key = "PATH"
    for key in env:
        if key.lower() == "path":
            path_key = key
            break

    existing = env.get(path_key, "")
    rg_str = str(rg_dir)
    if not existing:
        env[path_key] = rg_str
    else:
        entries = existing.split(os.pathsep)
        if entries[0] != rg_str:
            env[path_key] = os.pathsep.join([rg_str, existing])
    return env


def _is_fatal_codex_error(message: str, returncode: int) -> bool:
    if returncode == 41:
        return True
    return bool(_FATAL_ERROR_RE.search(message))


def _format_error_value(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        parts: list[str] = []
        for key in ("code", "type", "message"):
            val = value.get(key)
            if val is not None and str(val).strip():
                parts.append(str(val).strip())
        if parts:
            return ": ".join(parts)
        return json.dumps(value, ensure_ascii=False)
    return str(value).strip() if value is not None else ""


def _extract_agent_message_text(obj: dict[str, Any]) -> str | None:
    text = obj.get("text")
    if isinstance(text, str) and text.strip():
        return text
    content = obj.get("content")
    if isinstance(content, list):
        chunks: list[str] = []
        for block in content:
            if isinstance(block, dict) and isinstance(block.get("text"), str):
                chunks.append(block["text"])
        if chunks:
            joined = "".join(chunks)
            if joined.strip():
                return joined
    message = obj.get("message")
    if isinstance(message, str) and message.strip():
        return message
    return None


def _parse_codex_jsonl(
    stdout: str,
) -> tuple[bool, str | None, list[str], str | None]:
    saw_turn_completed = False
    turn_failed_error: str | None = None
    error_messages: list[str] = []
    last_agent_message: str | None = None

    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue

        event_type = event.get("type")
        if event_type == "turn.completed":
            saw_turn_completed = True
        elif event_type == "turn.failed":
            detail = _format_error_value(event.get("error") or event.get("message"))
            turn_failed_error = detail or "turn.failed"
        elif event_type == "error":
            detail = _format_error_value(event.get("message") or event.get("error"))
            if detail:
                error_messages.append(detail)
        elif event_type == "item.completed":
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") == "agent_message":
                extracted = _extract_agent_message_text(item)
                if extracted is not None:
                    last_agent_message = extracted
        elif event_type in ("agent_message", "message"):
            extracted = _extract_agent_message_text(event)
            if extracted is not None:
                last_agent_message = extracted

    return saw_turn_completed, turn_failed_error, error_messages, last_agent_message


class CodexCLIClient:
    """Headless OpenAI Codex CLI backend using native binary and read-only sandbox."""

    isolation = CODEX_ISOLATION
    isolation_note = CODEX_ISOLATION_NOTE

    def __init__(
        self,
        config: AIConfig,
        *,
        runner: SubprocessRunner | None = None,
        resolver: Callable[[str], Path | None] = resolve_codex_binary,
    ) -> None:
        binary = resolver(config.binary_path)
        if binary is None:
            raise AIFatalError(
                "Codex CLI native binary not found. Install @openai/codex or set ai.binary_path."
            )
        self.config = config
        self.binary = binary
        self._runner = runner

    def _build_argv(self, schema_file: Path, empty_cwd: Path) -> list[str]:
        argv = [
            str(self.binary),
            "-a",
            "never",
            "exec",
            "--skip-git-repo-check",
            "--ephemeral",
            "--ignore-user-config",
            "--ignore-rules",
            "--color",
            "never",
            "-s",
            "read-only",
            "-c",
            'web_search="disabled"',
            "-c",
            "features.shell_tool=false",
            "--output-schema",
            str(schema_file),
            "--json",
            "-C",
            str(empty_cwd),
        ]
        model = self.config.model.strip()
        if model:
            argv.extend(["-m", model])
        return argv

    def classify_batch(self, posts: list[dict[str, Any]]) -> list[AIResult]:
        if not posts:
            return []

        prompt = f"{SYSTEM_INSTRUCTION}\n\n{build_classification_prompt(self.config.criteria, posts)}"
        schema_json = json.dumps(CLASSIFICATION_JSON_SCHEMA, separators=(",", ":"))
        env = codex_env_with_rg(self.binary)

        with (
            tempfile.TemporaryDirectory(prefix="jobscraper-codex-cwd-") as cwd_dir,
            tempfile.TemporaryDirectory(prefix="jobscraper-codex-schema-") as schema_dir,
        ):
            empty_cwd = Path(cwd_dir)
            schema_file = Path(schema_dir) / "schema.json"
            schema_file.write_text(schema_json, encoding="utf-8")

            result = run_cli_command(
                self._build_argv(schema_file, empty_cwd),
                stdin_text=prompt,
                timeout=self.config.timeout,
                env=env,
                cwd=empty_cwd,
                runner=self._runner,
            )

        if result.timed_out:
            raise AITimeoutError(
                f"Codex CLI timed out after {self.config.timeout:g} seconds"
            )

        saw_turn_completed, turn_failed_error, error_messages, last_agent_message = (
            _parse_codex_jsonl(result.stdout)
        )

        error_parts: list[str] = []
        if turn_failed_error:
            error_parts.append(turn_failed_error)
        error_parts.extend(error_messages)
        if result.stderr.strip():
            error_parts.append(result.stderr.strip())
        combined_error = "; ".join(error_parts)

        if result.returncode != 0:
            detail = combined_error or result.stdout.strip()[:500] or "unknown error"
            if _is_fatal_codex_error(detail, result.returncode):
                raise AIFatalError(f"Codex CLI fatal error (exit {result.returncode}): {detail}")
            raise AIError(f"Codex CLI failed (exit {result.returncode}): {detail}")

        if turn_failed_error is not None:
            if _is_fatal_codex_error(combined_error, result.returncode):
                raise AIFatalError(f"Codex CLI fatal error: {combined_error}")
            raise AIError(f"Codex CLI turn failed: {combined_error}")

        if error_messages and not saw_turn_completed:
            if _is_fatal_codex_error(combined_error, result.returncode):
                raise AIFatalError(f"Codex CLI fatal error: {combined_error}")
            raise AIError(f"Codex CLI error: {combined_error}")

        if combined_error and _is_fatal_codex_error(combined_error, result.returncode):
            raise AIFatalError(f"Codex CLI fatal error: {combined_error}")

        if not saw_turn_completed:
            raise AIError("Codex CLI stream ended without turn.completed")

        if last_agent_message is None:
            raise AIError("Codex CLI did not return a final agent message")

        return parse_classification_json(last_agent_message, len(posts))
