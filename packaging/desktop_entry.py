"""PyInstaller entry point for the portable PySide6 Desktop executable."""

from __future__ import annotations

import os
import sys


def _ensure_std_streams() -> None:
    """Prevent ``print()`` crashes in Windows GUI (``console=False``) builds."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


_ensure_std_streams()

from jobscraper.desktop.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
