"""Qt bridge that receives formatted records from the logging handlers."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class LogBridge(QObject):
    record = Signal(str, str, str, float)

    def publish(self, level: str, logger: str, message: str, created: float) -> None:
        self.record.emit(level, logger, message, created)
