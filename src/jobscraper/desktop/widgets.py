"""Reusable PySide6 desktop widgets, custom frameless titlebar, and resize helper."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QMouseEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .i18n import Translator, escape_mnemonic


class FlowLayout(QLayout):
    """Responsive wrapping layout so pills/chips never force wide minimum widths."""

    def __init__(
        self,
        parent: QWidget | None = None,
        margin: int = 0,
        spacing: int = 6,
    ) -> None:
        super().__init__(parent)
        self._items: list[Any] = []
        self._spacing = spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):  # noqa: N802
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(
            margins.left() + margins.right(),
            margins.top() + margins.bottom(),
        )
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        x = rect.x()
        y = rect.y()
        line_h = 0
        right_edge = rect.right()
        for item in self._items:
            hint = item.sizeHint()
            w = hint.width()
            h = hint.height()
            if x + w > right_edge and line_h > 0:
                x = rect.x()
                y += line_h + self._spacing
                line_h = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += w + self._spacing
            line_h = max(line_h, h)
        return y + line_h - rect.y()


class MultiSelectDropdown(QWidget):
    """Searchable multi-select dropdown with checkboxes, removable chips, and optional custom values."""

    selectionChanged = Signal(list)

    def __init__(
        self,
        label: str,
        options: list[dict[str, str]],
        selected: list[str] | None = None,
        *,
        allow_custom: bool = False,
        placeholder: str | None = None,
        translator: Translator | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._label = label
        self._options: list[dict[str, str]] = [dict(o) for o in options]
        self._selected: list[str] = list(selected or [])
        self._allow_custom = bool(allow_custom)
        self._translator = translator or Translator("en")
        self._placeholder = placeholder or self._translator.tr("dropdown_placeholder")
        self._popup: QFrame | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.trigger = QPushButton()
        self.trigger.setObjectName("dropdownTrigger")
        self.trigger.clicked.connect(self.open_popup)
        layout.addWidget(self.trigger)

        self.chips_wrap = QWidget()
        self.chips_flow = FlowLayout(self.chips_wrap, margin=0, spacing=5)
        layout.addWidget(self.chips_wrap)
        self._refresh_display()

    @property
    def allow_custom(self) -> bool:
        return self._allow_custom

    def values(self) -> list[str]:
        return list(self._selected)

    def set_values(self, values: list[str]) -> None:
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in values:
            val = str(raw).strip()
            if not val or val in seen:
                continue
            if not self._allow_custom and not any(o["value"] == val for o in self._options):
                continue
            if self._allow_custom and not any(o["value"] == val for o in self._options):
                self._options.append({"value": val, "label": val})
            cleaned.append(val)
            seen.add(val)
        self._selected = cleaned
        self._refresh_display()
        self.selectionChanged.emit(self.values())

    def set_options(self, options: list[dict[str, str]]) -> None:
        self._options = [dict(o) for o in options]
        if not self._allow_custom:
            allowed = {o["value"] for o in self._options}
            self._selected = [v for v in self._selected if v in allowed]
        self._refresh_display()

    def clear(self) -> None:
        if not self._selected:
            return
        self._selected.clear()
        self._refresh_display()
        self.selectionChanged.emit([])

    def add_custom_value(self, value: str) -> bool:
        """Add a custom value when ``allow_custom`` is enabled; otherwise return False."""
        if not self._allow_custom:
            return False
        val = value.strip()
        if not val:
            return False
        if not any(o["value"] == val for o in self._options):
            self._options.append({"value": val, "label": val})
        if val not in self._selected:
            self._selected.append(val)
            self._refresh_display()
            self.selectionChanged.emit(self.values())
        return True

    def set_translator(self, translator: Translator, *, placeholder: str | None = None) -> None:
        self._translator = translator
        self._placeholder = placeholder or translator.tr("dropdown_placeholder")
        self._refresh_display()

    def _label_for(self, value: str) -> str:
        for opt in self._options:
            if opt["value"] == value:
                return opt["label"]
        return value

    def _refresh_display(self) -> None:
        while self.chips_flow.count():
            item = self.chips_flow.takeAt(0)
            if item and item.widget():
                w = item.widget()
                w.setParent(None)
                w.deleteLater()
        if not self._selected:
            self.trigger.setText(escape_mnemonic(f"{self._placeholder}  ▾"))
            self.chips_wrap.setVisible(False)
            return
        count = len(self._selected)
        preview = ", ".join(self._label_for(v) for v in self._selected[:3])
        if count > 3:
            preview += f" (+{count - 3})"
        self.trigger.setText(escape_mnemonic(f"{preview}  ▾"))
        self.chips_wrap.setVisible(True)
        for val in self._selected:
            chip = QPushButton(escape_mnemonic(f"{self._label_for(val)}  ×"))
            chip.setObjectName("chipBtn")
            chip.clicked.connect(lambda _=False, v=val: self._remove(v))
            self.chips_flow.addWidget(chip)

    def _remove(self, value: str) -> None:
        if value in self._selected:
            self._selected.remove(value)
            self._refresh_display()
            self.selectionChanged.emit(self.values())

    def _toggle(self, value: str, checked: bool) -> None:
        changed = False
        if checked and value not in self._selected:
            self._selected.append(value)
            changed = True
        elif not checked and value in self._selected:
            self._selected.remove(value)
            changed = True
        if changed:
            self._refresh_display()
            self.selectionChanged.emit(self.values())

    def open_popup(self) -> QFrame:
        tr = self._translator
        if self._popup is not None:
            self._popup.close()
        popup = QFrame(self, Qt.WindowType.Popup)
        popup.setObjectName("popupPanel")
        popup.setFixedWidth(max(300, self.trigger.width()))
        layout = QVBoxLayout(popup)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)

        search = QLineEdit()
        search.setObjectName("dropdownSearch")
        search.setPlaceholderText(tr.tr("dropdown_filter_ph", label=self._label.lower()))
        layout.addWidget(search)

        list_wrap = QWidget()
        list_lay = QVBoxLayout(list_wrap)
        list_lay.setContentsMargins(2, 2, 2, 2)
        list_lay.setSpacing(3)

        def rebuild_checks(flt: str = "") -> None:
            while list_lay.count():
                item = list_lay.takeAt(0)
                if item and item.widget():
                    w = item.widget()
                    w.setParent(None)
                    w.deleteLater()
            needle = flt.strip().casefold()
            shown = 0
            for opt in self._options:
                if (
                    needle
                    and needle not in opt["label"].casefold()
                    and needle not in opt["value"].casefold()
                ):
                    continue
                text = (
                    f"{opt['label']}  ({opt['value']})"
                    if opt["label"] != opt["value"]
                    else opt["label"]
                )
                cb = QCheckBox(text)
                cb.setChecked(opt["value"] in self._selected)
                cb.toggled.connect(lambda chk, v=opt["value"]: self._toggle(v, chk))
                list_lay.addWidget(cb)
                shown += 1
            if shown == 0:
                empty = QLabel(tr.tr("dropdown_no_matches"))
                empty.setObjectName("muted")
                list_lay.addWidget(empty)
            list_lay.addStretch()

        search.textChanged.connect(rebuild_checks)
        rebuild_checks()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(list_wrap)
        scroll.viewport().setAutoFillBackground(True)
        scroll.setFixedHeight(min(220, max(90, 30 * max(1, len(self._options)))))
        layout.addWidget(scroll)

        if self._allow_custom:
            add_row = QHBoxLayout()
            custom_in = QLineEdit()
            custom_in.setObjectName("customValueInput")
            custom_in.setPlaceholderText(tr.tr("dropdown_custom_ph"))
            add_btn = QPushButton(tr.btn("btn_add"))

            def _add_custom() -> None:
                if self.add_custom_value(custom_in.text()):
                    custom_in.clear()
                    rebuild_checks(search.text())

            add_btn.clicked.connect(_add_custom)
            custom_in.returnPressed.connect(_add_custom)
            add_row.addWidget(custom_in, stretch=1)
            add_row.addWidget(add_btn)
            layout.addLayout(add_row)

        footer = QHBoxLayout()
        clear_btn = QPushButton(tr.btn("btn_clear_all"))
        clear_btn.setObjectName("dropdownClearBtn")
        clear_btn.clicked.connect(
            lambda: (self.clear(), rebuild_checks(search.text()))
        )
        done_btn = QPushButton(tr.btn("btn_done"))
        done_btn.setObjectName("primaryBtn")
        done_btn.clicked.connect(popup.close)
        footer.addWidget(clear_btn)
        footer.addStretch()
        footer.addWidget(done_btn)
        layout.addLayout(footer)

        pos = self.trigger.mapToGlobal(QPoint(0, self.trigger.height() + 4))
        popup.move(pos)
        popup.show()
        self._popup = popup
        return popup


class CustomTitleBar(QFrame):
    """Integrated frameless titlebar replacing the native OS caption bar."""

    def __init__(
        self,
        window: QMainWindow,
        on_toggle_sidebar: Callable[[], None],
        *,
        translator: Translator | None = None,
    ) -> None:
        super().__init__(window)
        self._win = window
        self._translator = translator or Translator("en")
        self._icons: dict[str, str] = {}
        self._drag_origin: QPoint | None = None
        self.setObjectName("titlebar")
        self.setFixedHeight(36)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 0, 0, 0)
        layout.setSpacing(6)

        self.btn_menu = QToolButton()
        self.btn_menu.setObjectName("menuBtn")
        self.btn_menu.setText("☰")
        self.btn_menu.setFixedSize(32, 28)
        self.btn_menu.clicked.connect(on_toggle_sidebar)
        layout.addWidget(self.btn_menu)

        self.logo = QLabel("JS")
        self.logo.setObjectName("logoBadge")
        self.logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.logo.setFixedSize(20, 20)
        layout.addWidget(self.logo)

        self.title_lbl = QLabel(self._translator.tr("app_name"))
        self.title_lbl.setObjectName("titleLbl")
        layout.addWidget(self.title_lbl)

        layout.addStretch()

        self.btn_min = QPushButton("—")
        self.btn_min.setObjectName("winBtn")
        self.btn_min.clicked.connect(self._win.showMinimized)

        self.btn_max = QPushButton("□")
        self.btn_max.setObjectName("winBtn")
        self.btn_max.clicked.connect(self.toggle_maximize)

        self.btn_close = QPushButton("✕")
        self.btn_close.setObjectName("winCloseBtn")
        self.btn_close.clicked.connect(self._win.close)

        layout.addWidget(self.btn_min)
        layout.addWidget(self.btn_max)
        layout.addWidget(self.btn_close)
        self.retranslate(self._translator)

    def set_icons(self, icons: dict[str, str]) -> None:
        self._icons = dict(icons)
        if "menu" in icons:
            self.btn_menu.setText("")
            self.btn_menu.setIcon(QIcon(icons["menu"]))
        if "win_min" in icons:
            self.btn_min.setText("")
            self.btn_min.setIcon(QIcon(icons["win_min"]))
        if "win_close" in icons:
            self.btn_close.setText("")
            self.btn_close.setIcon(QIcon(icons["win_close"]))
        self.sync_max_icon()

    def set_title(self, title: str) -> None:
        self.title_lbl.setText(title)

    def retranslate(self, translator: Translator) -> None:
        self._translator = translator
        self.title_lbl.setText(translator.tr("app_name"))
        self.btn_menu.setToolTip(translator.tr("toggle_sidebar"))
        self.btn_min.setToolTip(translator.tr("win_minimize"))
        self.btn_close.setToolTip(translator.tr("win_close"))
        self.sync_max_icon()

    def sync_max_icon(self) -> None:
        maximized = self._win.isMaximized()
        if "win_restore" in self._icons and "win_max" in self._icons:
            self.btn_max.setText("")
            self.btn_max.setIcon(
                QIcon(self._icons["win_restore"] if maximized else self._icons["win_max"])
            )
        else:
            self.btn_max.setText("❐" if maximized else "□")
        self.btn_max.setToolTip(
            self._translator.tr("win_restore" if maximized else "win_maximize")
        )

    def toggle_maximize(self) -> None:
        if self._win.isMaximized():
            self._win.showNormal()
        else:
            self._win.showMaximized()
        self.sync_max_icon()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_maximize()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self._win.windowHandle()
            if handle is not None and hasattr(handle, "startSystemMove"):
                handle.startSystemMove()
                event.accept()
                return
            self._drag_origin = (
                event.globalPosition().toPoint() - self._win.frameGeometry().topLeft()
            )
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_origin is not None and event.buttons() & Qt.MouseButton.LeftButton:
            if not self._win.isMaximized():
                self._win.move(event.globalPosition().toPoint() - self._drag_origin)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._drag_origin = None
        super().mouseReleaseEvent(event)


class FramelessResizeHelper(QObject):
    """Edge and corner resize hit-testing for a frameless ``QMainWindow``."""

    def __init__(self, window: QMainWindow, margin: int = 6) -> None:
        super().__init__(window)
        self._win = window
        self._margin = margin
        self._active_edges = Qt.Edge(0)
        self._start_pos = QPoint()
        self._start_geom = QRect()
        window.setMouseTracking(True)
        window.installEventFilter(self)

    def hit_test_edges(self, pos: QPoint) -> Qt.Edge:
        if self._win.isMaximized() or self._win.isFullScreen():
            return Qt.Edge(0)
        w = self._win.width()
        h = self._win.height()
        m = self._margin
        edges = Qt.Edge(0)
        if pos.x() <= m:
            edges |= Qt.Edge.LeftEdge
        elif pos.x() >= w - m:
            edges |= Qt.Edge.RightEdge
        if pos.y() <= m:
            edges |= Qt.Edge.TopEdge
        elif pos.y() >= h - m:
            edges |= Qt.Edge.BottomEdge
        return edges

    @staticmethod
    def _cursor_for_edges(edges: Qt.Edge) -> Qt.CursorShape | None:
        left = bool(edges & Qt.Edge.LeftEdge)
        right = bool(edges & Qt.Edge.RightEdge)
        top = bool(edges & Qt.Edge.TopEdge)
        bottom = bool(edges & Qt.Edge.BottomEdge)
        if (left and top) or (right and bottom):
            return Qt.CursorShape.SizeFDiagCursor
        if (right and top) or (left and bottom):
            return Qt.CursorShape.SizeBDiagCursor
        if left or right:
            return Qt.CursorShape.SizeHorCursor
        if top or bottom:
            return Qt.CursorShape.SizeVerCursor
        return None

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if obj is not self._win:
            return False
        etype = event.type()
        if etype in (QEvent.Type.HoverMove, QEvent.Type.MouseMove):
            if self._active_edges:
                gpos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else QPoint()
                self._apply_manual_resize(gpos)
                return True
            if hasattr(event, "position"):
                pos = event.position().toPoint()
            elif hasattr(event, "pos"):
                pos = event.pos()
            else:
                return False
            edges = self.hit_test_edges(pos)
            cursor = self._cursor_for_edges(edges)
            if cursor is not None:
                self._win.setCursor(cursor)
            else:
                self._win.unsetCursor()
            return False
        if etype == QEvent.Type.MouseButtonPress and isinstance(event, QMouseEvent):
            if event.button() == Qt.MouseButton.LeftButton:
                edges = self.hit_test_edges(event.position().toPoint())
                if edges:
                    handle = self._win.windowHandle()
                    if handle is not None and hasattr(handle, "startSystemResize"):
                        handle.startSystemResize(edges)
                    else:
                        self._active_edges = edges
                        self._start_pos = event.globalPosition().toPoint()
                        self._start_geom = self._win.geometry()
                    return True
        elif etype == QEvent.Type.MouseButtonRelease:
            self._active_edges = Qt.Edge(0)
        return False

    def _apply_manual_resize(self, global_pos: QPoint) -> None:
        geom = QRect(self._start_geom)
        dx = global_pos.x() - self._start_pos.x()
        dy = global_pos.y() - self._start_pos.y()
        min_w = self._win.minimumWidth()
        min_h = self._win.minimumHeight()
        if self._active_edges & Qt.Edge.LeftEdge:
            geom.setLeft(min(geom.left() + dx, geom.right() - min_w + 1))
        if self._active_edges & Qt.Edge.RightEdge:
            geom.setRight(max(geom.right() + dx, geom.left() + min_w - 1))
        if self._active_edges & Qt.Edge.TopEdge:
            geom.setTop(min(geom.top() + dy, geom.bottom() - min_h + 1))
        if self._active_edges & Qt.Edge.BottomEdge:
            geom.setBottom(max(geom.bottom() + dy, geom.top() + min_h - 1))
        self._win.setGeometry(geom)


def make_scroll_page(
    inner: QWidget,
    *,
    object_name: str = "pageInner",
) -> QScrollArea:
    """Wrap a page widget in a frameless, auto-filled ``QScrollArea``."""
    inner.setObjectName(object_name)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidget(inner)
    scroll.viewport().setAutoFillBackground(True)
    return scroll


def make_section_card(title: str | None = None) -> tuple[QFrame, QVBoxLayout]:
    """Create a themed card container with an optional heading label."""
    frame = QFrame()
    frame.setObjectName("section")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(8)
    if title:
        heading = QLabel(title)
        heading.setObjectName("h2")
        heading.setWordWrap(True)
        layout.addWidget(heading)
    return frame, layout


def make_badge(text: str, variant: str = "muted") -> QLabel:
    """Create a compact pill label styled by root QSS (leaf widget only)."""
    lbl = QLabel(text)
    lbl.setObjectName("badge")
    lbl.setProperty("variant", variant)
    lbl.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Maximum)
    return lbl
