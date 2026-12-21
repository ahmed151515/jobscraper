"""Claude Code CLI classifier preset (`zero-tool`)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Callable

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

CLAUDE_ISOLATION = "zero-tool"

_FATAL_ERROR_RE = re.compile(
    r"(?:"
    r"not\s+logged\s+in|"
    r"claude\s+auth\s+login|"
    r"\blogin\b|"
    r"\bunauth(?:orized)?\b|"
    r"\bauthentication\b|"
    r"invalid\s+api[\s_-]*key|"
    r"\bexpired\b|"
    r"\boauth\b|"
    r"\bcredential(?:s)?\b|"
    r"\b401\b|"
    r"\b403\b|"
    r"\b429\b|"
    r"rate[\s_-]*limit|"
    r"\bquota\b|"
    r"usage_limit_reached|"
    r"resource_exhausted|"
    r"limit\s+reached|"
    r"credit\s+balance|"
    r"\buntrusted\b|"
    r"\bpermission\b|"
    r"\bsandbox\b|"
    r"unknown\s+(?:option|flag)|"
    r"unrecognized\s+(?:option|flag)|"
    r"unexpected\s+argument|"
    r"invalid\s+option"
    r")",
    re.IGNORECASE,
)


def _claude_fallback_paths() -> tuple[Path, ...]:
    candidates: list[Path] = []
    userprofile = os.environ.get("USERPROFILE", "").strip()
    if userprofile:
        candidates.append(Path(userprofile) / ".local" / "bin" / "claude.exe")
    home_candidate = Path.home() / ".local" / "bin" / "claude.exe"
    if home_candidate not in candidates:
        candidates.append(home_candidate)
    return tuple(candidates)


def resolve_claude_binary(binary_path: str = "") -> Path | None:
    """Resolve native `claude` executable without invoking prompts or wrappers."""
    return find_executable(
        binary_path,
        ("claude.exe", "claude"),
        _claude_fallback_paths(),
        skip_wrappers=True,
    )


def _is_fatal_claude_error(message: str, returncode: int) -> bool:
    if returncode == 41:
        return True
    return bool(_FATAL_ERROR_RE.search(message))


def _decode_envelope(stdout: str) -> dict[str, Any] | None:
    stripped = stdout.strip()
    if not stripped:
        return None
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def _envelope_error_detail(envelope: dict[str, Any] | None, stderr: str, stdout: str) -> str:
    parts: list[str] = []
    if envelope is not None:
        for key in ("result", "error", "message"):
            value = envelope.get(key)
            if isinstance(value, str) and value.strip():
                parts.append(value.strip())
            elif isinstance(value, dict):
                parts.append(json.dumps(value, ensure_ascii=False))
    if stderr.strip():
        parts.append(stderr.strip())
    if not parts and stdout.strip():
        parts.append(stdout.strip()[:500])
    return "; ".join(parts) or "unknown error"


class ClaudeCLIClient:
    """Headless Claude Code CLI backend with `--tools ""` zero-tool isolation."""

    isolation = CLAUDE_ISOLATION

    def __init__(
        self,
        config: AIConfig,
        *,
        runner: SubprocessRunner | None = None,
        resolver: Callable[[str], Path | None] = resolve_claude_binary,
    ) -> None:
        binary = resolver(config.binary_path)
        if binary is None:
            raise AIFatalError(
                "Claude CLI binary not found. Install Claude Code or set ai.binary_path."
            )
        self.config = config
        self.binary = binary
        self._runner = runner

    def _build_argv(self) -> list[str]:
        argv = [
            str(self.binary),
            "-p",
            "--output-format",
            "json",
            "--json-schema",
            json.dumps(CLASSIFICATION_JSON_SCHEMA, separators=(",", ":")),
            "--tools",
            "",
            "--strict-mcp-config",
            "--permission-mode",
            "dontAsk",
            "--no-session-persistence",
            "--bare",
        ]
        model = self.config.model.strip()
        if model:
            argv.extend(["--model", model])
        return argv

    def classify_batch(self, posts: list[dict[str, Any]]) -> list[AIResult]:
        if not posts:
            return []

        prompt = f"{SYSTEM_INSTRUCTION}\n\n{build_classification_prompt(self.config.criteria, posts)}"
        result = run_cli_command(
            self._build_argv(),
            stdin_text=prompt,
            timeout=self.config.timeout,
            cwd=None,
            runner=self._runner,
        )

        if result.timed_out:
            raise AITimeoutError(
                f"Claude CLI timed out after {self.config.timeout:g} seconds"
            )

        envelope = _decode_envelope(result.stdout)
        if result.returncode != 0:
            detail = _envelope_error_detail(envelope, result.stderr, result.stdout)
            if _is_fatal_claude_error(detail, result.returncode):
                raise AIFatalError(f"Claude CLI fatal error (exit {result.returncode}): {detail}")
            raise AIError(f"Claude CLI failed (exit {result.returncode}): {detail}")

        if envelope is None:
            raise AIError("Claude CLI returned invalid JSON envelope")

        if envelope.get("is_error") is True:
            detail = _envelope_error_detail(envelope, result.stderr, result.stdout)
            if _is_fatal_claude_error(detail, result.returncode):
                raise AIFatalError(f"Claude CLI fatal error: {detail}")
            raise AIError(f"Claude CLI returned an error: {detail}")

        structured = envelope.get("structured_output")
        if structured is not None:
            return parse_classification_json(
                json.dumps(structured, ensure_ascii=False),
                len(posts),
            )

        result_text = envelope.get("result")
        if isinstance(result_text, str) and result_text.strip():
            return parse_classification_json(result_text, len(posts))

        raise AIError("Claude CLI response did not contain structured_output or result")
