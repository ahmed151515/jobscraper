"""PROTOTYPE (throwaway): inspect fd 1/2 and os.dup(1) under handleless pythonw."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

PROTO_DIR = Path(__file__).resolve().parent


def _child(out_path: str) -> int:
    from jobscraper import whatsapp

    res: dict[str, object] = {
        "sys_stdout_none": sys.stdout is None,
        "sys_stderr_none": sys.stderr is None,
    }
    try:
        d1 = os.dup(1)
        d2 = os.dup(2)
        res["dup1"] = d1
        res["dup2"] = d2
        try:
            res["fstat_dup1"] = oct(os.fstat(d1).st_mode)
        except OSError as exc:
            res["fstat_dup1_err"] = repr(exc)
        os.close(d1)
        os.close(d2)
    except Exception as exc:
        res["dup_err"] = repr(exc)
    try:
        with whatsapp._silenced_fd_output():
            res["silenced_ok"] = True
    except Exception as exc:
        res["silenced_err"] = repr(exc)
    Path(out_path).write_text(json.dumps(res, indent=2), encoding="utf-8")
    return 0


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--child":
        return _child(sys.argv[2])
    sys.path.insert(0, str(PROTO_DIR))
    import probe_no_handles as pnh

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "dup.json"
        pyw = Path(sys.executable).with_name("pythonw.exe")
        rc, wins = pnh._spawn_no_handles(
            subprocess.list2cmdline([str(pyw), str(Path(__file__)), "--child", str(out)])
        )
        print("pythonw dup test:", rc, wins, out.read_text(encoding="utf-8") if out.exists() else "NO OUTPUT")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
