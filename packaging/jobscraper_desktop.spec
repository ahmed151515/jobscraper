# Build with:
#   pyinstaller --noconfirm --clean packaging/jobscraper_desktop.spec
#
# Builds the portable Desktop bundle containing JobScraperDesktop, js, and
# (on Windows) jsw.exe sharing a single _internal/ runtime directory.
#
# Uses PySide6-Essentials pruned of unused Qt modules while keeping QtCore,
# QtGui, QtWidgets, QtSvg (for inline SVG theme icons), and required plugins.
import ctypes.util
import os
import sys

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
neonize_datas, neonize_binaries, neonize_hidden = collect_all("neonize")
keyring_datas, keyring_binaries, keyring_hidden = collect_all("keyring")
segno_datas, segno_binaries, segno_hidden = collect_all("segno")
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

    for candidate in (
        ctypes.util.find_library("magic"),
        "/usr/lib/x86_64-linux-gnu/libmagic.so.1",
        "/usr/lib64/libmagic.so.1",
        "/lib/x86_64-linux-gnu/libmagic.so.1",
    ):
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

QT_EXCLUDES = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuick3D",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DAnimation",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtSql",
    "PySide6.QtNetwork",
    "PySide6.QtNetworkAuth",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtUiTools",
    "PySide6.QtTest",
    "PySide6.QtSensors",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtSerialPort",
    "PySide6.QtSerialBus",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtWebSockets",
    "PySide6.QtHttpServer",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPrintSupport",
    "PySide6.QtStateMachine",
    "PySide6.QtScxml",
    "PySide6.QtRemoteObjects",
    "PySide6.QtTextToSpeech",
    "PySide6.QtSpatialAudio",
    "PySide6.QtConcurrent",
    "PySide6.QtXml",
    "PySide6.QtDBus",
]

# Shared runtime libraries/data collected once into the single _internal/ dir.
common_binaries = neonize_binaries + keyring_binaries + segno_binaries + extra_binaries
common_datas = (
    neonize_datas
    + keyring_datas
    + segno_datas
    + tzdata_datas
    + jobscraper_datas
    + extra_datas
)
common_hidden = neonize_hidden + keyring_hidden + segno_hidden + questionary_hidden
rthooks = [os.path.join(SPECPATH, "rthook_libmagic.py")]

a_desktop = Analysis(
    [os.path.join(SPECPATH, "desktop_entry.py")],
    pathex=[os.path.join(ROOT, "src")],
    binaries=common_binaries,
    datas=common_datas,
    hiddenimports=common_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=rthooks,
    excludes=["pytest"] + QT_EXCLUDES,
    noarchive=False,
)

a_cli = Analysis(
    [os.path.join(SPECPATH, "entry.py")],
    pathex=[os.path.join(ROOT, "src")],
    binaries=common_binaries,
    datas=common_datas,
    hiddenimports=common_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=rthooks,
    excludes=["PySide6", "shiboken6", "jobscraper.desktop", "pytest"],
    noarchive=False,
)

# Prune clearly unused Qt plugins/libraries that hooks may still pull in.
# Keep QtSvg, iconengines/qsvgicon, imageformats/qsvg, platforms/*, and styles/*.
_DROP_SUBSTRINGS = (
    "/plugins/designer/",
    "/plugins/qmltooling/",
    "/plugins/sqldrivers/",
    "/plugins/tls/",
    "/plugins/networkinformation/",
    "/plugins/vectorimageformats/",
    "qt6pdf",
    "libqt6pdf",
    "qpdf.",
    "libqpdf.",
    "qt6qml",
    "libqt6qml",
    "qt6quick",
    "libqt6quick",
    "qt6webengine",
    "libqt6webengine",
    "qt6multimedia",
    "libqt6multimedia",
    "qt6sql",
    "libqt6sql",
    "qt63d",
    "libqt63d",
    "opengl32sw",
    "qt6virtualkeyboard",
    "libqt6virtualkeyboard",
)
# On Windows, Qt6Network/Qt6DBus/Qt6OpenGL are unused by QtWidgets-only apps.
# On Linux, libqxcb.so may link to libQt6DBus.so.6 / libQt6XcbQpa.so.6, so only
# drop those extras on Windows where we can verify cleanly.
if sys.platform == "win32":
    _DROP_SUBSTRINGS = _DROP_SUBSTRINGS + (
        "qt6network.dll",
        "qt6dbus.dll",
        "qt6opengl.dll",
        "qt6openglwidgets.dll",
        "d3dcompiler_47.dll",
    )


def _keep_entry(entry):
    norm = entry[0].replace("\\", "/").lower()
    return not any(token in norm for token in _DROP_SUBSTRINGS)


a_desktop.binaries = [b for b in a_desktop.binaries if _keep_entry(b)]
a_desktop.datas = [d for d in a_desktop.datas if _keep_entry(d)]

pyz_desktop = PYZ(a_desktop.pure)
pyz_cli = PYZ(a_cli.pure)

exe_desktop = EXE(
    pyz_desktop,
    a_desktop.scripts,
    [],
    exclude_binaries=True,
    name="JobScraperDesktop",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=True,
)

exe_cli = EXE(
    pyz_cli,
    a_cli.scripts,
    [],
    exclude_binaries=True,
    name="js",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)

targets = [exe_desktop, exe_cli]
if sys.platform == "win32":
    exe_jsw = EXE(
        pyz_cli,
        a_cli.scripts,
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
    targets.append(exe_jsw)


def _dedupe_toc(entries):
    seen = set()
    result = []
    for entry in entries:
        key = entry[0].replace("\\", "/").lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(entry)
    return result


coll = COLLECT(
    *targets,
    _dedupe_toc(list(a_desktop.binaries) + list(a_cli.binaries)),
    _dedupe_toc(list(a_desktop.datas) + list(a_cli.datas)),
    strip=False,
    upx=False,
    name="JobScraperDesktop",
)
