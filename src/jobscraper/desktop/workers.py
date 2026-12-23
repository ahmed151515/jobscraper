"""Background QThread worker runner with safe UI signals and cancellation."""

from __future__ import annotations

import threading
from typing import Any, Callable

from PySide6.QtCore import QObject, QThread, Signal

EventCallback = Callable[[dict[str, Any]], None]
WorkerCallable = Callable[[threading.Event, EventCallback], Any]


class WorkerSignals(QObject):
    """Signals emitted safely from a worker thread onto the Qt UI thread."""

    event = Signal(object)
    result = Signal(object)
    error = Signal(str)
    cancelled = Signal()
    finished = Signal()


class WorkerTask(QThread):
    """Single background task carrying a ``threading.Event`` for cooperative cancel."""

    def __init__(
        self,
        fn: WorkerCallable,
        *,
        name: str = "worker",
        parent: QObject | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName(name)
        self._fn = fn
        self.cancel_event = cancel_event or threading.Event()
        self.signals = WorkerSignals()

    def cancel(self) -> None:
        self.cancel_event.set()

    def _emit_event(self, payload: dict[str, Any]) -> None:
        self.signals.event.emit(payload)

    def run(self) -> None:
        try:
            value = self._fn(self.cancel_event, self._emit_event)
        except Exception as exc:  # pragma: no cover - surfaced to UI
            self.signals.error.emit(str(exc))
        else:
            if self.cancel_event.is_set():
                self.signals.cancelled.emit()
            self.signals.result.emit(value)
        finally:
            self.signals.finished.emit()


class WorkerRunner(QObject):
    """Tracks active ``WorkerTask`` instances and shuts them down cleanly on exit."""

    runningChanged = Signal(bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._tasks: list[WorkerTask] = []

    def is_running(self) -> bool:
        return any(task.isRunning() for task in self._tasks)

    def start(
        self,
        fn: WorkerCallable,
        *,
        name: str = "worker",
        cancel_event: threading.Event | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        on_result: Callable[[Any], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        on_cancelled: Callable[[], None] | None = None,
        on_finished: Callable[[], None] | None = None,
    ) -> WorkerTask:
        task = WorkerTask(fn, name=name, parent=self, cancel_event=cancel_event)
        if on_event is not None:
            task.signals.event.connect(on_event)
        if on_result is not None:
            task.signals.result.connect(on_result)
        if on_error is not None:
            task.signals.error.connect(on_error)
        if on_cancelled is not None:
            task.signals.cancelled.connect(on_cancelled)

        def _cleanup() -> None:
            if task in self._tasks:
                self._tasks.remove(task)
            self.runningChanged.emit(self.is_running())
            if on_finished is not None:
                on_finished()
            task.deleteLater()

        task.signals.finished.connect(_cleanup)
        self._tasks.append(task)
        self.runningChanged.emit(True)
        task.start()
        return task

    def cancel_all(self) -> None:
        for task in list(self._tasks):
            task.cancel()

    def shutdown(self, timeout_ms: int = 3000) -> None:
        """Signal cooperative cancellation and wait for running workers to exit."""
        self.cancel_all()
        for task in list(self._tasks):
            if task.isRunning():
                task.wait(timeout_ms)
        self._tasks.clear()
        self.runningChanged.emit(False)
