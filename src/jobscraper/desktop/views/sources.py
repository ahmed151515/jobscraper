"""Sources & Schedule tab container hosting WhatsApp, Wuzzuf, and OS Schedule."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTabWidget, QVBoxLayout, QWidget

from ...scheduler import ScheduleStatus
from ..i18n import Translator
from ..workers import WorkerRunner
from .schedule import ScheduleView
from .sources_whatsapp import WhatsAppSourcesView
from .sources_wuzzuf import WuzzufSourcesView

if TYPE_CHECKING:
    from ..app import AppContext

SOURCES_TABS: tuple[str, ...] = ("whatsapp", "wuzzuf", "schedule")
_TAB_I18N: dict[str, str] = {
    "whatsapp": "tab_whatsapp",
    "wuzzuf": "tab_wuzzuf",
    "schedule": "tab_schedule",
}


class SourcesScheduleView(QWidget):
    """Tabbed container for WhatsApp Channels, Wuzzuf, and OS Schedule views."""

    def __init__(
        self,
        ctx: AppContext,
        *,
        runner: WorkerRunner | None = None,
        session_factory: Any = None,
        scheduler_ops: Any = None,
        on_changed: Callable[[], None] | None = None,
        on_status_changed: Callable[[ScheduleStatus], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._translator: Translator = ctx.translator

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("sourcesTabs")
        lay.addWidget(self.tabs)

        self.whatsapp_view = WhatsAppSourcesView(
            ctx,
            runner=runner,
            session_factory=session_factory,
            on_changed=on_changed,
            parent=self.tabs,
        )
        self.wuzzuf_view = WuzzufSourcesView(
            ctx,
            on_changed=on_changed,
            parent=self.tabs,
        )
        self.schedule_view = ScheduleView(
            ctx,
            runner=runner,
            scheduler_ops=scheduler_ops,
            on_status_changed=on_status_changed,
            parent=self.tabs,
        )

        self._tab_widgets: dict[str, QWidget] = {
            "whatsapp": self.whatsapp_view,
            "wuzzuf": self.wuzzuf_view,
            "schedule": self.schedule_view,
        }
        for key in SOURCES_TABS:
            self.tabs.addTab(self._tab_widgets[key], "")

        self.retranslate_ui(self._translator)

    def current_tab(self) -> str:
        widget = self.tabs.currentWidget()
        for key, candidate in self._tab_widgets.items():
            if widget is candidate:
                return key
        return "whatsapp"

    def show_tab(self, key: str) -> None:
        """Switch active tab to ``"whatsapp"``, ``"wuzzuf"``, or ``"schedule"``."""
        if key not in self._tab_widgets:
            raise ValueError(f"unknown sources tab {key!r}; expected {SOURCES_TABS}")
        self.tabs.setCurrentWidget(self._tab_widgets[key])

    def refresh(self) -> None:
        """Refresh all three child views."""
        self.whatsapp_view.refresh()
        self.wuzzuf_view.refresh()
        self.schedule_view.refresh()

    def set_locks(self, locks: dict[str, bool]) -> None:
        """Propagate active FileLock state to child views that observe locks."""
        self.whatsapp_view.set_locks(locks)

    def retranslate_ui(self, translator: Translator) -> None:
        """Update tab titles, layout direction, and all child views."""
        self._translator = translator
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft
            if translator.is_rtl
            else Qt.LayoutDirection.LeftToRight
        )
        for idx, key in enumerate(SOURCES_TABS):
            self.tabs.setTabText(idx, translator.btn(_TAB_I18N[key]))
        self.whatsapp_view.retranslate_ui(translator)
        self.wuzzuf_view.retranslate_ui(translator)
        self.schedule_view.retranslate_ui(translator)
