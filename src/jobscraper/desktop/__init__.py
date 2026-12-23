"""Optional PySide6 Desktop application subpackage (never imported by CLI)."""

from __future__ import annotations

from .app import AppContext, bootstrap_context, main, run_smoke_test

__all__ = ["AppContext", "bootstrap_context", "main", "run_smoke_test"]
