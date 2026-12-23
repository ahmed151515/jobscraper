"""Theme tokens, QPalette, inline SVG icon assets, and global root-only QSS."""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QWidget

DARK_TOKENS: dict[str, str] = {
    "name": "dark",
    "bg": "#0b0e14",
    "sidebar": "#10141c",
    "surface": "#151a24",
    "surface_alt": "#1a2130",
    "border": "#252c3d",
    "ink": "#e6eaf2",
    "muted": "#8b95a8",
    "accent": "#6c72f5",
    "accent_hover": "#7e83f7",
    "accent_soft": "#1f2447",
    "accent_ink": "#ffffff",
    "ok": "#34d399",
    "ok_soft": "#102d26",
    "warn": "#f59e0b",
    "warn_soft": "#2e2311",
    "danger": "#f87171",
    "danger_soft": "#32191c",
    "wa": "#34d399",
    "wa_soft": "#102a24",
    "wz": "#60a5fa",
    "wz_soft": "#13233b",
    "close_hover": "#c44b4b",
}

LIGHT_TOKENS: dict[str, str] = {
    "name": "light",
    "bg": "#eeede8",
    "sidebar": "#f4f3ee",
    "surface": "#f9f8f4",
    "surface_alt": "#e7e5de",
    "border": "#d6d3ca",
    "ink": "#2b2a27",
    "muted": "#6c6961",
    "accent": "#4c5c96",
    "accent_hover": "#3f4e84",
    "accent_soft": "#e1e4f0",
    "accent_ink": "#f9f8f4",
    "ok": "#2c6b53",
    "ok_soft": "#dfece6",
    "warn": "#8a611c",
    "warn_soft": "#f1e8d4",
    "danger": "#9b3d3d",
    "danger_soft": "#f2e1e1",
    "wa": "#2c6b53",
    "wa_soft": "#dfece6",
    "wz": "#395985",
    "wz_soft": "#dfe7f2",
    "close_hover": "#c44b4b",
}

_ICON_CACHE_ROOT = Path(tempfile.gettempdir()) / "jobscraper_qt_icons"


def resolve_theme(mode: str, *, rtl: bool = False) -> dict[str, Any]:
    """Resolve ``system`` | ``dark`` | ``light`` into a concrete token dict."""
    if mode == "light":
        base = LIGHT_TOKENS
    elif mode == "dark":
        base = DARK_TOKENS
    else:
        app = QApplication.instance()
        hints = app.styleHints() if app is not None else None
        if (
            hints is not None
            and hasattr(hints, "colorScheme")
            and hints.colorScheme() == Qt.ColorScheme.Light
        ):
            base = LIGHT_TOKENS
        else:
            base = DARK_TOKENS
    resolved: dict[str, Any] = dict(base)
    resolved["rtl"] = bool(rtl)
    return resolved


def _svg_templates(tokens: dict[str, Any]) -> dict[str, str]:
    # Use high-contrast foreground for arrows so dark-mode spinboxes and combos pop clearly.
    arrow_fg = "#e6eaf2" if tokens["name"] == "dark" else "#2b2a27"
    muted_fg = str(tokens["muted"])
    accent_ink = str(tokens["accent_ink"])
    return {
        "spin_up": (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="6" viewBox="0 0 10 6">'
            f'<path d="M1 5L5 1L9 5" fill="none" stroke="{arrow_fg}" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round"/></svg>'
        ),
        "spin_down": (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="6" viewBox="0 0 10 6">'
            f'<path d="M1 1L5 5L9 1" fill="none" stroke="{arrow_fg}" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round"/></svg>'
        ),
        "combo_down": (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="8" viewBox="0 0 12 8">'
            f'<path d="M1.5 1.75L6 6.25L10.5 1.75" fill="none" stroke="{arrow_fg}" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round"/></svg>'
        ),
        "check": (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
            f'<path d="M2.2 6.3L4.9 9L9.8 3.2" fill="none" stroke="{accent_ink}" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round"/></svg>'
        ),
        "menu": (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">'
            f'<path d="M2.5 4h11M2.5 8h11M2.5 12h11" stroke="{arrow_fg}" stroke-width="1.6" '
            f'stroke-linecap="round"/></svg>'
        ),
        "win_min": (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
            f'<path d="M2 6h8" stroke="{muted_fg}" stroke-width="1.4" stroke-linecap="round"/></svg>'
        ),
        "win_max": (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
            f'<rect x="2" y="2" width="8" height="8" rx="1" fill="none" stroke="{muted_fg}" '
            f'stroke-width="1.3"/></svg>'
        ),
        "win_restore": (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
            f'<path d="M3.5 3.5V2h6.5v6.5h-1.5" fill="none" stroke="{muted_fg}" stroke-width="1.2"/>'
            f'<rect x="2" y="3.5" width="6.5" height="6.5" rx="0.8" fill="none" stroke="{muted_fg}" '
            f'stroke-width="1.2"/></svg>'
        ),
        "win_close": (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
            f'<path d="M2.5 2.5l7 7M9.5 2.5l-7 7" stroke="{muted_fg}" stroke-width="1.4" '
            f'stroke-linecap="round"/></svg>'
        ),
        "win_close_hover": (
            '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
            '<path d="M2.5 2.5l7 7M9.5 2.5l-7 7" stroke="#ffffff" stroke-width="1.5" '
            'stroke-linecap="round"/></svg>'
        ),
    }


