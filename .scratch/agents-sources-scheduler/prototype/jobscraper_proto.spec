# PROTOTYPE (throwaway): companion jsw.exe (console=False) + js.exe (console=True)
import os
import sys

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", "..", ".."))
ENTRY = os.path.join(ROOT, "packaging", "entry.py")
neonize_datas, neonize_binaries, neonize_hidden = collect_all("neonize")
jobscraper_datas = collect_data_files("jobscraper", includes=["migrations/*.sql"])
questionary_hidden = collect_submodules("questionary")

a = Analysis(
    [ENTRY],
    pathex=[os.path.join(ROOT, "src")],
    binaries=neonize_binaries,
    datas=neonize_datas + jobscraper_datas,
    hiddenimports=neonize_hidden + questionary_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest"],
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
