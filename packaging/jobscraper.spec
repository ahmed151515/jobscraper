# Build with:
#   pyinstaller --noconfirm packaging/jobscraper.spec
#
# The bundle is intentionally one-directory. neonize loads a native DLL/so
# from its package directory, so one-file extraction adds startup and cleanup
# failure modes for little benefit.
#
# This spec builds the LEAN CLI bundle with zero Qt/PySide6 modules or binaries.
import ctypes.util
import os
import sys

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
neonize_datas, neonize_binaries, neonize_hidden = collect_all("neonize")
keyring_datas, keyring_binaries, keyring_hidden = collect_all("keyring")
tzdata_datas = collect_data_files("tzdata")
jobscraper_datas = collect_data_files(
    "jobscraper", includes=["migrations/*.sql", "skills/*.md"]
)
questionary_hidden = collect_submodules("questionary")

extra_binaries = []
extra_datas = []
if sys.platform.startswith("linux"):
    # Best-effort bundling of libmagic.so.1 + magic.mgc (see rthook_libmagic.py).
    # Keep `apt install libmagic1` documented until clean-container verification passes.
    import shutil

    libmagic_candidates = [
        ctypes.util.find_library("magic"),
        "/usr/lib/x86_64-linux-gnu/libmagic.so.1",
        "/usr/lib64/libmagic.so.1",
        "/lib/x86_64-linux-gnu/libmagic.so.1",
    ]
    for candidate in libmagic_candidates:
        if candidate and os.path.isfile(candidate):
            real_path = os.path.realpath(candidate)
            if os.path.basename(real_path) == "libmagic.so.1":
                extra_binaries.append((real_path, "."))
            else:
                stage_dir = os.path.join(workpath, "_libmagic")
                os.makedirs(stage_dir, exist_ok=True)
                staged_so = os.path.join(stage_dir, "libmagic.so.1")
                shutil.copy2(real_path, staged_so)
                extra_binaries.append((staged_so, "."))
            break
    for mgc_candidate in (
        "/usr/share/misc/magic.mgc",
        "/usr/share/file/magic.mgc",
        "/usr/lib/file/magic.mgc",
    ):
        if os.path.isfile(mgc_candidate):
            extra_datas.append((mgc_candidate, "."))
            break

a = Analysis(
    [os.path.join(SPECPATH, "entry.py")],
    pathex=[os.path.join(ROOT, "src")],
    binaries=neonize_binaries + keyring_binaries + extra_binaries,
    datas=neonize_datas + keyring_datas + tzdata_datas + jobscraper_datas + extra_datas,
    hiddenimports=neonize_hidden + keyring_hidden + questionary_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[os.path.join(SPECPATH, "rthook_libmagic.py")],
    excludes=[
        "PySide6",
        "shiboken6",
        "jobscraper.desktop",
        "pytest",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="js",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)
targets = [exe]
if sys.platform == "win32":
    exe_w = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="jsw",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=True,
    )
    targets.append(exe_w)
coll = COLLECT(
    *targets,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="JobScraper",
)
