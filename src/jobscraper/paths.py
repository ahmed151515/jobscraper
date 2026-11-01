"""Per-user paths and logging setup."""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys
from dataclasses import dataclass
from pathlib import Path


class PathError_(RuntimeError):
    """A path cannot be prepared."""


def default_data_root() -> Path:
    override = os.environ.get("JOBSCRAPER_DATA_DIR")
    if override:
        return Path(override).expanduser()

    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / "JobScraper"
        return Path.home() / "AppData" / "Roaming" / "JobScraper"

    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        return Path(xdg) / "jobscraper"
    return Path.home() / ".local" / "share" / "jobscraper"


@dataclass(frozen=True)
class AppPaths:
    root: Path

    @classmethod
    def create(cls, override: str | os.PathLike[str] | None = None) -> "AppPaths":
        root = Path(override).expanduser() if override else default_data_root()
        return cls(root=root.resolve())

    @property
    def config(self) -> Path:
        return self.root / "config.json"

    @property
    def secrets(self) -> Path:
        return self.root / "secrets.json"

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
