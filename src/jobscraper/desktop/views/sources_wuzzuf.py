"""Wuzzuf Source configuration & dynamic structured pre-filters view."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...config import (
    MAX_WUZZUF_MAX_NEW_PER_RUN,
    MAX_WUZZUF_PAGE_SIZE,
    MIN_WUZZUF_MAX_NEW_PER_RUN,
    MIN_WUZZUF_PAGE_SIZE,
    ConfigError,
    save_config,
    wuzzuf_filter_options,
)
from ...wuzzuf import MAX_PAGES
from ..i18n import Translator, ltri
from ..widgets import MultiSelectDropdown, make_scroll_page, make_section_card

if TYPE_CHECKING:
    from ..app import AppContext

_FIELD_I18N: dict[str, str] = {
    "countries": "wz_field_countries",
    "cities": "wz_field_cities",
    "work_modes": "wz_field_work_modes",
    "career_levels": "wz_field_career_levels",
    "work_types": "wz_field_work_types",
    "work_roles": "wz_field_work_roles",
    "max_experience_years": "wz_field_max_exp",
}


class WuzzufSourcesView(QWidget):
    """Wuzzuf Source settings with all 7 pre-filters driven by ``wuzzuf_filter_options()``."""

    def __init__(
        self,
        ctx: AppContext,
        *,
        on_changed: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._tr: Translator = ctx.translator
        self._on_changed = on_changed

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.inner = QWidget()
        lay = QVBoxLayout(self.inner)
        lay.setContentsMargins(16, 14, 16, 16)
        lay.setSpacing(12)

        # Header row
        header = QHBoxLayout()
        header.setSpacing(8)
        self.heading_lbl = QLabel()
        self.heading_lbl.setObjectName("h1")
        self.rescan_btn = QPushButton()
        self.rescan_btn.clicked.connect(self.confirm_rescan)
        self.save_btn = QPushButton()
        self.save_btn.setObjectName("primaryBtn")
        self.save_btn.clicked.connect(self.save)
        header.addWidget(self.heading_lbl, stretch=1)
        header.addWidget(self.rescan_btn)
        header.addWidget(self.save_btn)
        lay.addLayout(header)

        self.status_lbl = QLabel()
        self.status_lbl.setObjectName("muted")
        self.status_lbl.setWordWrap(True)
        lay.addWidget(self.status_lbl)

        # Collection Limits card
        self.limits_card, limits_lay = make_section_card()
        self.limits_heading_lbl = QLabel()
        self.limits_heading_lbl.setObjectName("h2")
        limits_lay.addWidget(self.limits_heading_lbl)

        self.enabled_cb = QCheckBox()
        limits_lay.addWidget(self.enabled_cb)

        limits_form = QFormLayout()
        limits_form.setSpacing(8)
        self.max_new_lbl = QLabel()
        self.max_new_spin = QSpinBox()
        self.max_new_spin.setRange(MIN_WUZZUF_MAX_NEW_PER_RUN, MAX_WUZZUF_MAX_NEW_PER_RUN)

        self.page_size_lbl = QLabel()
        self.page_size_spin = QSpinBox()
        self.page_size_spin.setRange(MIN_WUZZUF_PAGE_SIZE, MAX_WUZZUF_PAGE_SIZE)

        self.delay_lbl = QLabel()
        self.delay_spin = QDoubleSpinBox()
        self.delay_spin.setRange(0.0, 60.0)
        self.delay_spin.setDecimals(2)
        self.delay_spin.setSingleStep(0.25)

        limits_form.addRow(self.max_new_lbl, self.max_new_spin)
        limits_form.addRow(self.page_size_lbl, self.page_size_spin)
        limits_form.addRow(self.delay_lbl, self.delay_spin)
        limits_lay.addLayout(limits_form)
        lay.addWidget(self.limits_card)

        # Dynamic Pre-Filters card
        self.prefilters_card, pf_lay = make_section_card()
        self.prefilters_heading_lbl = QLabel()
        self.prefilters_heading_lbl.setObjectName("h2")
        self.prefilters_note_lbl = QLabel()
        self.prefilters_note_lbl.setObjectName("muted")
        self.prefilters_note_lbl.setWordWrap(True)
        pf_lay.addWidget(self.prefilters_heading_lbl)
        pf_lay.addWidget(self.prefilters_note_lbl)

        self.prefilters_form = QFormLayout()
        self.prefilters_form.setSpacing(10)
        pf_lay.addLayout(self.prefilters_form)

        self._field_labels: dict[str, QLabel] = {}
        self.dropdowns: dict[str, MultiSelectDropdown] = {}
        self.max_exp_no_limit_cb = QCheckBox()
        self.max_exp_spin = QSpinBox()
        self.max_exp_spin.setRange(0, 50)
        self.max_exp_no_limit_cb.toggled.connect(self._on_no_limit_toggled)

        self._build_prefilter_controls()
        lay.addWidget(self.prefilters_card)
        lay.addStretch()

        self.scroll = make_scroll_page(self.inner)
        outer.addWidget(self.scroll)

        self.retranslate_ui(self._tr)
        self.refresh()

    # ------------------------------------------------------------------
    # Dynamic filter builders
    # ------------------------------------------------------------------

    def _observed_options(self) -> dict[str, dict[str, Any]]:
        observed = self._ctx.db.observed_source_values("wuzzuf")
        return wuzzuf_filter_options(observed=observed)

    def _field_display_label(self, field_name: str, fallback: str) -> str:
        key = _FIELD_I18N.get(field_name)
        if key:
            return self._tr.tr(key)
        return fallback

    def _build_prefilter_controls(self) -> None:
        meta_map = self._observed_options()
        for field_name, meta in meta_map.items():
            label_text = self._field_display_label(field_name, str(meta.get("label") or field_name))
            lbl = QLabel(label_text)
            self._field_labels[field_name] = lbl
            if meta.get("type") == "multi_select":
                dropdown = MultiSelectDropdown(
                    label_text,
                    list(meta.get("options") or []),
                    [],
                    allow_custom=bool(meta.get("allow_custom", False)),
                    translator=self._tr,
                )
                self.dropdowns[field_name] = dropdown
                self.prefilters_form.addRow(lbl, dropdown)
            elif meta.get("type") == "integer":
                min_val = int(meta.get("min", 0))
                self.max_exp_spin.setRange(min_val, 50)
                exp_row = QHBoxLayout()
                exp_row.setSpacing(10)
                exp_row.addWidget(self.max_exp_no_limit_cb)
                exp_row.addWidget(self.max_exp_spin)
                exp_row.addStretch()
                exp_wrap = QWidget()
                exp_wrap.setLayout(exp_row)
                self.prefilters_form.addRow(lbl, exp_wrap)

    def _on_no_limit_toggled(self, checked: bool) -> None:
        self.max_exp_spin.setEnabled(not checked)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def refresh(self) -> None:
        """Reload observed option lists and populate controls from ``ctx.config.wuzzuf``."""
        cfg = self._ctx.config.wuzzuf
        meta_map = self._observed_options()

        self.enabled_cb.setChecked(bool(cfg.enabled))
        self.max_new_spin.setValue(int(cfg.max_new_per_run))
        self.page_size_spin.setValue(int(cfg.page_size))
        self.delay_spin.setValue(float(cfg.request_delay_seconds))

        for field_name, dropdown in self.dropdowns.items():
            meta = meta_map.get(field_name)
            if meta is not None:
                dropdown.set_options(list(meta.get("options") or []))
            raw_vals = getattr(cfg, field_name, [])
            dropdown.set_values(list(raw_vals))

        if cfg.max_experience_years is None:
            self.max_exp_no_limit_cb.setChecked(True)
            self.max_exp_spin.setValue(0)
            self.max_exp_spin.setEnabled(False)
        else:
            self.max_exp_no_limit_cb.setChecked(False)
            self.max_exp_spin.setValue(int(cfg.max_experience_years))
            self.max_exp_spin.setEnabled(True)

        ro = self._ctx.read_only
        self.save_btn.setEnabled(not ro)
        self.rescan_btn.setEnabled(not ro)
        if ro:
            self.status_lbl.setText(self._tr.tr("wz_read_only"))

    def save(self) -> bool:
        """Validate and atomically save Wuzzuf settings without losing unrelated config keys."""
        if self._ctx.read_only:
            return False

        cfg = self._ctx.config.wuzzuf
        snapshot = (
            cfg.enabled,
            cfg.max_new_per_run,
            cfg.page_size,
            cfg.request_delay_seconds,
            list(cfg.countries),
            list(cfg.cities),
            list(cfg.work_modes),
            list(cfg.career_levels),
            list(cfg.work_types),
            list(cfg.work_roles),
            cfg.max_experience_years,
        )

        cfg.enabled = self.enabled_cb.isChecked()
        cfg.max_new_per_run = int(self.max_new_spin.value())
        cfg.page_size = int(self.page_size_spin.value())
        cfg.request_delay_seconds = float(self.delay_spin.value())
        for field_name, dropdown in self.dropdowns.items():
            setattr(cfg, field_name, dropdown.values())
        cfg.max_experience_years = (
            None
            if self.max_exp_no_limit_cb.isChecked()
            else int(self.max_exp_spin.value())
        )

        try:
            save_config(self._ctx.paths, self._ctx.config)
        except (ConfigError, OSError) as exc:
            (
                cfg.enabled,
                cfg.max_new_per_run,
                cfg.page_size,
                cfg.request_delay_seconds,
                cfg.countries,
                cfg.cities,
                cfg.work_modes,
                cfg.career_levels,
                cfg.work_types,
                cfg.work_roles,
                cfg.max_experience_years,
            ) = snapshot
            self._set_status(
                self._tr.tr("wz_save_error", error=str(exc)),
                object_name="dangerText",
            )
            return False

        self._set_status(self._tr.tr("wz_saved"), object_name="okText")
        if self._on_changed is not None:
            self._on_changed()
        return True

    def confirm_rescan(self) -> bool:
        """Ask for confirmation explaining cursor reset cap and clear Wuzzuf's cursor."""
        if self._ctx.read_only:
            return False
        page_size = int(self.page_size_spin.value())
        cap = MAX_PAGES * page_size
        body = (
            f"{self._tr.tr('wz_rescan_confirm_body')}\n\n"
            + self._tr.tr(
                "wz_rescan_cap_note",
                max_pages=ltri(str(MAX_PAGES)),
                page_size=ltri(str(page_size)),
                cap=ltri(str(cap)),
            )
        )
        answer = QMessageBox.question(
            self,
            self._tr.tr("wz_rescan_confirm_title"),
            body,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False

        cleared = self._ctx.db.reset_source_cursor("wuzzuf")
        if cleared:
            self._set_status(self._tr.tr("wz_rescan_done"), object_name="okText")
        else:
            self._set_status(self._tr.tr("wz_rescan_no_cursor"), object_name="muted")
        if self._on_changed is not None:
            self._on_changed()
        return True

    def retranslate_ui(self, translator: Translator) -> None:
        self._tr = translator
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft
            if translator.is_rtl
            else Qt.LayoutDirection.LeftToRight
        )
        self.heading_lbl.setText(translator.tr("wz_heading"))
        self.rescan_btn.setText(translator.btn("wz_btn_rescan"))
        self.save_btn.setText(translator.btn("wz_btn_save"))
        self.limits_heading_lbl.setText(translator.tr("wz_limits_heading"))
        self.enabled_cb.setText(translator.tr("wz_enable"))
        self.max_new_lbl.setText(translator.tr("wz_max_new"))
        self.page_size_lbl.setText(translator.tr("wz_page_size"))
        self.delay_lbl.setText(translator.tr("wz_delay"))
        self.prefilters_heading_lbl.setText(translator.tr("wz_prefilters_heading"))
        self.prefilters_note_lbl.setText(translator.tr("wz_prefilters_note"))
        self.max_exp_no_limit_cb.setText(translator.tr("wz_no_limit"))

        for field_name, lbl in self._field_labels.items():
            lbl.setText(self._field_display_label(field_name, field_name))
        for field_name, dropdown in self.dropdowns.items():
            dropdown.set_translator(translator)

    def _set_status(self, text: str, *, object_name: str = "muted") -> None:
        self.status_lbl.setObjectName(object_name)
        self.status_lbl.setText(text)
        style = self.status_lbl.style()
        if style is not None:
            style.unpolish(self.status_lbl)
            style.polish(self.status_lbl)
