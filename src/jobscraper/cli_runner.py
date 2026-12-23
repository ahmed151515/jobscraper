"""Windows-safe subprocess runner and executable discovery for CLI AI backends."""

from __future__ import annotations

import contextlib
import contextvars
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Sequence

_WINDOWS_WRAPPER_SUFFIXES = frozenset({".cmd", ".ps1", ".bat"})
_CANCEL_POLL_INTERVAL = 0.05
_ACTIVE_CANCEL_EVENT: contextvars.ContextVar[threading.Event | None] = (
    contextvars.ContextVar("jobscraper_cli_cancel_event", default=None)
)


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False
    cancelled: bool = False


def get_cancel_event() -> threading.Event | None:
    """Return the cancel event bound to the current execution context, if any."""
    return _ACTIVE_CANCEL_EVENT.get()


@contextlib.contextmanager
def bind_cancel_event(
    cancel_event: threading.Event | None,
) -> Iterator[None]:
    """Bind a ``threading.Event`` so nested ``run_cli_command`` calls observe it."""
    token = _ACTIVE_CANCEL_EVENT.set(cancel_event)
    try:
        yield
    finally:
        _ACTIVE_CANCEL_EVENT.reset(token)


SubprocessRunner = Callable[..., CommandResult]


def _is_usable_executable(path: Path, *, skip_wrappers: bool) -> bool:
    try:
        if not path.exists() or not path.is_file():
            return False
    except OSError:
        return False
    if os.name == "nt":
        if skip_wrappers and path.suffix.lower() in _WINDOWS_WRAPPER_SUFFIXES:
            return False
        return True
    return os.access(path, os.X_OK)


def _iter_path_candidates(name: str, *, skip_wrappers: bool) -> list[Path]:
    raw_path = os.environ.get("PATH", "")
    if not raw_path:
        return []
    candidates: list[Path] = []
    if os.name == "nt":
        has_suffix = bool(Path(name).suffix)
        if has_suffix:
            suffixes = [""]
        else:
            pathext = os.environ.get("PATHEXT", ".EXE;.CMD;.BAT;.COM")
            suffixes = [ext.lower() for ext in pathext.split(";") if ext]
            if skip_wrappers:
                suffixes = [ext for ext in suffixes if ext not in _WINDOWS_WRAPPER_SUFFIXES]
        for entry in raw_path.split(os.pathsep):
            if not entry:
                continue
            directory = Path(entry)
            for ext in suffixes:
                candidates.append(directory / f"{name}{ext}")
    else:
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))
    return candidates


def find_executable(
    binary_path: str,
    names: tuple[str, ...],
    fallback_paths: tuple[Path, ...] = (),
    *,
    skip_wrappers: bool = True,
) -> Path | None:
    """Resolve an executable: explicit binary_path -> PATH -> fallback_paths.

    When `binary_path` is non-empty, only that explicit path is validated and
    fallback discovery is skipped.
    """
    explicit = (binary_path or "").strip()
    if explicit:
        candidate = Path(explicit).expanduser()
        return candidate if _is_usable_executable(candidate, skip_wrappers=skip_wrappers) else None

    for name in names:
        for candidate in _iter_path_candidates(name, skip_wrappers=skip_wrappers):
            if _is_usable_executable(candidate, skip_wrappers=skip_wrappers):
                return candidate

    for candidate in fallback_paths:
        if _is_usable_executable(candidate, skip_wrappers=skip_wrappers):
            return candidate
    return None


def _terminate_process_tree(proc: Any) -> None:
    pid = getattr(proc, "pid", None)
    if os.name == "nt" and pid is not None:
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
                check=False,
            )
        except OSError:
            pass
    elif os.name != "nt" and pid is not None:
        try:
            sig = getattr(signal, "SIGKILL", signal.SIGTERM)
            os.killpg(os.getpgid(pid), sig)
        except (OSError, ProcessLookupError):
            pass
    try:
        proc.kill()
    except OSError:
        pass


def run_cli_command(
    argv: Sequence[str],
    *,
    stdin_text: str | None = None,
    timeout: float = 180.0,
    env: Mapping[str, str] | None = None,
    cwd: str | Path | None = None,
    runner: SubprocessRunner | None = None,
    popen_factory: Callable[..., Any] | None = None,
    cancel_event: threading.Event | None = None,
) -> CommandResult:
    """Run a CLI command safely with closed UTF-8 stdin, separate pipes, and tree-kill timeout."""
    args = list(argv)
    effective_cancel = (
        cancel_event if cancel_event is not None else _ACTIVE_CANCEL_EVENT.get()
    )
    if effective_cancel is not None and effective_cancel.is_set():
        return CommandResult(
            returncode=-1,
            stdout="",
            stderr="Cancelled by user",
            timed_out=False,
            cancelled=True,
        )

    with contextlib.ExitStack() as stack:
        if cwd is None:
            workdir = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="jobscraper-cli-")))
        else:
            workdir = Path(cwd)

        if runner is not None:
            return runner(
                args,
                stdin_text=stdin_text,
                timeout=timeout,
                env=env,
                cwd=workdir,
            )

        popen_kwargs: dict[str, Any] = {
            "shell": False,
            "stdin": subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "cwd": str(workdir),
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
        }
        if env is not None:
            popen_kwargs["env"] = dict(env)
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        else:
            popen_kwargs["start_new_session"] = True

        factory = popen_factory or subprocess.Popen
        proc = factory(args, **popen_kwargs)

        if effective_cancel is None:
            try:
                stdout, stderr = proc.communicate(input=stdin_text, timeout=timeout)
                return CommandResult(
                    returncode=int(proc.returncode or 0),
                    stdout=stdout or "",
                    stderr=stderr or "",
                    timed_out=False,
                )
            except subprocess.TimeoutExpired:
                _terminate_process_tree(proc)
                try:
                    stdout, stderr = proc.communicate(timeout=5.0)
                except (subprocess.TimeoutExpired, OSError):
                    stdout, stderr = "", ""
                return CommandResult(
                    returncode=int(proc.returncode) if proc.returncode is not None else -1,
                    stdout=stdout or "",
                    stderr=stderr or "",
                    timed_out=True,
                )

        deadline = time.monotonic() + max(0.0, float(timeout))
        pending_input: str | None = stdin_text
        while True:
            if effective_cancel.is_set():
                _terminate_process_tree(proc)
                try:
                    stdout, stderr = proc.communicate(timeout=5.0)
                except (subprocess.TimeoutExpired, OSError):
                    stdout, stderr = "", ""
                return CommandResult(
                    returncode=int(proc.returncode) if proc.returncode is not None else -1,
                    stdout=stdout or "",
                    stderr=stderr or "",
                    timed_out=False,
                    cancelled=True,
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _terminate_process_tree(proc)
                try:
                    stdout, stderr = proc.communicate(timeout=5.0)
                except (subprocess.TimeoutExpired, OSError):
                    stdout, stderr = "", ""
                return CommandResult(
                    returncode=int(proc.returncode) if proc.returncode is not None else -1,
                    stdout=stdout or "",
                    stderr=stderr or "",
                    timed_out=True,
                    cancelled=False,
                )
            slice_timeout = min(_CANCEL_POLL_INTERVAL, remaining)
            try:
                stdout, stderr = proc.communicate(input=pending_input, timeout=slice_timeout)
                return CommandResult(
                    returncode=int(proc.returncode or 0),
                    stdout=stdout or "",
                    stderr=stderr or "",
                    timed_out=False,
                    cancelled=False,
                )
            except subprocess.TimeoutExpired:
                pending_input = None
                continue
