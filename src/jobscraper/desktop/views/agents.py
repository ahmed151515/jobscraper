"""Agents & Filter Studio view (Ticket 08)."""

from __future__ import annotations

import copy
import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...ai import resolve_backend_binary
from ...ai_picker import (
    DEFAULT_API_BASE_URL,
    MODEL_FETCH_TIMEOUT,
    _models_url,
    discover_backend_models,
)
from ...cli_runner import run_cli_command
from ...config import (
    AI_BACKENDS,
    MAX_AI_BATCH_SIZE,
    MAX_AI_TIMEOUT,
    MIN_AI_BATCH_SIZE,
    MIN_AI_TIMEOUT,
    ConfigError,
    save_config,
    validate_config,
)
from ...secrets import legacy_secrets_warning
from ..api_key_dialog import ApiKeyDialog, resolve_api_key_source
from ..i18n import Translator, ltri
from ..widgets import FlowLayout, make_badge, make_scroll_page, make_section_card
from ..workers import WorkerRunner

if TYPE_CHECKING:
    from ..app import AppContext

_PROBE_TIMEOUT_CAP = 15.0
_KEYWORD_SPLIT_RE = re.compile(r"[,\n\r]+")


def _repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)


def _get_op(ops: Any, name: str, default: Callable[..., Any]) -> Callable[..., Any]:
    if ops is None:
        return default
    if isinstance(ops, dict):
        fn = ops.get(name)
        return fn if callable(fn) else default
    fn = getattr(ops, name, None)
    return fn if callable(fn) else default


def _parse_keywords(raw: str) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for part in _KEYWORD_SPLIT_RE.split(raw or ""):
        cleaned = part.strip()
        if cleaned and cleaned not in seen:
            result.append(cleaned)
            seen.add(cleaned)
    return result


