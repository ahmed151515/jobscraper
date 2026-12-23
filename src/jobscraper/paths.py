"""Per-user paths and logging setup."""

from __future__ import annotations

import logging
import logging.handlers
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

DATA_DIR_NAME = ".jobscraper"
_IMPORT_MARKERS = (".git", "pyproject.toml", "AGENTS.md")
_IMPORT_MARKER = ".legacy-imported"


def _legacy_data_root() -> Path | None:
    """Old per-user location, used only to import an existing session once."""
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        return Path(appdata) / "JobScraper" if appdata else None
    xdg = os.environ.get("XDG_DATA_HOME")
    return Path(xdg) / "jobscraper" if xdg else Path.home() / ".local" / "share" / "jobscraper"


def _git_worktree(base: Path) -> Path | None:
    """Return the nearest Git worktree root, if any."""
    for candidate in (base, *base.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _git_ignores(base: Path, target: Path) -> bool:
    """True when the target directory is ignored, or base is outside Git.

    A false result means the import must not copy the WhatsApp session or
    secrets.json, so they cannot be committed by accident. The target is
    created briefly because a trailing-slash pattern such as `.jobscraper/`
    only matches a directory that exists.
    """
    if _git_worktree(base) is None:
        return True
    created = False
    if not target.exists():
        try:
            target.mkdir(parents=True)
            created = True
        except OSError:
            return False
    try:
        kwargs = (
            {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        )
        result = subprocess.run(
            ["git", "-C", str(base), "check-ignore", "-q", "--", str(target)],
            capture_output=True,
            text=True,
            **kwargs,
        )
    except OSError:
        return False
    finally:
        if created:
            try:
                target.rmdir()
            except OSError:
                pass
    return result.returncode == 0


def _copy_missing(legacy: Path, root: Path) -> None:
    """Copy legacy files that do not exist yet. Never overwrite.

    The WhatsApp session is copied last. An interrupted import therefore
    leaves no session behind, so the next run retries instead of treating a
    partial copy as complete.
    """
    files = [
        source
        for source in legacy.rglob("*")
        if source.is_file() and source.name != _IMPORT_MARKER
    ]
    files.sort(key=lambda source: source.name == "whatsapp-session.db")
    for source in files:
        target = root / source.relative_to(legacy)
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.name == "whatsapp-session.db":
            _copy_session_atomic(source, target)
        else:
            shutil.copy2(source, target)


def _copy_session_atomic(source: Path, target: Path) -> None:
    """Copy the session through a temporary file so a partial copy is unusable."""
    temporary = target.with_name(target.name + ".importing")
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, target)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _import_legacy(root: Path) -> None:
    """Copy an old per-user data folder into a project folder, once.

    Only project folders are considered, so running `js` in a random directory
    cannot scatter copies of the WhatsApp session. Existing files are never
    overwritten. In a Git worktree the target directory must already be
    ignored, otherwise the import is skipped.
    """
    base = root.parent
    if not any((base / marker).exists() for marker in _IMPORT_MARKERS):
        return
    legacy = _legacy_data_root()
    if legacy is None or legacy == root or not legacy.is_dir():
        return
    if (root / "whatsapp-session.db").exists():
        return
    marker = root / _IMPORT_MARKER
    if marker.exists():
        return
    if not _git_ignores(base, root):
        return
    try:
        _copy_missing(legacy, root)
    except OSError:
        return
    try:
        root.mkdir(parents=True, exist_ok=True)
        marker.write_text("imported\n", encoding="utf-8")
    except OSError:
        pass


def default_data_root() -> Path:
    """Return the data directory.

    Precedence:
    1. ``JOBSCRAPER_DATA_DIR`` (CLI callers pass ``--data-dir`` to ``AppPaths.create``).
    2. ``<executable_dir>/.jobscraper`` when running as a frozen portable bundle.
    3. ``<cwd>/.jobscraper`` when running from source.
    """
    override = os.environ.get("JOBSCRAPER_DATA_DIR")
    if override:
        return Path(override).expanduser()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / DATA_DIR_NAME
    return Path.cwd() / DATA_DIR_NAME


def is_data_dir_writable(path: Path) -> bool:
    """Return True if ``path`` (or its nearest existing ancestor) is writable.

    Nonexistent parent directories are not created, and the temporary probe file
    is always removed.
    """
    target = Path(path).expanduser().resolve()
    probe_dir: Path | None = None
    for candidate in (target, *target.parents):
        if candidate.exists():
            if not candidate.is_dir():
                return False
            probe_dir = candidate
            break
    if probe_dir is None:
        return False

    tmp_path: str | None = None
    try:
        fd, tmp_path = tempfile.mkstemp(
            prefix=".jobscraper-write-test-", dir=str(probe_dir)
        )
        os.close(fd)
        return True
    except OSError:
        return False
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


@dataclass(frozen=True)
class AppPaths:
    root: Path

    @classmethod
    def create(
        cls,
        override: str | os.PathLike[str] | None = None,
        *,
        import_legacy: bool = True,
    ) -> "AppPaths":
        root = Path(override).expanduser() if override else default_data_root()
        root = root.resolve()
        if (
            import_legacy
            and override is None
            and not os.environ.get("JOBSCRAPER_DATA_DIR")
        ):
            _import_legacy(root)
        return cls(root=root)

    @property
    def config(self) -> Path:
        return self.root / "config.json"

    @property
    def secrets(self) -> Path:
        return self.root / "secrets.json"

    @property
    def instance_id(self) -> Path:
        return self.root / "instance_id"

    @property
    def data_db(self) -> Path:
        return self.root / "data.db"

    @property
    def session_db(self) -> Path:
        return self.root / "whatsapp-session.db"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def locks(self) -> Path:
        return self.root / "locks"

    @property
    def backups(self) -> Path:
        return self.root / "backups"

    def ensure(self) -> "AppPaths":
        for directory in (self.root, self.logs, self.locks, self.backups):
            directory.mkdir(parents=True, exist_ok=True)
            _best_effort_mode(directory, 0o700)
        return self

    def lock(self, name: str) -> Path:
        return self.locks / name


def _best_effort_mode(path: Path, mode: int) -> None:
    if os.name != "nt":
        try:
            path.chmod(mode)
        except OSError:
            pass


def setup_logging(paths: AppPaths, *, verbose: bool = False) -> None:
    paths.logs.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()

    # neonize logs every whatsmeow handshake line at INFO. Keep the terminal
    # usable; --verbose restores them for debugging.
    third_party = ("neonize", "whatsmeow", "httpx", "urllib3")
    if not verbose:
        for name in third_party:
            logging.getLogger(name).setLevel(logging.ERROR)

    if getattr(root, "_jobscraper_configured", False):
        if verbose:
            root.setLevel(logging.DEBUG)
        return

    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.handlers.RotatingFileHandler(
        paths.logs / "jobscraper.log",
        maxBytes=2_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(logging.DEBUG)
    root.addHandler(file_handler)

    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(formatter)
    console.setLevel(logging.DEBUG if verbose else logging.WARNING)
    root.addHandler(console)

    root._jobscraper_configured = True  # type: ignore[attr-defined]