def ensure_icon_assets(tokens: dict[str, Any]) -> dict[str, str]:
    """Write inline SVG icons for the active theme into a runtime cache dir.

    Returns POSIX forward-slash file paths suitable for Qt QSS ``url(...)``.
    Works identically from source installs and frozen PyInstaller bundles.
    """
    svgs = _svg_templates(tokens)
    digest = hashlib.sha256(
        f"{tokens['name']}:{tokens['muted']}:{tokens['accent_ink']}".encode("utf-8")
    ).hexdigest()[:10]
    target_dir = _ICON_CACHE_ROOT / f"{tokens['name']}_{digest}"
    target_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}
    for name, content in svgs.items():
        path = target_dir / f"{name}.svg"
        if not path.is_file() or path.read_text(encoding="utf-8") != content:
            path.write_text(content, encoding="utf-8")
        paths[name] = path.resolve().as_posix()
    return paths


def build_qpalette(tokens: dict[str, Any]) -> QPalette:
    """Build an explicit QPalette so OS Dark mode never bleeds into Light viewports."""
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(tokens["bg"]))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(tokens["ink"]))
    pal.setColor(QPalette.ColorRole.Base, QColor(tokens["surface"]))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(tokens["surface_alt"]))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(tokens["surface"]))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(tokens["ink"]))
    pal.setColor(QPalette.ColorRole.Text, QColor(tokens["ink"]))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(tokens["muted"]))
    pal.setColor(QPalette.ColorRole.Button, QColor(tokens["surface_alt"]))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(tokens["ink"]))
    pal.setColor(QPalette.ColorRole.BrightText, QColor(tokens["accent_ink"]))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(tokens["accent"]))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(tokens["accent_ink"]))
    pal.setColor(QPalette.ColorRole.Link, QColor(tokens["accent"]))
    pal.setColor(QPalette.ColorRole.Dark, QColor(tokens["border"]))
    pal.setColor(QPalette.ColorRole.Mid, QColor(tokens["border"]))
    pal.setColor(QPalette.ColorRole.Light, QColor(tokens["surface_alt"]))
    return pal


