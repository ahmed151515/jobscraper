"""Settings & Diagnostics view (Theme, Language, Storage, Backups, MCP, Shortcuts)."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ... import __version__
from ...backup import create_pre_classify_backup, pre_classify_backup_path
from ...config import legacy_secrets_warning
from ...paths import is_data_dir_writable
from ...secrets import read_instance_id
from ..i18n import Translator, ltri
from ..widgets import FlowLayout, make_scroll_page, make_section_card

if TYPE_CHECKING:
    from ..app import AppContext

_REQUIRED_DB_TABLES = frozenset({"posts", "classifications", "sources"})


def _resolve_js_command(data_dir: Path) -> tuple[str, list[str]]:
    exe_name = "js.exe" if os.name == "nt" else "js"
    if getattr(sys, "frozen", False):
        sibling = Path(sys.executable).resolve().parent / exe_name
        if sibling.exists():
            return str(sibling), ["--data-dir", str(data_dir), "mcp"]
    found = shutil.which("js")
    if found:
        return found, ["--data-dir", str(data_dir), "mcp"]
    return sys.executable, ["-m", "jobscraper", "--data-dir", str(data_dir), "mcp"]


def _resolve_skill_path() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "jobscraper" / "skills" / "SKILL.md"
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parents[2] / "skills" / "SKILL.md"


def _build_mcp_snippet(data_dir: Path) -> str:
    command, args = _resolve_js_command(data_dir)
    payload = {
        "mcpServers": {
            "jobscraper": {
                "command": command,
                "args": args,
            }
        }
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)


def _validate_sqlite_backup(path: Path) -> None:
    if not path.is_file():
        raise ValueError("file does not exist")
    uri = path.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        if not row or str(row[0]).lower() != "ok":
            raise ValueError(f"integrity_check failed: {row[0] if row else 'empty'}")
        tables = {
            str(r[0])
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        missing = _REQUIRED_DB_TABLES - tables
        if missing:
            raise ValueError(f"missing required tables: {', '.join(sorted(missing))}")
    finally:
        conn.close()


def _format_mtime(path: Path) -> str:
    stat = path.stat()
    return datetime.fromtimestamp(stat.st_mtime).astimezone().strftime("%Y-%m-%d %H:%M:%S")


class SettingsView(QWidget):
    """Settings & Diagnostics screen — exclusive home for Theme and Language."""

    def __init__(
        self,
        ctx: AppContext,
        *,
        on_preferences_changed: Callable[[str, str], None] | None = None,
        on_data_dir_changed: Callable[[str], None] | None = None,
        on_backup_restored: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._translator: Translator = ctx.translator
        self._on_preferences_changed = on_preferences_changed
        self._on_data_dir_changed = on_data_dir_changed
        self._on_backup_restored = on_backup_restored
        self._updating_prefs = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(12)

        self.heading_lbl = QLabel()
        self.heading_lbl.setObjectName("h1")
        layout.addWidget(self.heading_lbl)

        # Legacy secrets.json warning banner (hidden unless detected)
        self.legacy_secrets_banner = QFrame()
        self.legacy_secrets_banner.setObjectName("warnBanner")
        legacy_lay = QVBoxLayout(self.legacy_secrets_banner)
        legacy_lay.setContentsMargins(12, 9, 12, 9)
        self.legacy_secrets_lbl = QLabel()
        self.legacy_secrets_lbl.setObjectName("warnText")
        self.legacy_secrets_lbl.setWordWrap(True)
        legacy_lay.addWidget(self.legacy_secrets_lbl)
        self.legacy_secrets_banner.setVisible(False)
        layout.addWidget(self.legacy_secrets_banner)

        # 1. Appearance & Language (exclusive home — NO notification toggle)
        app_card, app_lay = make_section_card()
        self.appearance_title_lbl = QLabel()
        self.appearance_title_lbl.setObjectName("h2")
        app_lay.addWidget(self.appearance_title_lbl)

        app_form = QFormLayout()
        app_form.setSpacing(8)
        self.theme_lbl = QLabel()
        self.theme_combo = QComboBox()
        self.theme_combo.setObjectName("settingsThemeCombo")
        self.theme_combo.addItem("System", "system")
        self.theme_combo.addItem("Dark", "dark")
        self.theme_combo.addItem("Light", "light")
        self.theme_combo.currentIndexChanged.connect(self._on_pref_combo_changed)
        app_form.addRow(self.theme_lbl, self.theme_combo)

        self.lang_lbl = QLabel()
        self.lang_combo = QComboBox()
        self.lang_combo.setObjectName("settingsLangCombo")
        self.lang_combo.addItem("English", "en")
        self.lang_combo.addItem("العربية (RTL)", "ar")
        self.lang_combo.currentIndexChanged.connect(self._on_pref_combo_changed)
        app_form.addRow(self.lang_lbl, self.lang_combo)
        app_lay.addLayout(app_form)
        layout.addWidget(app_card)

        # 2. Portable Storage & Backups
        store_card, store_lay = make_section_card()
        self.storage_title_lbl = QLabel()
        self.storage_title_lbl.setObjectName("h2")
        store_lay.addWidget(self.storage_title_lbl)

        self.readonly_banner = QFrame()
        self.readonly_banner.setObjectName("warnBanner")
        ro_lay = QVBoxLayout(self.readonly_banner)
        ro_lay.setContentsMargins(10, 8, 10, 8)
        self.readonly_lbl = QLabel()
        self.readonly_lbl.setObjectName("warnText")
        self.readonly_lbl.setWordWrap(True)
        ro_lay.addWidget(self.readonly_lbl)
        self.readonly_banner.setVisible(False)
        store_lay.addWidget(self.readonly_banner)

        store_form = QFormLayout()
        store_form.setSpacing(8)
        self.data_dir_key_lbl = QLabel()
        self.data_dir_lbl = QLabel()
        self.data_dir_lbl.setWordWrap(True)
        self.data_dir_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        store_form.addRow(self.data_dir_key_lbl, self.data_dir_lbl)

        self.instance_id_key_lbl = QLabel()
        self.instance_id_lbl = QLabel()
        self.instance_id_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        store_form.addRow(self.instance_id_key_lbl, self.instance_id_lbl)

        self.backups_key_lbl = QLabel()
        self.backup_status_lbl = QLabel()
        self.backup_status_lbl.setWordWrap(True)
        store_form.addRow(self.backups_key_lbl, self.backup_status_lbl)
        store_lay.addLayout(store_form)

        self.instance_id_note_lbl = QLabel()
        self.instance_id_note_lbl.setObjectName("muted")
        self.instance_id_note_lbl.setWordWrap(True)
        store_lay.addWidget(self.instance_id_note_lbl)

        store_btn_wrap = QWidget()
        store_flow = FlowLayout(store_btn_wrap, margin=0, spacing=8)
        self.open_folder_btn = QPushButton()
        self.open_folder_btn.setObjectName("openDataDirBtn")
        self.open_folder_btn.clicked.connect(self._open_data_folder)
        store_flow.addWidget(self.open_folder_btn)

        self.change_folder_btn = QPushButton()
        self.change_folder_btn.setObjectName("changeDataDirBtn")
        self.change_folder_btn.clicked.connect(self._change_data_folder)
        store_flow.addWidget(self.change_folder_btn)

        self.backup_btn = QPushButton()
        self.backup_btn.setObjectName("backupNowBtn")
        self.backup_btn.clicked.connect(self._backup_now)
        store_flow.addWidget(self.backup_btn)

        self.restore_btn = QPushButton()
        self.restore_btn.setObjectName("restoreBackupBtn")
        self.restore_btn.clicked.connect(self._restore_backup)
        store_flow.addWidget(self.restore_btn)
        store_lay.addWidget(store_btn_wrap)

        self.backup_feedback_lbl = QLabel("")
        self.backup_feedback_lbl.setObjectName("muted")
        self.backup_feedback_lbl.setWordWrap(True)
        store_lay.addWidget(self.backup_feedback_lbl)
        layout.addWidget(store_card)

        # 3. MCP & Interactive Agents
        mcp_card, mcp_lay = make_section_card()
        self.mcp_title_lbl = QLabel()
        self.mcp_title_lbl.setObjectName("h2")
        mcp_lay.addWidget(self.mcp_title_lbl)

        self.mcp_note_lbl = QLabel()
        self.mcp_note_lbl.setObjectName("muted")
        self.mcp_note_lbl.setWordWrap(True)
        mcp_lay.addWidget(self.mcp_note_lbl)

        mono = QFont("Consolas")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(10)

        self.mcp_edit = QPlainTextEdit()
        self.mcp_edit.setObjectName("mcpSnippetEdit")
        self.mcp_edit.setReadOnly(True)
        self.mcp_edit.setFont(mono)
        self.mcp_edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.mcp_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.mcp_edit.setFixedHeight(140)
        mcp_lay.addWidget(self.mcp_edit)

        mcp_btn_wrap = QWidget()
        mcp_flow = FlowLayout(mcp_btn_wrap, margin=0, spacing=8)
        self.copy_mcp_btn = QPushButton()
        self.copy_mcp_btn.setObjectName("copyMcpBtn")
        self.copy_mcp_btn.clicked.connect(self._copy_mcp_snippet)
        mcp_flow.addWidget(self.copy_mcp_btn)

        self.mcp_feedback_lbl = QLabel("")
        self.mcp_feedback_lbl.setObjectName("okText")
        mcp_flow.addWidget(self.mcp_feedback_lbl)
        mcp_lay.addWidget(mcp_btn_wrap)

        self.skill_lbl = QLabel()
        self.skill_lbl.setObjectName("muted")
        self.skill_lbl.setWordWrap(True)
        self.skill_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        mcp_lay.addWidget(self.skill_lbl)

        self.skill_note_lbl = QLabel()
        self.skill_note_lbl.setObjectName("muted")
        self.skill_note_lbl.setWordWrap(True)
        mcp_lay.addWidget(self.skill_note_lbl)
        layout.addWidget(mcp_card)

        # 4. Diagnostics & Shortcuts
        diag_card, diag_lay = make_section_card()
        self.diag_title_lbl = QLabel()
        self.diag_title_lbl.setObjectName("h2")
        diag_lay.addWidget(self.diag_title_lbl)

        self.version_lbl = QLabel()
        self.bundle_lbl = QLabel()
        self.shortcuts_title_lbl = QLabel()
        self.shortcuts_title_lbl.setObjectName("statusTitle")
        self.shortcuts_lbl = QLabel()
        self.shortcuts_lbl.setObjectName("muted")
        self.shortcuts_lbl.setWordWrap(True)
        diag_lay.addWidget(self.version_lbl)
        diag_lay.addWidget(self.bundle_lbl)
        diag_lay.addWidget(self.shortcuts_title_lbl)
        diag_lay.addWidget(self.shortcuts_lbl)
        layout.addWidget(diag_card)

        layout.addStretch()
        outer.addWidget(make_scroll_page(inner))

        self.retranslate_ui(self._translator)
        self.refresh()

    def refresh(self) -> None:
        """Reload dynamic paths, writability, backup timestamp, MCP snippet, and diagnostics."""
        tr = self._translator

        self._updating_prefs = True
        try:
            theme = getattr(self.ctx.config.desktop, "theme", self.ctx.theme_mode)
            lang = getattr(self.ctx.config.desktop, "language", tr.language)
            t_idx = self.theme_combo.findData(theme)
            if t_idx >= 0:
                self.theme_combo.setCurrentIndex(t_idx)
            l_idx = self.lang_combo.findData(lang)
            if l_idx >= 0:
                self.lang_combo.setCurrentIndex(l_idx)
        finally:
            self._updating_prefs = False

        # Legacy secrets.json banner
        legacy_warn = legacy_secrets_warning(self.ctx.paths)
        if legacy_warn:
            self.legacy_secrets_lbl.setText(tr.tr("st_legacy_secrets_warn"))
            self.legacy_secrets_banner.setVisible(True)
        else:
            self.legacy_secrets_banner.setVisible(False)

        # Data directory & writability
        data_root = self.ctx.paths.root
        self.data_dir_lbl.setText(ltri(str(data_root)))
        writable = (not self.ctx.read_only) and is_data_dir_writable(data_root)
        if writable:
            self.readonly_banner.setVisible(False)
        else:
            self.readonly_lbl.setText(
                tr.tr("st_data_dir_readonly", path=ltri(str(data_root)))
            )
            self.readonly_banner.setVisible(True)

        # instance_id
        inst_id = read_instance_id(self.ctx.paths)
        self.instance_id_lbl.setText(ltri(inst_id or "—"))

        # Rolling backup timestamp
        bpath = pre_classify_backup_path(self.ctx.paths)
        if bpath.is_file():
            self.backup_status_lbl.setText(
                tr.tr("st_last_backup", when=ltri(_format_mtime(bpath)))
            )
        else:
            self.backup_status_lbl.setText(tr.tr("st_no_backup"))

        # MCP snippet & SKILL.md
        self.mcp_edit.setPlainText(_build_mcp_snippet(data_root))
        self.skill_lbl.setText(
            tr.tr("st_skill_path", path=ltri(str(_resolve_skill_path())))
        )

        # Diagnostics
        self.version_lbl.setText(tr.tr("st_version", version=ltri(__version__)))
        bundle_key = (
            "st_bundle_frozen" if getattr(sys, "frozen", False) else "st_bundle_source"
        )
        self.bundle_lbl.setText(tr.tr(bundle_key))
        self.shortcuts_lbl.setText(tr.tr("st_shortcuts"))

    def _on_pref_combo_changed(self, _index: int) -> None:
        if self._updating_prefs:
            return
        theme = str(self.theme_combo.currentData() or "system")
        lang = str(self.lang_combo.currentData() or "en")
        if self._on_preferences_changed is not None:
            self._on_preferences_changed(theme, lang)

    def _open_data_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.ctx.paths.root.resolve())))

    def _change_data_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            self._translator.tr("st_btn_change_folder"),
            str(self.ctx.paths.root),
        )
        if chosen and self._on_data_dir_changed is not None:
            self._on_data_dir_changed(chosen)

    def _backup_now(self) -> None:
        tr = self._translator
        if self.ctx.read_only:
            self.backup_feedback_lbl.setText(tr.tr("st_backup_unavailable"))
            return
        target = create_pre_classify_backup(self.ctx.paths, self.ctx.db)
        if target is None:
            self.backup_feedback_lbl.setText(tr.tr("st_backup_unavailable"))
            return
        self.backup_feedback_lbl.setText(
            tr.tr("st_backup_created", path=ltri(str(target)))
        )
        self.refresh()

    def _restore_backup(self) -> None:
        tr = self._translator
        start_dir = (
            str(self.ctx.paths.backups)
            if self.ctx.paths.backups.is_dir()
            else str(self.ctx.paths.root)
        )
        selected, _ = QFileDialog.getOpenFileName(
            self,
            tr.tr("st_btn_restore"),
            start_dir,
            "SQLite DB (*.db *.sqlite);;All Files (*)",
        )
        if not selected:
            return
        backup_file = Path(selected)
        try:
            _validate_sqlite_backup(backup_file)
        except Exception as exc:
            QMessageBox.warning(
                self,
                tr.tr("st_restore_confirm_title"),
                tr.tr("st_restore_invalid", error=str(exc)),
            )
            return

        answer = QMessageBox.question(
            self,
            tr.tr("st_restore_confirm_title"),
            tr.tr("st_restore_confirm_body", path=str(backup_file)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        # WAL-safe page-level restore using SQLite online backup() API.
        source_uri = backup_file.resolve().as_uri() + "?mode=ro"
        source = sqlite3.connect(source_uri, uri=True)
        try:
            with self.ctx.db.connection() as target:
                source.backup(target)
                target.commit()
        finally:
            source.close()
        self.ctx.db.initialize()
        self.backup_feedback_lbl.setText(
            tr.tr("st_restore_success", path=ltri(str(backup_file)))
        )
        self.refresh()
        if self._on_backup_restored is not None:
            self._on_backup_restored()

    def _copy_mcp_snippet(self) -> None:
        app = QApplication.instance()
        if app is not None and app.clipboard() is not None:
            app.clipboard().setText(self.mcp_edit.toPlainText())
        self.mcp_feedback_lbl.setText(self._translator.tr("btn_copied"))

    def retranslate_ui(self, translator: Translator) -> None:
        """Apply updated language catalog and RTL/LTR layout direction live."""
        self._translator = translator
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft
            if translator.is_rtl
            else Qt.LayoutDirection.LeftToRight
        )
        self.heading_lbl.setText(translator.tr("st_heading"))
        self.appearance_title_lbl.setText(translator.tr("st_appearance"))
        self.theme_lbl.setText(translator.tr("st_theme"))
        self.lang_lbl.setText(translator.tr("st_language"))

        self._updating_prefs = True
        try:
            for val, key in (
                ("system", "st_theme_system"),
                ("dark", "st_theme_dark"),
                ("light", "st_theme_light"),
            ):
                idx = self.theme_combo.findData(val)
                if idx >= 0:
                    self.theme_combo.setItemText(idx, translator.tr(key))
            for val, key in (("en", "st_lang_en"), ("ar", "st_lang_ar")):
                idx = self.lang_combo.findData(val)
                if idx >= 0:
                    self.lang_combo.setItemText(idx, translator.tr(key))
        finally:
            self._updating_prefs = False

        self.storage_title_lbl.setText(translator.tr("st_storage"))
        self.data_dir_key_lbl.setText(translator.tr("st_data_dir"))
        self.instance_id_key_lbl.setText(translator.tr("st_instance_id"))
        self.backups_key_lbl.setText(translator.tr("st_backups"))
        self.instance_id_note_lbl.setText(translator.tr("st_instance_id_note"))
        self.open_folder_btn.setText(
            translator.btn("st_btn_open_folder")
        )
        self.change_folder_btn.setText(
            translator.btn("st_btn_change_folder")
        )
        self.backup_btn.setText(translator.btn("st_btn_backup"))
        self.restore_btn.setText(translator.btn("st_btn_restore"))

        self.mcp_title_lbl.setText(translator.tr("st_mcp"))
        self.mcp_note_lbl.setText(translator.tr("st_mcp_note"))
        self.copy_mcp_btn.setText(translator.btn("st_btn_copy_mcp"))
        self.skill_note_lbl.setText(translator.tr("st_skill_note"))

        self.diag_title_lbl.setText(translator.tr("st_diagnostics"))
        self.shortcuts_title_lbl.setText(translator.tr("st_shortcuts_heading"))
        self.refresh()
