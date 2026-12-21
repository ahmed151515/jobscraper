"""Antigravity (`agy`) CLI AI backend preset."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Callable

from ..ai import (
    AIConfig,
    AIError,
    AIFatalError,
    AITimeoutError,
    CLASSIFICATION_JSON_SCHEMA,
    SYSTEM_INSTRUCTION,
    build_classification_prompt,
    parse_classification_json,
)
from ..cli_runner import SubprocessRunner, find_executable, run_cli_command
from ..models import AIResult

AGY_ISOLATION = "best-effort"
AGY_ISOLATION_NOTE = (
    "Windows --sandbox uses AppContainer (Win 11 24H2+) and can fail open on "
    "unsupported builds; tool denial depends on persistent settings.json deny rules."
)

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")
_FATAL_ERROR_RE = re.compile(
    r"(?:"
    r"auth|login|logged\s+in|unauthenticated|unauthorized|\b401\b|\b403\b|"
    r"\b429\b|resource_exhausted|quota|rate[\s_-]?limit|usage[\s_-]?limit|"
    r"too\s+many\s+requests|"
    r"sandbox|appcontainer|interrupted|untrusted|"
    r"unknown\s+flag|unknown\s+option|unrecognized\s+option|flag\s+provided\s+but\s+not\s+defined"
    r")",
    re.IGNORECASE,
)
_ERROR_STATUSES = frozenset({"error", "failed", "failure", "interrupted", "cancelled", "canceled"})


def _agy_fallback_paths() -> tuple[Path, ...]:
    local_appdata = os.environ.get("LOCALAPPDATA", "").strip()
    if not local_appdata:
        return ()
    return (Path(local_appdata) / "agy" / "bin" / "agy.exe",)


def resolve_agy_binary(binary_path: str = "") -> Path | None:
    """Resolve `agy`: explicit binary_path -> PATH -> %LOCALAPPDATA%\\agy\\bin\\agy.exe."""
    return find_executable(
        binary_path,
        ("agy.exe", "agy"),
        _agy_fallback_paths(),
        skip_wrappers=True,
    )


def _format_error_detail(raw: Any) -> str:
    if isinstance(raw, str):
        return raw.strip()
    if raw is None:
        return ""
    try:
        return json.dumps(raw, ensure_ascii=False)
    except TypeError:
        return str(raw)


def _raise_classified_error(message: str, *, inspect_text: str = "", force_fatal: bool = False) -> None:
    haystack = f"{message}\n{inspect_text}"
    if force_fatal or _FATAL_ERROR_RE.search(haystack):
        raise AIFatalError(message)
    raise AIError(message)


def _extract_nonzero_detail(stdout: str, stderr: str, returncode: int) -> str:
    err_text = stderr.strip()
    out_text = stdout.strip()
    if out_text:
        try:
            payload = json.loads(out_text)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict) and payload.get("error"):
            json_error = _format_error_detail(payload["error"])
            if json_error:
                return json_error
    if err_text:
        return err_text[:500]
    if out_text:
        return out_text[:500]
    return f"exit code {returncode}"


def _parse_agy_envelope(stdout: str, expected: int) -> list[AIResult]:
    raw = stdout.strip()
    if not raw:
        raise AIError("agy returned empty output")
    try:
        envelope = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AIError(f"agy returned invalid JSON envelope: {exc}") from exc
    if not isinstance(envelope, dict):
        raise AIError("agy JSON envelope is not an object")

    # Accept either conversation_id or session_id (and tolerate neither when output is valid).
    _ = envelope.get("conversation_id") or envelope.get("session_id")

    status = str(envelope.get("status") or "").strip().lower()
    finished_reason = str(envelope.get("finished_reason") or "").strip().lower()
    error_val = envelope.get("error")
    has_error = bool(error_val)
    is_interrupted = status == "interrupted" or finished_reason == "interrupted"

    if has_error or status in _ERROR_STATUSES or is_interrupted:
        detail = _format_error_detail(error_val) or str(envelope.get("response") or "").strip()
        label = status or finished_reason or "error"
        message = f"agy returned {label}: {detail[:500]}" if detail else f"agy returned {label}"
        _raise_classified_error(message, inspect_text=detail, force_fatal=is_interrupted)

    structured = envelope.get("structured_output")
    if structured is not None:
        if isinstance(structured, (dict, list)):
            payload_text = json.dumps(structured, ensure_ascii=False)
        elif isinstance(structured, str):
            payload_text = structured
        else:
            raise AIError("agy structured_output is not JSON object/array or string")
        return parse_classification_json(payload_text, expected)

    response = envelope.get("response")
    if isinstance(response, str) and response.strip():
        return parse_classification_json(response, expected)

    raise AIError("agy envelope did not contain structured_output or response")


def parse_agy_models_output(text: str) -> list[str]:
    """Parse plain-text `agy models` output into deduplicated model IDs."""
    models: list[str] = []
    seen: set[str] = set()
    for raw_line in text.splitlines():
        line = _ANSI_RE.sub("", raw_line).strip()
        if not line or line.endswith(":"):
            continue
        if set(line) <= set("-=_│|+* "):
            continue
        token = line.split()[0]
        if token.lower() in {"model", "id", "name"}:
            continue
        if not _MODEL_ID_RE.match(token):
            continue
        if token not in seen:
            seen.add(token)
            models.append(token)
    return models


def list_agy_models(
    binary: Path | None = None,
    *,
    binary_path: str = "",
    timeout: float = 15.0,
    runner: SubprocessRunner | None = None,
) -> list[str]:
    """Run `agy models` locally and return available model IDs."""
    resolved = binary if binary is not None else resolve_agy_binary(binary_path)
    if resolved is None:
        raise AIFatalError("agy binary not found")
    result = run_cli_command(
        [str(resolved), "models"],
        stdin_text=None,
        timeout=timeout,
        cwd=None,
        runner=runner,
    )
    if result.timed_out:
        raise AITimeoutError(f"agy models timed out after {timeout:g} seconds")
    if result.returncode != 0:
        detail = _extract_nonzero_detail(result.stdout, result.stderr, result.returncode)
        _raise_classified_error(
            f"agy models failed ({result.returncode}): {detail}",
            inspect_text=f"{result.stderr}\n{result.stdout}",
        )
    return parse_agy_models_output(result.stdout)


class AgyCLIClient:
    """Headless Antigravity CLI (`agy`) classifier backend."""

    isolation = AGY_ISOLATION
    isolation_note = AGY_ISOLATION_NOTE

    def __init__(
        self,
        config: AIConfig,
        *,
        runner: SubprocessRunner | None = None,
        resolver: Callable[[str], Path | None] = resolve_agy_binary,
    ) -> None:
        self.config = config
        self._runner = runner
        self._resolver = resolver

    def _build_argv(self, binary: Path) -> list[str]:
        print_timeout_s = max(1, int(round(self.config.timeout)))
        argv = [
            str(binary),
            "-p",
            "--output-format",
            "json",
            "--json-schema",
            json.dumps(CLASSIFICATION_JSON_SCHEMA, separators=(",", ":")),
            "--disable-slash-commands",
            "--sandbox",
            "--print-timeout",
            f"{print_timeout_s}s",
        ]
        model = (self.config.model or "").strip()
        if model:
            argv.extend(["--model", model])
        return argv

    def classify_batch(self, posts: list[dict[str, Any]]) -> list[AIResult]:
        if not posts:
            return []
        binary = self._resolver(self.config.binary_path)
        if binary is None:
            raise AIFatalError("agy binary not found")

        prompt = (
            SYSTEM_INSTRUCTION
            + "\n\n"
            + build_classification_prompt(self.config.criteria, posts)
        )
        result = run_cli_command(
            self._build_argv(binary),
            stdin_text=prompt,
            timeout=self.config.timeout,
            cwd=None,
            runner=self._runner,
        )
        if result.timed_out:
            raise AITimeoutError(
                f"agy request timed out after {self.config.timeout:g} seconds"
            )
        if result.returncode != 0:
            detail = _extract_nonzero_detail(result.stdout, result.stderr, result.returncode)
            _raise_classified_error(
                f"agy exited with status {result.returncode}: {detail}",
                inspect_text=f"{result.stderr}\n{result.stdout}",
            )
        return _parse_agy_envelope(result.stdout, len(posts))
