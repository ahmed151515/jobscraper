"""PyInstaller runtime hook for bundled libmagic / magic.mgc on Linux.

When the Linux build collects ``libmagic.so.1`` and ``magic.mgc`` into
``_internal/``, point libmagic at the bundled database via ``MAGIC`` and
preload the bundled shared library so ``python-magic`` finds it even on
minimal containers without system ``libmagic1``.
"""

from __future__ import annotations

import ctypes
import os
import sys


def _configure_bundled_libmagic() -> None:
    meipass = getattr(sys, "_MEIPASS", None)
    if not meipass:
        return

    if not os.environ.get("MAGIC"):
        for candidate in (
            os.path.join(meipass, "magic.mgc"),
            os.path.join(meipass, "libmagic", "magic.mgc"),
        ):
            if os.path.isfile(candidate):
                os.environ["MAGIC"] = candidate
                break

    if sys.platform.startswith("linux"):
        bundled_so = os.path.join(meipass, "libmagic.so.1")
        if os.path.isfile(bundled_so):
            try:
                ctypes.CDLL(bundled_so)
            except OSError:
                pass


_configure_bundled_libmagic()