def build_qss(tokens: dict[str, Any], icons: dict[str, str] | None = None) -> str:
    """Generate root-only global QSS for the entire Desktop application.

    Never call inline ``setStyleSheet()`` on scroll-area inner widgets — Qt 6
    strips ancestor QSS rules (such as ``#primaryBtn``) inside subtrees.
    """
    t = tokens
    ic = icons if icons is not None else ensure_icon_assets(t)
    side_border = "left" if t.get("rtl") else "right"
    align = "right" if t.get("rtl") else "left"
    spin_side = "left" if t.get("rtl") else "right"
    pad_side = "padding-left" if t.get("rtl") else "padding-right"
    return f"""
    QMainWindow, QWidget#root {{
        background-color: {t["bg"]};
        color: {t["ink"]};
        font-family: "Segoe UI", "Noto Sans Arabic", sans-serif;
        font-size: 13px;
    }}
    QDialog {{
        background-color: {t["surface"]};
        color: {t["ink"]};
    }}
    QWidget {{
        color: {t["ink"]};
    }}
    QFrame#outerFrame {{
        background-color: {t["bg"]};
        border: 1px solid {t["border"]};
    }}
    QFrame#titlebar {{
        background-color: {t["sidebar"]};
        border-bottom: 1px solid {t["border"]};
    }}
    QFrame#sidebar {{
        background-color: {t["sidebar"]};
        border-{side_border}: 1px solid {t["border"]};
    }}
    QFrame#topbar {{
        background-color: {t["sidebar"]};
        border-bottom: 1px solid {t["border"]};
    }}
    QFrame#listPane {{
        background-color: {t["bg"]};
        border-{side_border}: 1px solid {t["border"]};
    }}
    QFrame#card, QFrame#section {{
        background-color: {t["surface"]};
        border: 1px solid {t["border"]};
        border-radius: 10px;
    }}
    QFrame#backendCard {{
        background-color: {t["surface_alt"]};
        border: 1px solid {t["border"]};
        border-radius: 8px;
    }}
    QFrame#backendCard[active="true"] {{
        background-color: {t["accent_soft"]};
        border: 2px solid {t["accent"]};
    }}
    QFrame#subtleBox {{
        background-color: {t["surface_alt"]};
        border: 1px solid {t["border"]};
        border-radius: 8px;
    }}
    QFrame#warnBanner {{
        background-color: {t["warn_soft"]};
        border: 1px solid {t["warn"]};
        border-radius: 8px;
    }}
    QFrame#dangerBox {{
        background-color: {t["danger_soft"]};
        border: 1px solid {t["danger"]};
        border-radius: 8px;
    }}
    QFrame#okBox {{
        background-color: {t["ok_soft"]};
        border: 1px solid {t["ok"]};
        border-radius: 8px;
    }}
    QFrame#popupPanel {{
        background-color: {t["surface"]};
        border: 1px solid {t["accent"]};
        border-radius: 8px;
    }}
    QFrame#toastBanner {{
        background-color: {t["surface"]};
        border: 1px solid {t["accent"]};
        border-radius: 8px;
    }}
    QFrame#toastBanner[kind="error"] {{
        background-color: {t["danger_soft"]};
        border-color: {t["danger"]};
    }}
    QFrame#toastBanner[kind="warn"] {{
        background-color: {t["warn_soft"]};
        border-color: {t["warn"]};
    }}
    QFrame#toastBanner[kind="ok"] {{
        background-color: {t["ok_soft"]};
        border-color: {t["ok"]};
    }}
    QLabel#logoBadge {{
        background-color: {t["accent"]};
        color: {t["accent_ink"]};
        border-radius: 5px;
        font-size: 10px;
        font-weight: 800;
    }}
    QLabel#titleLbl {{
        font-size: 12px;
        font-weight: 600;
        color: {t["ink"]};
    }}
    QLabel#brandLbl {{
        font-size: 15px;
        font-weight: 700;
        color: {t["ink"]};
    }}
    QLabel#sectionCaption {{
        font-size: 10px;
        font-weight: 700;
        color: {t["muted"]};
    }}
    QLabel#statusTitle {{
        font-size: 11px;
        font-weight: 600;
        color: {t["ink"]};
    }}
    QLabel#warnText {{
        color: {t["warn"]};
    }}
    QLabel#okText {{
        color: {t["ok"]};
    }}
    QLabel#dangerText {{
        color: {t["danger"]};
    }}
    QToolButton#menuBtn {{
        background: transparent;
        border: none;
        border-radius: 5px;
        padding: 4px;
    }}
    QToolButton#menuBtn:hover {{
        background-color: {t["surface_alt"]};
    }}
    QPushButton#winBtn, QPushButton#winCloseBtn {{
        background: transparent;
        border: none;
        border-radius: 0px;
        color: {t["muted"]};
        padding: 0px;
        min-width: 42px;
        min-height: 36px;
    }}
    QPushButton#winBtn:hover {{
        background-color: {t["surface_alt"]};
        color: {t["ink"]};
    }}
    QPushButton#winCloseBtn:hover {{
        background-color: {t["close_hover"]};
        color: #ffffff;
    }}
    QPushButton {{
        background-color: {t["surface_alt"]};
        border: 1px solid {t["border"]};
        border-radius: 7px;
        padding: 5px 11px;
        color: {t["ink"]};
        font-weight: 500;
    }}
    QPushButton:hover {{
        border-color: {t["accent"]};
    }}
    QPushButton:disabled {{
        color: {t["muted"]};
    }}
    QPushButton#primaryBtn {{
        background-color: {t["accent"]};
        border: 1px solid {t["accent"]};
        color: {t["accent_ink"]};
        font-weight: 600;
    }}
    QPushButton#primaryBtn:hover {{
        background-color: {t["accent_hover"]};
    }}
    QPushButton#primaryBtn:disabled {{
        background-color: {t["surface_alt"]};
        border-color: {t["border"]};
        color: {t["muted"]};
    }}
    QPushButton#dangerBtn {{
        background-color: {t["danger_soft"]};
        border: 1px solid {t["danger"]};
        color: {t["danger"]};
        font-weight: 600;
    }}
    QPushButton#navBtn {{
        background: transparent;
        border: none;
        border-radius: 7px;
        padding: 7px 10px;
        text-align: {align};
        color: {t["muted"]};
    }}
    QPushButton#navBtn:hover {{
        background-color: {t["surface_alt"]};
        color: {t["ink"]};
    }}
    QPushButton#navBtn[active="true"] {{
        background-color: {t["accent_soft"]};
        color: {t["accent"]};
        font-weight: 600;
    }}
    QPushButton#chipBtn {{
        background-color: {t["accent_soft"]};
        border: 1px solid {t["accent"]};
        color: {t["accent"]};
        border-radius: 11px;
        padding: 2px 9px;
        font-size: 11.5px;
        font-weight: 600;
    }}
    QPushButton#dropdownTrigger {{
        background-color: {t["surface"]};
        border: 1px solid {t["border"]};
        border-radius: 7px;
        padding: 6px 10px;
        text-align: {align};
        color: {t["ink"]};
    }}
    QPushButton#dropdownTrigger:hover {{
        border-color: {t["accent"]};
    }}
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {{
        background-color: {t["surface"]};
        border: 1px solid {t["border"]};
        border-radius: 7px;
        padding: 5px 9px;
        color: {t["ink"]};
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{
        border-color: {t["accent"]};
    }}
    QComboBox {{
        {pad_side}: 26px;
    }}
    QComboBox::drop-down {{
        subcontrol-origin: padding;
        subcontrol-position: center {spin_side};
        width: 22px;
        border: none;
        background: transparent;
    }}
    QComboBox::down-arrow {{
        image: url("{ic["combo_down"]}");
        width: 10px;
        height: 7px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {t["surface"]};
        color: {t["ink"]};
        border: 1px solid {t["border"]};
        selection-background-color: {t["accent_soft"]};
        selection-color: {t["ink"]};
        outline: none;
    }}
    QSpinBox, QDoubleSpinBox {{
        {pad_side}: 24px;
    }}
    QSpinBox::up-button, QDoubleSpinBox::up-button {{
        subcontrol-origin: border;
        subcontrol-position: top {spin_side};
        width: 20px;
        border: none;
        border-bottom: 1px solid {t["border"]};
        border-top-{spin_side}-radius: 6px;
        background-color: {t["surface_alt"]};
    }}
    QSpinBox::down-button, QDoubleSpinBox::down-button {{
        subcontrol-origin: border;
        subcontrol-position: bottom {spin_side};
        width: 20px;
        border: none;
        border-bottom-{spin_side}-radius: 6px;
        background-color: {t["surface_alt"]};
    }}
    QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
    QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
        background-color: {t["accent_soft"]};
    }}
    QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
        image: url("{ic["spin_up"]}");
        width: 9px;
        height: 6px;
    }}
    QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
        image: url("{ic["spin_down"]}");
        width: 9px;
        height: 6px;
    }}
    QCheckBox {{
        spacing: 7px;
        color: {t["ink"]};
    }}
    QCheckBox::indicator {{
        width: 15px;
        height: 15px;
        border: 1px solid {t["border"]};
        border-radius: 4px;
        background-color: {t["surface"]};
    }}
    QCheckBox::indicator:hover {{
        border-color: {t["accent"]};
    }}
    QCheckBox::indicator:checked {{
        background-color: {t["accent"]};
        border-color: {t["accent"]};
        image: url("{ic["check"]}");
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 2px 0px;
    }}
    QScrollBar::handle:vertical {{
        background: {t["border"]};
        border-radius: 4px;
        min-height: 22px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {t["muted"]};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: none;
        border: none;
        height: 0px;
    }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 8px;
        margin: 0px 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: {t["border"]};
        border-radius: 4px;
        min-width: 22px;
    }}
    QScrollBar::handle:horizontal:hover {{
        background: {t["muted"]};
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
        background: none;
        border: none;
        width: 0px;
    }}
    QListWidget {{
        background: transparent;
        border: none;
        outline: none;
    }}
    QListWidget::item {{
        border-bottom: 1px solid {t["border"]};
        padding: 2px;
    }}
    QListWidget::item:selected {{
        background-color: {t["accent_soft"]};
    }}
    QTableWidget {{
        background-color: {t["surface"]};
        border: 1px solid {t["border"]};
        border-radius: 8px;
        gridline-color: {t["border"]};
        selection-background-color: {t["accent_soft"]};
        selection-color: {t["ink"]};
    }}
    QHeaderView::section {{
        background-color: {t["surface_alt"]};
        color: {t["muted"]};
        border: none;
        border-bottom: 1px solid {t["border"]};
        padding: 7px;
        font-weight: 600;
    }}
    QTabWidget::pane {{
        border: 1px solid {t["border"]};
        border-radius: 8px;
        background-color: {t["bg"]};
    }}
    QTabBar::tab {{
        background: transparent;
        color: {t["muted"]};
        padding: 8px 14px;
        border-bottom: 2px solid transparent;
        font-weight: 600;
    }}
    QTabBar::tab:selected {{
        color: {t["accent"]};
        border-bottom-color: {t["accent"]};
    }}
    QTextBrowser {{
        background: transparent;
        border: none;
        color: {t["ink"]};
        font-size: 13.5px;
    }}
    QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget {{
        border: none;
        background-color: {t["bg"]};
    }}
    QWidget#pageInner {{
        background-color: {t["bg"]};
    }}
    QWidget#detailInner {{
        background-color: {t["surface"]};
    }}
    QLabel#muted {{
        color: {t["muted"]};
        font-size: 12px;
    }}
    QLabel#h1 {{
        font-size: 18px;
        font-weight: 700;
    }}
    QLabel#h2 {{
        font-size: 13.5px;
        font-weight: 700;
    }}
    QLabel#badge {{
        background-color: {t["surface_alt"]};
        color: {t["muted"]};
        border-radius: 5px;
        padding: 2px 8px;
        font-size: 11px;
        font-weight: 600;
    }}
    QLabel#badge[variant="accent"] {{
        background-color: {t["accent_soft"]};
        color: {t["accent"]};
    }}
    QLabel#badge[variant="ok"] {{
        background-color: {t["ok_soft"]};
        color: {t["ok"]};
    }}
    QLabel#badge[variant="warn"] {{
        background-color: {t["warn_soft"]};
        color: {t["warn"]};
    }}
    QLabel#badge[variant="danger"] {{
        background-color: {t["danger_soft"]};
        color: {t["danger"]};
    }}
    QLabel#badge[variant="muted"] {{
        background-color: {t["surface_alt"]};
        color: {t["muted"]};
    }}
    QLabel#badge[variant="neutral"] {{
        background-color: {t["surface"]};
        color: {t["muted"]};
    }}
    QLabel#badge[variant="ink"] {{
        background-color: {t["surface_alt"]};
        color: {t["ink"]};
    }}
    QLabel#badge[variant="wa"] {{
        background-color: {t["wa_soft"]};
        color: {t["wa"]};
    }}
    QLabel#badge[variant="wz"] {{
        background-color: {t["wz_soft"]};
        color: {t["wz"]};
    }}
    QSizeGrip {{
        background: transparent;
    }}
    """


def apply_app_theme(
    target: QWidget,
    mode: str,
    *,
    rtl: bool = False,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Apply Fusion style, explicit QPalette, RTL direction, and root QSS."""
    app = QApplication.instance()
    tokens = resolve_theme(mode, rtl=rtl)
    icons = ensure_icon_assets(tokens)
    pal = build_qpalette(tokens)
    if app is not None:
        app.setPalette(pal)
        app.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight
        )
    target.setLayoutDirection(
        Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight
    )
    target.setStyleSheet(build_qss(tokens, icons))
    return tokens, icons
