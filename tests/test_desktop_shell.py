"""Offscreen Qt tests for the PySide6 desktop shell foundation (Ticket 04)."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QLineEdit, QPushButton, QWidget  # noqa: E402

from jobscraper.config import load_config  # noqa: E402
from jobscraper.db import SCHEMA_VERSION, Database  # noqa: E402
from jobscraper.desktop.app import (  # noqa: E402
    _apply_onboarding_choices,
    bootstrap_context,
    run_smoke_test,
)
from jobscraper.desktop.dialogs import OnboardingDialog  # noqa: E402
from jobscraper.desktop.i18n import (  # noqa: E402
    TRANSLATIONS,
    Translator,
    bidi_html_line,
    escape_mnemonic,
    ltri,
    truncate_at_word,
)
from jobscraper.desktop.theme import (  # noqa: E402
    DARK_TOKENS,
    LIGHT_TOKENS,
    build_qpalette,
    build_qss,
    ensure_icon_assets,
    resolve_theme,
)
from jobscraper.desktop.widgets import (  # noqa: E402
    CustomTitleBar,
    FlowLayout,
    MultiSelectDropdown,
    make_scroll_page,
)
from jobscraper.desktop.window import DesktopMainWindow  # noqa: E402
from jobscraper.desktop.workers import WorkerRunner  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    app.setStyle("Fusion")
    return app


# ---------------------------------------------------------------------------
# CLI isolation
# ---------------------------------------------------------------------------

def test_cli_never_imports_pyside6():
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import jobscraper.cli, sys; assert 'PySide6' not in sys.modules",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stderr: {proc.stderr}"


# ---------------------------------------------------------------------------
# i18n & Bidi helpers
# ---------------------------------------------------------------------------

def test_translation_catalogs_have_complete_parity_and_no_blanks():
    en = TRANSLATIONS["en"]
    ar = TRANSLATIONS["ar"]
    assert en, "EN catalog must not be empty"
    assert set(en.keys()) == set(ar.keys()), (
        f"Missing in AR: {set(en) - set(ar)}; Extra in AR: {set(ar) - set(en)}"
    )
    for lang, table in (("en", en), ("ar", ar)):
        for key, value in table.items():
            assert isinstance(value, str) and value.strip(), f"Empty {lang} key: {key}"


def test_translator_escapes_mnemonics_and_formats():
    assert escape_mnemonic("Sources & Schedule") == "Sources && Schedule"
    assert escape_mnemonic("Sources && Schedule") == "Sources && Schedule"
    assert escape_mnemonic("Plain") == "Plain"

    tr = Translator("en")
    assert not tr.is_rtl
    assert tr.btn("nav_sources") == "Sources && Schedule"

    tr.language = "ar"
    assert tr.is_rtl
    assert tr.tr("nav_settings") == TRANSLATIONS["ar"]["nav_settings"]


def test_bidi_helpers_isolate_latin_and_anchor_punctuation():
    assert ltri("45,000 EGP") == "\u206645,000 EGP\u2069"

    ar_html = bidi_html_line("مطلوب مهندس Python/FastAPI بالقاهرة.")
    assert 'dir="rtl"' in ar_html
    assert "\u2066Python/FastAPI\u2069" in ar_html
    assert ".\u200f" in ar_html

    en_html = bidi_html_line("Senior Python Developer")
    assert 'dir="ltr"' in en_html

    assert truncate_at_word("one two three four five", 12) == "one two…"
    assert truncate_at_word("short", 20) == "short"


# ---------------------------------------------------------------------------
# Theme tokens, QPalette, SVG assets, QSS
# ---------------------------------------------------------------------------

def test_theme_tokens_match_validated_prototype():
    assert DARK_TOKENS["bg"] == "#0b0e14"
    assert DARK_TOKENS["sidebar"] == "#10141c"
    assert DARK_TOKENS["surface"] == "#151a24"
    assert DARK_TOKENS["accent"] == "#6c72f5"

    assert LIGHT_TOKENS["bg"] == "#eeede8"
    assert LIGHT_TOKENS["sidebar"] == "#f4f3ee"
    assert LIGHT_TOKENS["surface"] == "#f9f8f4"
    assert LIGHT_TOKENS["ink"] == "#2b2a27"
    assert LIGHT_TOKENS["accent"] == "#4c5c96"


def test_resolve_theme_palette_svg_icons_and_qss(qapp):
    dark = resolve_theme("dark", rtl=False)
    light = resolve_theme("light", rtl=True)
    sys_theme = resolve_theme("system", rtl=False)

    assert dark["name"] == "dark" and dark["rtl"] is False
    assert light["name"] == "light" and light["rtl"] is True
    assert sys_theme["name"] in ("dark", "light")

    # Explicit QPalette avoids OS dark bleed into Light scroll viewports.
    light_pal = build_qpalette(light)
    assert light_pal.color(light_pal.ColorRole.Window).name() == "#eeede8"
    assert light_pal.color(light_pal.ColorRole.Base).name() == "#f9f8f4"
    assert light_pal.color(light_pal.ColorRole.Text).name() == "#2b2a27"

    icons_dark = ensure_icon_assets(dark)
    icons_light = ensure_icon_assets(light)
    for key in ("spin_up", "spin_down", "combo_down", "check", "menu"):
        assert Path(icons_dark[key]).is_file()
        assert Path(icons_light[key]).is_file()
        svg = Path(icons_dark[key]).read_text(encoding="utf-8")
        assert "<svg" in svg

    qss_ltr = build_qss(dark, icons_dark)
    qss_rtl = build_qss(light, icons_light)

    assert "border-right: 1px solid" in qss_ltr
    assert "text-align: left" in qss_ltr
    assert "border-left: 1px solid" in qss_rtl
    assert "text-align: right" in qss_rtl
    assert "QScrollBar::handle:vertical" in qss_ltr
    assert "QSpinBox::up-arrow" in qss_ltr
    assert "QDoubleSpinBox::down-arrow" in qss_ltr
    assert "QComboBox::down-arrow" in qss_ltr
    assert icons_dark["spin_up"] in qss_ltr
    assert icons_dark["combo_down"] in qss_ltr


# ---------------------------------------------------------------------------
# Reusable widgets
# ---------------------------------------------------------------------------

def test_multiselect_dropdown_strict_vs_custom(qapp):
    options = [
        {"value": "on_site", "label": "On-site"},
        {"value": "hybrid", "label": "Hybrid"},
        {"value": "remote", "label": "Remote"},
    ]
    emitted: list[list[str]] = []

    strict = MultiSelectDropdown("Work modes", options, ["remote"], allow_custom=False)
    strict.selectionChanged.connect(emitted.append)
    assert strict.values() == ["remote"]
    assert strict.add_custom_value("teleport") is False
    assert strict.values() == ["remote"]

    popup = strict.open_popup()
    assert popup.findChild(QLineEdit, "customValueInput") is None
    popup.close()

    custom = MultiSelectDropdown("Cities", [{"value": "Cairo", "label": "Cairo"}], ["Cairo"], allow_custom=True)
    assert custom.add_custom_value("Alexandria") is True
    assert custom.values() == ["Cairo", "Alexandria"]
    popup2 = custom.open_popup()
    search = popup2.findChild(QLineEdit, "dropdownSearch")
    assert search is not None
    search.setText("alex")
    qapp.processEvents()
    cbs = [cb for cb in popup2.findChildren(QCheckBox)]
    assert len(cbs) == 1 and "Alexandria" in cbs[0].text()
    assert popup2.findChild(QLineEdit, "customValueInput") is not None
    clear_btn = popup2.findChild(QPushButton, "dropdownClearBtn")
    assert clear_btn is not None
    clear_btn.click()
    assert custom.values() == []
    popup2.close()


def test_flow_layout_and_scroll_page(qapp):
    inner = QWidget()
    flow = FlowLayout(inner, spacing=6)
    for idx in range(6):
        flow.addWidget(QLabel(f"Pill {idx}"))
    sc = make_scroll_page(inner)
    assert sc.widgetResizable() is True
    assert sc.viewport().autoFillBackground() is True
    assert inner.objectName() == "pageInner"


# ---------------------------------------------------------------------------
# Bootstrap, auto-init, read-only warning & OnboardingDialog
# ---------------------------------------------------------------------------

def test_bootstrap_auto_init_and_fresh_flag(tmp_path):
    data_dir = tmp_path / ".jobscraper"
    ctx = bootstrap_context(data_dir)
    assert ctx.is_fresh_instance is True
    assert ctx.read_only is False
    assert data_dir.is_dir()
    assert (data_dir / "config.json").is_file()
    assert (data_dir / "data.db").is_file()
    assert (data_dir / "instance_id").is_file()
    with ctx.db.connection() as conn:
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    assert version == SCHEMA_VERSION

    # Re-opening existing directory is no longer fresh.
    ctx2 = bootstrap_context(data_dir)
    assert ctx2.is_fresh_instance is False
    assert ctx2.read_only is False


def test_bootstrap_handles_unwritable_dir_gracefully(tmp_path, monkeypatch):
    data_dir = tmp_path / "locked_dir" / ".jobscraper"
    monkeypatch.setattr("jobscraper.desktop.app.is_data_dir_writable", lambda _p: False)
    ctx = bootstrap_context(data_dir)
    assert ctx.read_only is True
    assert not data_dir.exists()


def test_onboarding_dialog_steps_and_choices(qapp, tmp_path):
    ctx = bootstrap_context(tmp_path / ".jobscraper")
    dlg = OnboardingDialog(None, ctx)
    assert dlg.step == 0
    assert dlg.selected_data_dir() == ctx.paths.root
    assert dlg.back_btn.isEnabled() is False

    dlg.next_btn.click()
    assert dlg.step == 1
    assert dlg.back_btn.isEnabled() is True
    dlg.wuzzuf_cb.setChecked(True)
    dlg.whatsapp_cb.setChecked(True)

    dlg.next_btn.click()
    assert dlg.step == 2
    choices = dlg.result_choices()
    assert choices["wuzzuf_enabled"] is True
    assert choices["whatsapp_opt_in"] is True
    assert choices["filter_mode"] in ("ai_cli", "ai_api", "keywords")
    assert dlg.qr_btn.isEnabled() is False
    dlg.close()


def test_onboarding_qr_callback_enabled_and_invoked(qapp, tmp_path):
    ctx = bootstrap_context(tmp_path / ".jobscraper")
    called: list[object] = []
    dlg = OnboardingDialog(None, ctx, on_open_qr=lambda parent: called.append(parent))
    assert dlg.qr_btn.isEnabled() is True
    dlg.qr_btn.click()
    assert called == [dlg]
    dlg.close()


def test_apply_onboarding_choices_sets_filter_mode_and_reopens_data_dir(tmp_path):
    default_dir = tmp_path / "default_data"
    custom_dir = tmp_path / "custom_data"
    ctx = bootstrap_context(default_dir)

    _apply_onboarding_choices(
        ctx,
        {
            "data_dir": str(custom_dir),
            "wuzzuf_enabled": True,
            "filter_mode": "ai_api",
        },
    )
    assert ctx.paths.root == custom_dir.resolve()
    assert ctx.config.filter_mode == "ai"
    assert ctx.config.ai_backend == "api"
    assert ctx.config.wuzzuf.enabled is True
    assert load_config(bootstrap_context(default_dir).paths).desktop.data_dir == str(custom_dir)

    _apply_onboarding_choices(
        ctx,
        {
            "data_dir": str(custom_dir),
            "wuzzuf_enabled": False,
            "filter_mode": "ai_cli",
        },
    )
    assert ctx.config.filter_mode == "ai"
    assert ctx.config.ai_backend != "api"
    assert ctx.config.classify_when == "manual"
    assert load_config(ctx.paths).filter_mode == "ai"

    _apply_onboarding_choices(
        ctx,
        {
            "data_dir": str(custom_dir),
            "wuzzuf_enabled": False,
            "filter_mode": "keywords",
        },
    )
    assert ctx.config.filter_mode == "keywords"
    assert load_config(ctx.paths).filter_mode == "keywords"


def test_bootstrap_follows_desktop_data_dir_override(tmp_path, monkeypatch):
    default_root = tmp_path / "cwd" / ".jobscraper"
    target_root = tmp_path / "moved" / ".jobscraper"
    monkeypatch.delenv("JOBSCRAPER_DATA_DIR", raising=False)
    monkeypatch.setattr("jobscraper.desktop.app.AppPaths.create", lambda override=None, import_legacy=False: (
        __import__("jobscraper.paths", fromlist=["AppPaths"]).AppPaths(
            root=(Path(override).expanduser().resolve() if override else default_root.resolve())
        )
    ))

    initial = bootstrap_context()
    assert initial.paths.root == default_root.resolve()
    initial.config.desktop.data_dir = str(target_root)
    initial.save_config()

    followed = bootstrap_context()
    assert followed.paths.root == target_root.resolve()
    assert (target_root / "data.db").is_file()

    # Explicit data_dir argument still wins over config.desktop.data_dir.
    explicit = bootstrap_context(default_root)
    assert explicit.paths.root == default_root.resolve()


# ---------------------------------------------------------------------------
# DesktopMainWindow shell, topbar hygiene, RTL flip, resize 640x360, close
# ---------------------------------------------------------------------------

def test_main_window_shell_contracts(qapp, tmp_path):
    ctx = bootstrap_context(tmp_path / ".jobscraper")
    win = DesktopMainWindow(ctx)
    win.resize(1180, 720)
    win.show()
    qapp.processEvents()

    # Theme & Language controls MUST NEVER live in the main topbar.
    topbar_text = " ".join(
        w.text() for w in win.topbar.findChildren(QLabel)
    ) + " " + " ".join(
        w.text() for w in win.topbar.findChildren(QPushButton)
    )
    assert "Dark" not in topbar_text
    assert "Light" not in topbar_text
    assert "العربية" not in topbar_text
    assert "Theme" not in topbar_text
    assert "Language" not in topbar_text

    # Custom frameless titlebar installed.
    assert win.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert isinstance(win.titlebar, CustomTitleBar)

    # Minimum 640x360 accepted cleanly and collapses sidebar below 860px.
    assert win.minimumWidth() == 640
    assert win.minimumHeight() == 360
    win.resize(640, 360)
    qapp.processEvents()
    assert win.width() == 640
    assert win.height() == 360
    assert win.sidebar.isVisible() is False

    # Manual hamburger toggle re-opens sidebar even at 640px.
    win.titlebar.btn_menu.click()
    qapp.processEvents()
    assert win.sidebar.isVisible() is True

    # Plug custom Wave 3 page cleanly via set_page().
    custom_page = QLabel("Wave 3 Workspace")
    win.set_page("workspace", custom_page)
    win.show_screen("workspace")
    assert win.current_screen() == "workspace"
    assert win.pages.currentWidget() is custom_page

    # Live preference switch persists to config.json and flips RTL.
    win.apply_preferences(theme="light", language="ar", persist=True)
    qapp.processEvents()
    assert win.layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert win.tokens["name"] == "light"
    reloaded = load_config(ctx.paths)
    assert reloaded.desktop.theme == "light"
    assert reloaded.desktop.language == "ar"

    # Active lock banner toggles fetch/classify buttons safely.
    win.set_active_locks({"fetch.lock": True, "classify.lock": False, "whatsapp.lock": False})
    assert win.lock_wrap.isVisible() is True
    assert win.btn_fetch.isEnabled() is False
    win.set_active_locks({"fetch.lock": False, "classify.lock": False, "whatsapp.lock": False})
    assert win.lock_wrap.isVisible() is False
    assert win.btn_fetch.isEnabled() is True

    # Refresh counts reflects DB state.
    counts = win.refresh_counts()
    assert counts.unreviewed == 0

    # Clean exit shuts down runner with no tray daemon.
    assert win.close() is True


def test_worker_runner_emits_and_shuts_down(qapp):
    runner = WorkerRunner()
    events: list[dict] = []
    results: list[object] = []

    def work(cancel_event: threading.Event, emit_event):
        emit_event({"phase": "start", "message": "go"})
        if cancel_event.is_set():
            return "cancelled"
        return 42

    task = runner.start(work, name="test", on_event=events.append, on_result=results.append)
    deadline = time.monotonic() + 3.0
    while task.isRunning() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()
    assert results == [42]
    assert events and events[0]["phase"] == "start"
    runner.shutdown()


def test_smoke_test_exits_zero_in_temp_dir(tmp_path):
    rc = run_smoke_test(tmp_path / "smoke-data")
    assert rc == 0
