"""Release guard checks for version consistency and portable archive contents."""

from __future__ import annotations

import argparse
import re
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path
from typing import Sequence

_FORBIDDEN_SUFFIXES = (".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3", ".log")
_FORBIDDEN_NAMES = frozenset({"secrets.json"})
_QT_MARKERS = ("pyside6", "shiboken6", "qt6")


def read_pyproject_version(pyproject_path: Path) -> str:
    """Read ``[project].version`` from ``pyproject.toml``."""
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    version = data.get("project", {}).get("version")
    if not isinstance(version, str) or not version.strip():
        raise ValueError(f"Missing [project].version in {pyproject_path}")
    return version.strip()


def read_package_version(init_path: Path) -> str:
    """Parse ``__version__`` from ``src/jobscraper/__init__.py`` without importing it."""
    text = init_path.read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', text, flags=re.MULTILINE)
    if not match:
        raise ValueError(f"Missing __version__ assignment in {init_path}")
    return match.group(1).strip()


def verify_versions(
    tag: str,
    pyproject_path: Path = Path("pyproject.toml"),
    init_path: Path = Path("src/jobscraper/__init__.py"),
) -> list[str]:
    """Return human-readable errors when release tag and package versions drift."""
    errors: list[str] = []
    expected = tag.strip()
    if expected.startswith("v"):
        expected = expected[1:]
    if not expected:
        return [f"Invalid empty release tag: {tag!r}"]

    pyproject_ver = read_pyproject_version(pyproject_path)
    package_ver = read_package_version(init_path)
    if pyproject_ver != expected:
        errors.append(
            f"Version mismatch: tag={expected} vs pyproject.toml={pyproject_ver}"
        )
    if package_ver != expected:
        errors.append(
            f"Version mismatch: tag={expected} vs {init_path}={package_ver}"
        )
    if pyproject_ver != package_ver:
        errors.append(
            f"Version mismatch: pyproject.toml={pyproject_ver} vs {init_path}={package_ver}"
        )
    return errors


def list_archive_members(archive_path: Path) -> list[str]:
    """List normalized archive member paths for ``.zip`` or ``.tar.gz`` bundles."""
    name = archive_path.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive_path, "r") as zf:
            return [info.filename.replace("\\", "/") for info in zf.infolist()]
    if name.endswith(".tar.gz") or name.endswith(".tgz"):
        with tarfile.open(archive_path, "r:gz") as tf:
            return [m.name.replace("\\", "/") for m in tf.getmembers()]
    raise ValueError(f"Unsupported archive format: {archive_path}")


def _check_forbidden_member(member: str) -> str | None:
    parts = [p for p in member.replace("\\", "/").split("/") if p and p != "."]
    lower_parts = [p.lower() for p in parts]
    if ".jobscraper" in lower_parts:
        return f"Forbidden data directory entry in archive: {member}"
    if not lower_parts:
        return None
    basename = lower_parts[-1]
    if basename in _FORBIDDEN_NAMES:
        return f"Forbidden secret file in archive: {member}"
    if basename.endswith(_FORBIDDEN_SUFFIXES):
        return f"Forbidden runtime file ({Path(basename).suffix}) in archive: {member}"
    return None


def verify_archive_contents(archive_path: Path, *, kind: str) -> list[str]:
    """Validate an archive contains no data/secrets/logs and matches its bundle kind."""
    if kind not in ("cli", "desktop"):
        raise ValueError(f"Unknown archive kind: {kind!r}")
    if not archive_path.is_file():
        return [f"Archive does not exist: {archive_path}"]

    members = list_archive_members(archive_path)
    errors: list[str] = []
    if not members:
        return [f"Archive is empty: {archive_path}"]

    basenames_lower: set[str] = set()
    has_pyside6 = False

    for raw in members:
        norm = raw.replace("\\", "/")
        err = _check_forbidden_member(norm)
        if err:
            errors.append(err)
        parts_lower = [p.lower() for p in norm.split("/") if p and p != "."]
        if parts_lower:
            basenames_lower.add(parts_lower[-1])
        joined_lower = "/".join(parts_lower)
        if "pyside6" in joined_lower:
            has_pyside6 = True
        if kind == "cli":
            if any(marker in part for part in parts_lower for marker in _QT_MARKERS):
                errors.append(f"CLI archive must not contain Qt/PySide6 entry: {norm}")

    is_windows = archive_path.name.lower().endswith(".zip")
    if kind == "cli":
        expected_js = "js.exe" if is_windows else "js"
        if expected_js not in basenames_lower:
            errors.append(f"CLI archive missing executable: {expected_js}")
        if is_windows and "jsw.exe" not in basenames_lower:
            errors.append("Windows CLI archive missing executable: jsw.exe")
    else:
        if not has_pyside6:
            errors.append("Desktop archive missing PySide6 runtime files")
        expected_desktop = "jobscraperdesktop.exe" if is_windows else "jobscraperdesktop"
        expected_js = "js.exe" if is_windows else "js"
        if expected_desktop not in basenames_lower:
            errors.append(f"Desktop archive missing executable: {expected_desktop}")
        if expected_js not in basenames_lower:
            errors.append(f"Desktop archive missing bundled CLI executable: {expected_js}")
        if is_windows and "jsw.exe" not in basenames_lower:
            errors.append("Windows Desktop archive missing bundled executable: jsw.exe")

    return errors


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Verify release tag version parity and portable archive hygiene."
    )
    parser.add_argument("--tag", default=None, help="Git release tag (e.g. v0.1.1)")
    parser.add_argument(
        "--pyproject",
        type=Path,
        default=Path("pyproject.toml"),
        help="Path to pyproject.toml",
    )
    parser.add_argument(
        "--init",
        type=Path,
        default=Path("src/jobscraper/__init__.py"),
        help="Path to src/jobscraper/__init__.py",
    )
    parser.add_argument("--archive", type=Path, default=None, help="Archive file to inspect")
    parser.add_argument(
        "--kind",
        choices=("cli", "desktop"),
        default="cli",
        help="Bundle kind for Qt/executable checks",
    )
    parser.add_argument(
        "--check-versions-only",
        action="store_true",
        help="Only check tag/pyproject/__version__ parity",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_arg_parser().parse_args(list(argv) if argv is not None else None)
    errors: list[str] = []

    if args.tag is not None:
        errors.extend(verify_versions(args.tag, args.pyproject, args.init))

    if not args.check_versions_only:
        if args.archive is None:
            errors.append("Missing --archive (or pass --check-versions-only)")
        else:
            errors.extend(verify_archive_contents(args.archive, kind=args.kind))

    if errors:
        for err in errors:
            print(f"GUARD FAIL: {err}", file=sys.stderr)
        return 1

    if args.check_versions_only:
        print(f"VERSION OK: tag={args.tag}")
    else:
        print(f"ARCHIVE OK: {args.archive} (kind={args.kind})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
