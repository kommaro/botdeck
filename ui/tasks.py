"""Background introspection tasks.

describe_bot_file() launches a short-lived Python subprocess. Running it in a
QThreadPool keeps the GUI responsive while a bot module is imported.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from core.introspection import describe_bot_file

LOGGER = logging.getLogger(__name__)


class _TaskSignals(QObject):
    finished = Signal(str, object)
    failed = Signal(str, str)


class _IntrospectionTask(QRunnable):
    def __init__(
        self,
        bot_id: str,
        file_path: Path,
        base_dir: Path,
        timeout: float,
        signals: _TaskSignals,
    ) -> None:
        super().__init__()
        self.bot_id = bot_id
        self.file_path = file_path
        self.base_dir = base_dir
        self.timeout = timeout
        self.signals = signals

    def run(self) -> None:
        try:
            description = describe_bot_file(
                self.file_path, self.base_dir, timeout=self.timeout
            )
        except Exception as exc:
            LOGGER.warning("Could not inspect %s: %s", self.file_path, exc)
            self.signals.failed.emit(self.bot_id, str(exc))
            return
        self.signals.finished.emit(self.bot_id, description)


class IntrospectionService(QObject):
    description_ready = Signal(str, object)
    description_failed = Signal(str, str)

    def __init__(self, parent: QObject | None = None, max_threads: int = 3) -> None:
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max(1, max_threads))
        self._pending: set[str] = set()

    def request(
        self, bot_id: str, file_path: Path, base_dir: Path, timeout: float = 10.0
    ) -> None:
        if bot_id in self._pending:
            return
        self._pending.add(bot_id)
        signals = _TaskSignals()
        signals.finished.connect(self._on_finished)
        signals.failed.connect(self._on_failed)
        task = _IntrospectionTask(
            bot_id, file_path, base_dir, timeout, signals
        )
        task.setAutoDelete(True)
        self._pool.start(task)

    def _on_finished(self, bot_id: str, description: object) -> None:
        self._pending.discard(bot_id)
        self.description_ready.emit(bot_id, description)

    def _on_failed(self, bot_id: str, error: str) -> None:
        self._pending.discard(bot_id)
        self.description_failed.emit(bot_id, error)

    def shutdown(self) -> None:
        self._pool.clear()
        self._pool.waitForDone(3000)
