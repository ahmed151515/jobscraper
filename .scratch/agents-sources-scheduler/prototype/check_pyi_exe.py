"""PROTOTYPE (throwaway): inspect PyInstaller EXE pkg/archive options."""

from __future__ import annotations

import inspect
import PyInstaller.building.api as api

src = inspect.getsource(api.EXE.__init__)
for i, line in enumerate(src.splitlines(), 1):
    if any(k in line for k in ("append_pkg", "pkg", "pyz", "noarchive", "disable_windowed")):
        print(f"{i}: {line}")