def _default_test_connection(
    backend: str,
    *,
    base_url: str = "",
    api_key: str = "",
    binary_path: str = "",
    binary: Path | None = None,
    timeout: float = _PROBE_TIMEOUT_CAP,
) -> dict[str, Any]:
    """Zero-quota connection check: GET {base_url}/models for api, --version for CLI."""
    probe_timeout = max(1.0, min(float(timeout), _PROBE_TIMEOUT_CAP))
    if backend == "api":
        url = _models_url(base_url)
        if not url:
            return {"ok": False, "url": "", "models": [], "error": "Empty API endpoint"}
        req = urllib.request.Request(
            url,
            headers={"Accept": "application/json"},
            method="GET",
        )
        key = (api_key or "").strip()
        if key:
            req.add_header("Authorization", f"Bearer {key}")
        try:
            with urllib.request.urlopen(req, timeout=probe_timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace")
            payload = json.loads(body)
        except (
            urllib.error.HTTPError,
            urllib.error.URLError,
            TimeoutError,
            OSError,
            json.JSONDecodeError,
            ValueError,
        ) as exc:
            return {"ok": False, "url": url, "models": [], "error": str(exc)}
        models: list[str] = []
        if isinstance(payload, dict) and isinstance(payload.get("data"), list):
            for entry in payload["data"]:
                if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                    mid = entry["id"].strip()
                    if mid:
                        models.append(mid)
        return {"ok": True, "url": url, "models": models, "error": ""}

    resolved = binary
    if resolved is None:
        try:
            resolved = resolve_backend_binary(backend, binary_path)
        except OSError as exc:
            return {"ok": False, "path": "", "version": "", "error": str(exc)}
    if resolved is None:
        return {"ok": False, "path": "", "version": "", "error": "not found"}
    try:
        res = run_cli_command([str(resolved), "--version"], timeout=probe_timeout)
    except OSError as exc:
        return {"ok": False, "path": str(resolved), "version": "", "error": str(exc)}
    if res.timed_out:
        return {"ok": False, "path": str(resolved), "version": "", "error": "timed out"}
    if res.cancelled:
        return {"ok": False, "path": str(resolved), "version": "", "error": "cancelled"}
    output = (res.stdout or res.stderr or "").strip().splitlines()
    version = output[0].strip() if output else f"exit {res.returncode}"
    if res.returncode != 0:
        return {"ok": False, "path": str(resolved), "version": "", "error": version}
    return {"ok": True, "path": str(resolved), "version": version, "error": ""}


def _isolation_info(backend: str, translator: Translator) -> tuple[str, str]:
    """Return ``(badge_text, variant)`` for honest isolation tier display."""
    raw = AI_BACKENDS.get(backend, "best-effort")
    if raw == "zero-tool":
        return translator.tr("ag_isolation_zero"), "ok"
    if "windows" in raw.casefold():
        return translator.tr("ag_isolation_win_warn"), "danger"
    return translator.tr("ag_isolation_best"), "warn"


class _BackendCard(QFrame):
    """Clickable backend card with active highlight border and honest badges."""

    clicked = Signal(str)

    def __init__(self, backend: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.backend = backend
        self.setObjectName("backendCard")
        self.setProperty("active", "false")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(168)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        self.name_label = QLabel(backend)
        self.name_label.setObjectName("h2")
        layout.addWidget(self.name_label)

        self._badges_wrap = QWidget()
        self._badges_flow = FlowLayout(self._badges_wrap, margin=0, spacing=5)
        layout.addWidget(self._badges_wrap)

        self.availability_badge: QLabel | None = None
        self.isolation_badge: QLabel | None = None
        self._active = False

    def is_active(self) -> bool:
        return self._active

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        self.setProperty("active", "true" if self._active else "false")
        _repolish(self)

    def set_info(
        self,
        *,
        title: str,
        availability_text: str,
        availability_variant: str,
        isolation_text: str,
        isolation_variant: str,
    ) -> None:
        self.name_label.setText(title)
        while self._badges_flow.count():
            item = self._badges_flow.takeAt(0)
            if item and item.widget():
                w = item.widget()
                w.setParent(None)
                w.deleteLater()
        self.availability_badge = make_badge(availability_text, availability_variant)
        self.isolation_badge = make_badge(isolation_text, isolation_variant)
        self._badges_flow.addWidget(self.availability_badge)
        self._badges_flow.addWidget(self.isolation_badge)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.backend)
            event.accept()
            return
        super().mousePressEvent(event)


class AgentsFilterView(QWidget):
    """Agents & Filter Studio screen (mutually exclusive AI / Keyword modes)."""

    def __init__(
        self,
        ctx: AppContext,
        *,
        runner: WorkerRunner | None = None,
        picker_ops: Any = None,
        keyring_ops: Any = None,
        on_saved: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._tr = ctx.translator
        self._runner = runner if runner is not None else WorkerRunner(self)
        self._picker_ops = picker_ops
        self._keyring_ops = keyring_ops
        self._on_saved = on_saved

        self._active_backend: str = (
            ctx.config.ai_backend if ctx.config.ai_backend in AI_BACKENDS else "api"
        )
        self._discovered_binaries: dict[str, Path | None] = {}
        self._model_gen = 0
        self._test_gen = 0
        self._quota_warn_backend: str | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self._inner = QWidget()
        root_lay = QVBoxLayout(self._inner)
        root_lay.setContentsMargins(20, 18, 20, 20)
        root_lay.setSpacing(14)

        # Header row: heading, Filter version badge (vN), Save button
        header = QHBoxLayout()
        header.setSpacing(10)
        self.heading_lbl = QLabel()
        self.heading_lbl.setObjectName("h1")
        header.addWidget(self.heading_lbl)

        self._version_badge_wrap = QWidget()
        self._version_badge_lay = QHBoxLayout(self._version_badge_wrap)
        self._version_badge_lay.setContentsMargins(0, 0, 0, 0)
        self.version_badge = QLabel()
        self._version_badge_lay.addWidget(self.version_badge)
        header.addWidget(self._version_badge_wrap)

        header.addStretch()
        self.save_btn = QPushButton()
        self.save_btn.setObjectName("primaryBtn")
        self.save_btn.clicked.connect(self.save)
        header.addWidget(self.save_btn)
        root_lay.addLayout(header)

        # Legacy secrets.json inline warning banner
        self.legacy_banner = QFrame()
        self.legacy_banner.setObjectName("warnBanner")
        legacy_lay = QVBoxLayout(self.legacy_banner)
        legacy_lay.setContentsMargins(12, 8, 12, 8)
        self.legacy_label = QLabel()
        self.legacy_label.setObjectName("warnText")
        self.legacy_label.setWordWrap(True)
        legacy_lay.addWidget(self.legacy_label)
        self.legacy_banner.setVisible(False)
        root_lay.addWidget(self.legacy_banner)

        # Feedback banner (save / error status)
        self.feedback_banner = QFrame()
        self.feedback_banner.setObjectName("okBox")
        fb_lay = QVBoxLayout(self.feedback_banner)
        fb_lay.setContentsMargins(12, 8, 12, 8)
        self.feedback_label = QLabel()
        self.feedback_label.setWordWrap(True)
        fb_lay.addWidget(self.feedback_label)
        self.feedback_banner.setVisible(False)
        root_lay.addWidget(self.feedback_banner)

        # Mode selector card (mutually exclusive AI / Keyword)
        mode_card, mode_lay = make_section_card()
        self.mode_heading_lbl = QLabel()
        self.mode_heading_lbl.setObjectName("h2")
        mode_lay.addWidget(self.mode_heading_lbl)

        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_ai_radio = QRadioButton()
        self.mode_keywords_radio = QRadioButton()
        self.mode_group.addButton(self.mode_ai_radio)
        self.mode_group.addButton(self.mode_keywords_radio)

        mode_row = FlowLayout(margin=0, spacing=18)
        mode_row.addWidget(self.mode_ai_radio)
        mode_row.addWidget(self.mode_keywords_radio)
        mode_lay.addLayout(mode_row)
        self.mode_ai_radio.toggled.connect(self._sync_mode_visibility)
        self.mode_keywords_radio.toggled.connect(self._sync_mode_visibility)
        root_lay.addWidget(mode_card)

        # Keyword Mode section (include-only; no exclude keywords, no hybrid pre-filter)
        self.keywords_section, kw_lay = make_section_card()
        self.kw_heading_lbl = QLabel()
        self.kw_heading_lbl.setObjectName("h2")
        self.kw_note_lbl = QLabel()
        self.kw_note_lbl.setObjectName("muted")
        self.kw_note_lbl.setWordWrap(True)
        self.keywords_edit = QPlainTextEdit()
        self.keywords_edit.setObjectName("keywordsEdit")
        self.keywords_edit.setMinimumHeight(110)
        kw_lay.addWidget(self.kw_heading_lbl)
        kw_lay.addWidget(self.kw_note_lbl)
        kw_lay.addWidget(self.keywords_edit)
        root_lay.addWidget(self.keywords_section)

        # AI Mode section (globals, backend cards, backend config, untruncated prompt)
        self.ai_section = QWidget()
        ai_lay = QVBoxLayout(self.ai_section)
        ai_lay.setContentsMargins(0, 0, 0, 0)
        ai_lay.setSpacing(14)

        # Global AI settings card
        globals_card, globals_lay = make_section_card()
        globals_row = QGridLayout()
        globals_row.setHorizontalSpacing(14)
        globals_row.setVerticalSpacing(8)

        self.when_combo = QComboBox()
        self.when_combo.setObjectName("classifyWhenCombo")
        self.when_combo.addItem("", "manual")
        self.when_combo.addItem("", "on_fetch")
        self.when_combo.currentIndexChanged.connect(self._on_when_changed)

        self.batch_lbl = QLabel()
        self.batch_spin = QSpinBox()
        self.batch_spin.setObjectName("batchSizeSpin")
        self.batch_spin.setRange(MIN_AI_BATCH_SIZE, MAX_AI_BATCH_SIZE)

        self.timeout_lbl = QLabel()
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setObjectName("timeoutSpin")
        self.timeout_spin.setRange(MIN_AI_TIMEOUT, MAX_AI_TIMEOUT)

        globals_row.addWidget(self.when_combo, 0, 0, 1, 2)
        globals_row.addWidget(self.batch_lbl, 1, 0)
        globals_row.addWidget(self.batch_spin, 1, 1)
        globals_row.addWidget(self.timeout_lbl, 1, 2)
        globals_row.addWidget(self.timeout_spin, 1, 3)
        globals_row.setColumnStretch(4, 1)
        globals_lay.addLayout(globals_row)

        self.quota_warn_banner = QFrame()
        self.quota_warn_banner.setObjectName("warnBanner")
        qw_lay = QVBoxLayout(self.quota_warn_banner)
        qw_lay.setContentsMargins(10, 8, 10, 8)
        self.quota_warn_label = QLabel()
        self.quota_warn_label.setObjectName("warnText")
        self.quota_warn_label.setWordWrap(True)
        qw_lay.addWidget(self.quota_warn_label)
        self.quota_warn_banner.setVisible(False)
        globals_lay.addWidget(self.quota_warn_banner)
        ai_lay.addWidget(globals_card)

        # 5 clickable backend cards
        backends_card, backends_lay = make_section_card()
        self.backends_heading_lbl = QLabel()
        self.backends_heading_lbl.setObjectName("h2")
        backends_lay.addWidget(self.backends_heading_lbl)

        self.cards_wrap = QWidget()
        self.cards_flow = FlowLayout(self.cards_wrap, margin=0, spacing=10)
        self.backend_cards: dict[str, _BackendCard] = {}
        for name in AI_BACKENDS:
            card = _BackendCard(name)
            card.clicked.connect(lambda b=name: self.select_backend(b, user_initiated=True))
            self.backend_cards[name] = card
            self.cards_flow.addWidget(card)
        backends_lay.addWidget(self.cards_wrap)
        ai_lay.addWidget(backends_card)

        # Active backend settings card
        cfg_card, cfg_lay = make_section_card()
        cfg_grid = QGridLayout()
        cfg_grid.setHorizontalSpacing(10)
        cfg_grid.setVerticalSpacing(10)

        # API base_url
        self.base_url_lbl = QLabel()
        self.base_url_edit = QLineEdit()
        self.base_url_edit.setObjectName("baseUrlEdit")
        self.base_url_edit.setPlaceholderText(DEFAULT_API_BASE_URL)
        self.base_url_edit.editingFinished.connect(self._refresh_backend_cards)
        cfg_grid.addWidget(self.base_url_lbl, 0, 0)
        cfg_grid.addWidget(self.base_url_edit, 0, 1, 1, 2)

        # API key row
        self.api_key_lbl = QLabel()
        self.key_status_lbl = QLabel()
        self.key_status_lbl.setObjectName("muted")
        self.key_status_lbl.setWordWrap(True)
        self.set_key_btn = QPushButton()
        self.set_key_btn.setObjectName("setKeyBtn")
        self.set_key_btn.clicked.connect(self.open_api_key_dialog)
        cfg_grid.addWidget(self.api_key_lbl, 1, 0)
        cfg_grid.addWidget(self.key_status_lbl, 1, 1)
        cfg_grid.addWidget(self.set_key_btn, 1, 2)

        # Custom binary_path (CLI backends)
        self.binary_lbl = QLabel()
        self.binary_path_edit = QLineEdit()
        self.binary_path_edit.setObjectName("binaryPathEdit")
        self.binary_path_edit.editingFinished.connect(self._refresh_backend_cards)
        self.browse_binary_btn = QPushButton()
        self.browse_binary_btn.setObjectName("browseBinaryBtn")
        self.browse_binary_btn.clicked.connect(self._browse_binary_path)
        cfg_grid.addWidget(self.binary_lbl, 2, 0)
        cfg_grid.addWidget(self.binary_path_edit, 2, 1)
        cfg_grid.addWidget(self.browse_binary_btn, 2, 2)

        # Model combo (async discovery + (default) + manual entry fallback)
        self.model_lbl = QLabel()
        self.model_combo = QComboBox()
        self.model_combo.setObjectName("modelCombo")
        self.model_combo.setEditable(True)
        self.model_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.model_combo.editTextChanged.connect(self._on_model_text_changed)
        self.refresh_models_btn = QPushButton()
        self.refresh_models_btn.setObjectName("refreshModelsBtn")
        self.refresh_models_btn.clicked.connect(self.refresh_models_async)
        cfg_grid.addWidget(self.model_lbl, 3, 0)
        cfg_grid.addWidget(self.model_combo, 3, 1)
        cfg_grid.addWidget(self.refresh_models_btn, 3, 2)

        self.model_status_lbl = QLabel()
        self.model_status_lbl.setObjectName("muted")
        self.model_status_lbl.setWordWrap(True)
        cfg_grid.addWidget(self.model_status_lbl, 4, 1, 1, 2)

        # Test Connection (zero quota burn)
        self.test_conn_btn = QPushButton()
        self.test_conn_btn.setObjectName("testConnectionBtn")
        self.test_conn_btn.clicked.connect(self.test_connection_async)
        self.test_status_lbl = QLabel()
        self.test_status_lbl.setObjectName("muted")
        self.test_status_lbl.setWordWrap(True)
        cfg_grid.addWidget(self.test_conn_btn, 5, 0)
        cfg_grid.addWidget(self.test_status_lbl, 5, 1, 1, 2)

        cfg_grid.setColumnStretch(1, 1)
        cfg_lay.addLayout(cfg_grid)
        ai_lay.addWidget(cfg_card)

        # Full untruncated prompt editor card
        prompt_card, prompt_lay = make_section_card()
        self.prompt_heading_lbl = QLabel()
        self.prompt_heading_lbl.setObjectName("h2")
        self.prompt_note_lbl = QLabel()
        self.prompt_note_lbl.setObjectName("muted")
        self.prompt_note_lbl.setWordWrap(True)
        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setObjectName("aiPromptEdit")
        self.prompt_edit.setMinimumHeight(180)
        prompt_lay.addWidget(self.prompt_heading_lbl)
        prompt_lay.addWidget(self.prompt_note_lbl)
        prompt_lay.addWidget(self.prompt_edit)
        ai_lay.addWidget(prompt_card)

        root_lay.addWidget(self.ai_section)
        root_lay.addStretch()

        self._scroll = make_scroll_page(self._inner, object_name="pageInner")
        outer.addWidget(self._scroll)

        self.retranslate_ui(self._tr)
        self.refresh()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def active_backend(self) -> str:
        return self._active_backend

    def selected_model(self) -> str:
        text = self.model_combo.currentText().strip()
        if not text:
            return ""
        if self._active_backend != "api" and text == self._tr.tr("ag_model_default"):
            return ""
        return text

    def refresh(self) -> None:
        """Reload all controls from ``ctx.config`` and environment/keyring state."""
        cfg = self._ctx.config
        self._quota_warn_backend = None
        self.quota_warn_banner.setVisible(False)
        self._refresh_legacy_banner()
        self._refresh_version_badge(cfg.filter_version)

        # Mode selection (mutually exclusive)
        if cfg.filter_mode == "ai":
            self.mode_ai_radio.setChecked(True)
        else:
            self.mode_keywords_radio.setChecked(True)
        self._sync_mode_visibility()

        # Both mode editors stay populated so inactive value is always preserved
        self.keywords_edit.setPlainText(", ".join(cfg.filter_keywords))
        self.prompt_edit.setPlainText(cfg.filter_ai_prompt)

        # Global AI controls
        when_idx = self.when_combo.findData(cfg.classify_when)
        self.when_combo.blockSignals(True)
        self.when_combo.setCurrentIndex(max(0, when_idx))
        self.when_combo.blockSignals(False)
        self.batch_spin.setValue(int(cfg.ai_batch_size))
        self.timeout_spin.setValue(int(cfg.ai_timeout_seconds))

        # Backend fields
        self.base_url_edit.setText(cfg.ai_base_url or DEFAULT_API_BASE_URL)
        self.binary_path_edit.setText(cfg.ai_binary_path)
        self._active_backend = cfg.ai_backend if cfg.ai_backend in AI_BACKENDS else "api"

        self._refresh_key_status()
        self._sync_backend_fields()
        self._seed_model_combo(cfg.ai_model, discovered=[])
        self._refresh_backend_cards()
        self.refresh_models_async()

    def retranslate_ui(self, translator: Translator) -> None:
        self._tr = translator
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft
            if translator.is_rtl
            else Qt.LayoutDirection.LeftToRight
        )
        self.heading_lbl.setText(translator.tr("ag_heading"))
        self.save_btn.setText(translator.btn("ag_btn_save"))
        self.mode_heading_lbl.setText(translator.tr("ag_mode_heading"))
        self.mode_ai_radio.setText(translator.tr("ag_mode_ai"))
        self.mode_keywords_radio.setText(translator.tr("ag_mode_keywords"))

        self.kw_heading_lbl.setText(translator.tr("ag_kw_heading"))
        self.kw_note_lbl.setText(translator.tr("ag_kw_note"))
        self.keywords_edit.setPlaceholderText(translator.tr("ag_kw_placeholder"))

        self.when_combo.setItemText(0, translator.tr("ag_when_manual"))
        self.when_combo.setItemText(1, translator.tr("ag_when_on_fetch"))
        self.batch_lbl.setText(translator.tr("ag_batch_size"))
        self.timeout_lbl.setText(translator.tr("ag_timeout"))
        self.backends_heading_lbl.setText(translator.tr("ag_backends_heading"))

        self.base_url_lbl.setText(translator.tr("ag_field_base_url"))
        self.api_key_lbl.setText(translator.tr("ag_field_api_key"))
        self.set_key_btn.setText(translator.btn("ag_btn_set_key"))
        self.binary_lbl.setText(translator.tr("ag_field_binary"))
        self.binary_path_edit.setPlaceholderText(translator.tr("ag_binary_placeholder"))
        self.browse_binary_btn.setText(translator.btn("btn_browse"))
        self.model_lbl.setText(translator.tr("ag_field_model"))
        self.model_combo.lineEdit().setPlaceholderText(translator.tr("ag_model_placeholder"))
        self.refresh_models_btn.setText(translator.btn("ag_model_refresh"))
        self.test_conn_btn.setText(translator.btn("ag_btn_test"))

        self.prompt_heading_lbl.setText(translator.tr("ag_prompt_heading"))
        self.prompt_note_lbl.setText(translator.tr("ag_prompt_note"))
        self.prompt_edit.setPlaceholderText(translator.tr("ag_prompt_placeholder"))

        self._refresh_version_badge(self._ctx.config.filter_version)
        self._refresh_legacy_banner()
        self._refresh_key_status()
        self._refresh_backend_cards()
        if self._quota_warn_backend:
            self.quota_warn_label.setText(
                translator.tr("ag_quota_warn", backend=self._quota_warn_backend)
            )
        # Keep (default) label localized in model_combo if present
        if self._active_backend != "api" and self.model_combo.count() > 0:
            if self.model_combo.itemData(0) == "":
                was_default = self.model_combo.currentIndex() == 0
                self.model_combo.setItemText(0, translator.tr("ag_model_default"))
                if was_default:
                    self.model_combo.setCurrentIndex(0)

    def select_backend(self, backend: str, *, user_initiated: bool = True) -> None:
        if backend not in AI_BACKENDS:
            return
        previous_model = self.selected_model()
        self._active_backend = backend

        # Quota-burn protection when explicitly picking a CLI backend under on_fetch
        if (
            user_initiated
            and backend != "api"
            and self.when_combo.currentData() == "on_fetch"
        ):
            manual_idx = self.when_combo.findData("manual")
            self.when_combo.blockSignals(True)
            self.when_combo.setCurrentIndex(max(0, manual_idx))
            self.when_combo.blockSignals(False)
            self._quota_warn_backend = backend
            self.quota_warn_label.setText(
                self._tr.tr("ag_quota_warn", backend=backend)
            )
            self.quota_warn_banner.setVisible(True)
        elif backend == "api":
            self._quota_warn_backend = None
            self.quota_warn_banner.setVisible(False)

        self._sync_backend_fields()
        self._refresh_backend_cards()
        self.test_status_lbl.setText("")

        seed_model = previous_model if backend == self._ctx.config.ai_backend else ""
        self._seed_model_combo(seed_model, discovered=[])
        if user_initiated:
            self.refresh_models_async()

    def open_api_key_dialog(self) -> ApiKeyDialog:
        dlg = ApiKeyDialog(self._ctx, keyring_ops=self._keyring_ops, parent=self)
        dlg.keyChanged.connect(self._on_key_changed)
        dlg.exec()
        self._on_key_changed()
        return dlg

    def refresh_models_async(self) -> None:
        """Populate Model combo asynchronously via ai_picker helpers on WorkerRunner."""
        self._model_gen += 1
        gen = self._model_gen
        backend = self._active_backend
        base_url = self.base_url_edit.text().strip()
        binary_path = self.binary_path_edit.text().strip()
        binary = self._discovered_binaries.get(backend)
        timeout = float(self.timeout_spin.value())
        preferred = self.selected_model() or (
            self._ctx.config.ai_model if self._ctx.config.ai_backend == backend else ""
        )
        api_key = ""
        if backend == "api":
            api_key = self._safe_read_api_key()

        discover_fn = _get_op(
            self._picker_ops, "discover_models", discover_backend_models
        )
        self.model_status_lbl.setObjectName("muted")
        self.model_status_lbl.setText(self._tr.tr("ag_model_loading"))
        _repolish(self.model_status_lbl)

        def _work(_cancel, _emit) -> list[str]:
            return list(
                discover_fn(
                    backend,
                    base_url=base_url,
                    api_key=api_key,
                    binary_path=binary_path,
                    binary=binary,
                    timeout=min(timeout, MODEL_FETCH_TIMEOUT),
                )
            )

        def _on_result(models: list[str]) -> None:
            if gen != self._model_gen or backend != self._active_backend:
                return
            current_choice = self.selected_model() or preferred
            self._seed_model_combo(current_choice, discovered=models)
            if models:
                self.model_status_lbl.setText("")
            else:
                self.model_status_lbl.setObjectName("muted")
                self.model_status_lbl.setText(self._tr.tr("ag_model_fallback"))
                _repolish(self.model_status_lbl)

        def _on_error(_msg: str) -> None:
            if gen != self._model_gen or backend != self._active_backend:
                return
            self.model_status_lbl.setObjectName("muted")
            self.model_status_lbl.setText(self._tr.tr("ag_model_fallback"))
            _repolish(self.model_status_lbl)

        self._runner.start(
            _work,
            name=f"models-{backend}",
            on_result=_on_result,
            on_error=_on_error,
        )

    def test_connection_async(self) -> None:
        """Verify GET {base_url}/models (api) or --version probe (CLI) off-thread."""
        self._test_gen += 1
        gen = self._test_gen
        backend = self._active_backend
        base_url = self.base_url_edit.text().strip()
        binary_path = self.binary_path_edit.text().strip()
        timeout = float(self.timeout_spin.value())
        api_key = self._safe_read_api_key() if backend == "api" else ""
        resolve_fn = _get_op(
            self._picker_ops, "resolve_binary", resolve_backend_binary
        )
        test_fn = _get_op(
            self._picker_ops, "test_connection", _default_test_connection
        )

        self.test_conn_btn.setEnabled(False)
        self.test_status_lbl.setObjectName("muted")
        self.test_status_lbl.setText(self._tr.tr("ag_test_running"))
        _repolish(self.test_status_lbl)

        def _work(_cancel, _emit) -> dict[str, Any]:
            binary = None
            if backend != "api":
                binary = resolve_fn(backend, binary_path)
            return dict(
                test_fn(
                    backend,
                    base_url=base_url,
                    api_key=api_key,
                    binary_path=binary_path,
                    binary=binary,
                    timeout=timeout,
                )
            )

        def _on_result(result: dict[str, Any]) -> None:
            if gen != self._test_gen:
                return
            self.test_conn_btn.setEnabled(True)
            ok = bool(result.get("ok"))
            if backend == "api":
                url = str(result.get("url") or _models_url(base_url))
                if ok:
                    count = len(result.get("models") or [])
                    msg = self._tr.tr("ag_test_ok_api", url=ltri(url), count=count)
                    self.test_status_lbl.setObjectName("okText")
                else:
                    err = str(result.get("error") or "error")
                    msg = self._tr.tr("ag_test_fail_api", url=ltri(url), error=err)
                    self.test_status_lbl.setObjectName("dangerText")
            else:
                path = str(result.get("path") or "")
                if ok:
                    version = str(result.get("version") or "ok")
                    msg = self._tr.tr("ag_test_ok_cli", backend=backend, version=ltri(version))
                    self.test_status_lbl.setObjectName("okText")
                elif not path:
                    msg = self._tr.tr("ag_test_fail_cli_missing", backend=backend)
                    self.test_status_lbl.setObjectName("dangerText")
                else:
                    err = str(result.get("error") or "error")
                    msg = self._tr.tr("ag_test_fail_cli_probe",
                        backend=backend,
                        path=ltri(path),
                        error=err,
                    )
                    self.test_status_lbl.setObjectName("dangerText")
            self.test_status_lbl.setText(msg)
            _repolish(self.test_status_lbl)

        def _on_error(err: str) -> None:
            if gen != self._test_gen:
                return
            self.test_conn_btn.setEnabled(True)
            self.test_status_lbl.setObjectName("dangerText")
            self.test_status_lbl.setText(err)
            _repolish(self.test_status_lbl)

        self._runner.start(
            _work,
            name=f"test-{backend}",
            on_result=_on_result,
            on_error=_on_error,
        )

    def save(self) -> bool:
        """Persist settings atomically, bumping filter_version only on effective Filter change."""
        if self._ctx.read_only:
            self._show_feedback(self._tr.tr("ag_saved_readonly"), kind="warn")
            return False

        candidate = copy.deepcopy(self._ctx.config)
        old_version = candidate.filter_version
        old_fp = candidate.filter_fingerprint or candidate.current_filter_fingerprint()

        # Mutually exclusive mode; preserve both editors' stored values
        candidate.filter_mode = "ai" if self.mode_ai_radio.isChecked() else "keywords"
        candidate.filter_keywords = _parse_keywords(self.keywords_edit.toPlainText())
        candidate.filter_ai_prompt = self.prompt_edit.toPlainText().strip()

        candidate.classify_when = str(self.when_combo.currentData() or "manual")
        candidate.ai_batch_size = int(self.batch_spin.value())
        candidate.ai_timeout_seconds = int(self.timeout_spin.value())
        candidate.ai_backend = self._active_backend
        candidate.ai_base_url = self.base_url_edit.text().strip()
        candidate.ai_binary_path = self.binary_path_edit.text().strip()
        candidate.ai_model = self.selected_model()

        new_fp = candidate.current_filter_fingerprint()
        bumped = new_fp != old_fp
        if bumped:
            candidate.filter_version = old_version + 1
        candidate.filter_fingerprint = new_fp

        try:
            validate_config(candidate)
            save_config(self._ctx.paths, candidate)
        except ConfigError as exc:
            self._show_feedback(str(exc), kind="error")
            return False

        self._ctx.config = candidate
        self._refresh_version_badge(candidate.filter_version)
        self._refresh_backend_cards()

        if bumped:
            self._show_feedback(
                self._tr.tr("ag_saved_bumped", version=candidate.filter_version),
                kind="ok",
            )
        else:
            self._show_feedback(
                self._tr.tr("ag_saved_same_version", version=candidate.filter_version),
                kind="ok",
            )

        if self._on_saved is not None:
            self._on_saved()
        return True

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _safe_read_api_key(self) -> str:
        from ...secrets import get_api_key

        try:
            return get_api_key(self._ctx.paths, backend=self._keyring_ops)
        except ConfigError:
            return ""

    def _on_key_changed(self) -> None:
        self._refresh_key_status()
        self._refresh_legacy_banner()

    def _on_when_changed(self) -> None:
        if self.when_combo.currentData() == "on_fetch":
            self._quota_warn_backend = None
            self.quota_warn_banner.setVisible(False)

    def _on_model_text_changed(self, _text: str) -> None:
        if self._active_backend == "api":
            self._refresh_api_card_only()

    def _refresh_api_card_only(self) -> None:
        base_url = self.base_url_edit.text().strip()
        model_for_api = (
            self.selected_model()
            if self._active_backend == "api"
            else self._ctx.config.ai_model
        )
        configured = bool(base_url and (model_for_api or "").strip())
        avail_text = self._tr.tr("ag_status_configured" if configured else "ag_status_not_found",
        )
        iso_text, iso_variant = _isolation_info("api", self._tr)
        self.backend_cards["api"].set_info(
            title=self._tr.tr("ag_backend_api_label"),
            availability_text=avail_text,
            availability_variant="ok" if configured else "neutral",
            isolation_text=iso_text,
            isolation_variant=iso_variant,
        )

    def _sync_mode_visibility(self) -> None:
        is_ai = self.mode_ai_radio.isChecked()
        self.ai_section.setVisible(is_ai)
        self.keywords_section.setVisible(not is_ai)

    def _sync_backend_fields(self) -> None:
        is_api = self._active_backend == "api"
        self.base_url_lbl.setVisible(is_api)
        self.base_url_edit.setVisible(is_api)
        self.api_key_lbl.setVisible(is_api)
        self.key_status_lbl.setVisible(is_api)
        self.set_key_btn.setVisible(is_api)
        self.binary_lbl.setVisible(not is_api)
        self.binary_path_edit.setVisible(not is_api)
        self.browse_binary_btn.setVisible(not is_api)
        for name, card in self.backend_cards.items():
            card.set_active(name == self._active_backend)

    def _browse_binary_path(self) -> None:
        current = self.binary_path_edit.text().strip()
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            self._tr.tr("ag_binary_browse_title"),
            current,
        )
        if chosen:
            self.binary_path_edit.setText(chosen)
            self._refresh_backend_cards()
            self.refresh_models_async()

    def _seed_model_combo(self, current_model: str, *, discovered: list[str]) -> None:
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        seen: set[str] = set()
        if self._active_backend != "api":
            self.model_combo.addItem(self._tr.tr("ag_model_default"), "")
        for model_id in discovered:
            mid = model_id.strip()
            if mid and mid not in seen:
                self.model_combo.addItem(mid, mid)
                seen.add(mid)
        clean_current = (current_model or "").strip()
        if clean_current:
            idx = self.model_combo.findData(clean_current)
            if idx >= 0:
                self.model_combo.setCurrentIndex(idx)
            else:
                self.model_combo.addItem(clean_current, clean_current)
                self.model_combo.setCurrentIndex(self.model_combo.count() - 1)
        elif self._active_backend != "api":
            self.model_combo.setCurrentIndex(0)
        else:
            self.model_combo.setEditText("")
        self.model_combo.blockSignals(False)

    def _refresh_version_badge(self, version: int) -> None:
        badge_text = ltri(f"v{version}")
        while self._version_badge_lay.count():
            item = self._version_badge_lay.takeAt(0)
            if item and item.widget():
                w = item.widget()
                w.setParent(None)
                w.deleteLater()
        self.version_badge = make_badge(badge_text, "accent")
        self.version_badge.setToolTip(self._tr.tr("ag_filter_version", version=version))
        self._version_badge_lay.addWidget(self.version_badge)

    def _refresh_legacy_banner(self) -> None:
        warn = legacy_secrets_warning(self._ctx.paths)
        if warn:
            self.legacy_label.setText(
                f"{self._tr.tr('st_legacy_secrets_warn')}\n{self._ctx.paths.secrets}"
            )
            self.legacy_banner.setVisible(True)
        else:
            self.legacy_banner.setVisible(False)

    def _refresh_key_status(self) -> None:
        source, error = resolve_api_key_source(
            self._ctx.paths, keyring_ops=self._keyring_ops
        )
        if error:
            self.key_status_lbl.setObjectName("dangerText")
            self.key_status_lbl.setText(error)
        elif source == "environment":
            self.key_status_lbl.setObjectName("warnText")
            self.key_status_lbl.setText(self._tr.tr("ag_key_status_env"))
        elif source == "keyring":
            self.key_status_lbl.setObjectName("okText")
            self.key_status_lbl.setText(self._tr.tr("ag_key_status_keyring"))
        else:
            self.key_status_lbl.setObjectName("muted")
            self.key_status_lbl.setText(self._tr.tr("ag_key_status_missing"))
        _repolish(self.key_status_lbl)

    def _refresh_backend_cards(self) -> None:
        resolve_fn = _get_op(
            self._picker_ops, "resolve_binary", resolve_backend_binary
        )
        binary_path = self.binary_path_edit.text().strip()
        base_url = self.base_url_edit.text().strip()
        active_model = self.selected_model()

        for name, card in self.backend_cards.items():
            title = self._tr.tr("ag_backend_api_label") if name == "api" else name
            if name == "api":
                model_for_api = (
                    active_model
                    if self._active_backend == "api"
                    else self._ctx.config.ai_model
                )
                configured = bool(base_url and (model_for_api or "").strip())
                avail_text = self._tr.tr("ag_status_configured" if configured else "ag_status_not_found",
                )
                avail_variant = "ok" if configured else "neutral"
            else:
                try:
                    found = resolve_fn(name, binary_path)
                except OSError:
                    found = None
                self._discovered_binaries[name] = found
                if found is not None:
                    avail_text = self._tr.tr("ag_status_cli_ready")
                    avail_variant = "ok"
                else:
                    avail_text = self._tr.tr("ag_status_not_found")
                    avail_variant = "neutral"

            iso_text, iso_variant = _isolation_info(name, self._tr)
            card.set_info(
                title=title,
                availability_text=avail_text,
                availability_variant=avail_variant,
                isolation_text=iso_text,
                isolation_variant=iso_variant,
            )
            card.set_active(name == self._active_backend)

    def _show_feedback(self, message: str, *, kind: str) -> None:
        box_name = {"ok": "okBox", "warn": "warnBanner", "error": "dangerBox"}.get(
            kind, "subtleBox"
        )
        lbl_name = {"ok": "okText", "warn": "warnText", "error": "dangerText"}.get(
            kind, "muted"
        )
        self.feedback_banner.setObjectName(box_name)
        self.feedback_label.setObjectName(lbl_name)
        self.feedback_label.setText(message)
        self.feedback_banner.setVisible(True)
        _repolish(self.feedback_banner)
        _repolish(self.feedback_label)
