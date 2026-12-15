"""Read-only log console with filtering, search and pause support."""

from __future__ import annotations

import time
from collections import deque
from pathlib import Path
from typing import Deque, Iterable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.i18n import Translator

LEVELS = ("ALL", "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
LEVEL_ORDER = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}
LEVEL_COLORS = {
    "DEBUG": "#7b8794",
    "WARNING": "#b7791f",
    "ERROR": "#c53030",
    "CRITICAL": "#9b2c2c",
}
MAX_RECORDS = 5000
MAX_PAUSED = 2000
MAX_BLOCKS = 3000

Record = tuple[str, str, str, float]


class LogsPage(QWidget):
    """Display log records produced by logging_setup."""

    open_folder_requested = Signal()

    def __init__(
        self,
        translator: Translator,
        log_path: Path,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.tr = translator
        self._log_path = Path(log_path)
        self._records: Deque[Record] = deque(maxlen=MAX_RECORDS)
        self._paused_records: Deque[Record] = deque(maxlen=MAX_PAUSED)
        self._minimum_level = 10
        self._query = ""

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 12)
        outer.setSpacing(10)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.level_label = QLabel()
        toolbar.addWidget(self.level_label)
        self.level_combo = QComboBox()
        for name in LEVELS:
            self.level_combo.addItem(name, name)
        self.level_combo.setCurrentIndex(2)
        self.level_combo.currentIndexChanged.connect(self._on_level_changed)
        toolbar.addWidget(self.level_combo)

        self.search_edit = QLineEdit()
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumWidth(220)
        self.search_edit.textChanged.connect(self._on_search_changed)
        toolbar.addWidget(self.search_edit, 1)

        self.follow_check = QCheckBox()
        self.follow_check.setChecked(True)
        toolbar.addWidget(self.follow_check)

        self.pause_button = QPushButton()
        self.pause_button.setCheckable(True)
        self.pause_button.toggled.connect(self._on_pause_toggled)
        toolbar.addWidget(self.pause_button)

        self.clear_button = QPushButton()
        self.clear_button.clicked.connect(self.clear)
        toolbar.addWidget(self.clear_button)

        self.open_button = QPushButton()
        self.open_button.clicked.connect(self.open_folder_requested.emit)
        toolbar.addWidget(self.open_button)
        outer.addLayout(toolbar)

        self.summary_label = QLabel()
        self.summary_label.setObjectName("MutedLabel")
        self.summary_label.setWordWrap(True)
        outer.addWidget(self.summary_label)

        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(MAX_BLOCKS)
        self.console.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        font = QFont("JetBrains Mono")
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setPointSize(9)
        self.console.setFont(font)
        self.console.setPlaceholderText("")
        outer.addWidget(self.console, 1)

        self.retranslate()

    # ------------------------------------------------------------------ input
    def append_log(
        self, level: str, logger_name: str, message: str, created: float
    ) -> None:
        try:
            timestamp = float(created or time.time())
        except (TypeError, ValueError):
            timestamp = time.time()
        record = (
            str(level or "INFO").upper(),
            str(logger_name or ""),
            str(message or ""),
            timestamp,
        )
        self._records.append(record)
        if self.pause_button.isChecked():
            self._paused_records.append(record)
            self._update_summary()
            return
        if self._matches(record):
            self._append_record(record)
        self._update_summary()

    def append_many(self, records: Iterable[Record]) -> None:
        for record in records:
            self.append_log(*record)

    def set_log_path(self, log_path: Path) -> None:
        self._log_path = Path(log_path)
        self._update_summary()

    def clear(self) -> None:
        self._records.clear()
        self._paused_records.clear()
        self.console.clear()
        self._update_summary()

    # --------------------------------------------------------------- filters
    def _on_level_changed(self, _index: int) -> None:
        value = str(self.level_combo.currentData() or "ALL")
        self._minimum_level = 0 if value == "ALL" else LEVEL_ORDER.get(value, 10)
        self._rebuild_view()

    def _on_search_changed(self, text: str) -> None:
        self._query = text.strip().lower()
        self._rebuild_view()

    def _on_pause_toggled(self, paused: bool) -> None:
        self.pause_button.setText(
            self.tr("logs.resume") if paused else self.tr("logs.pause")
        )
        if paused:
            self.console.appendPlainText(self.tr("logs.paused_marker"))
            self._scroll_to_end()
            return
        pending = list(self._paused_records)
        self._paused_records.clear()
        for record in pending:
            if self._matches(record):
                self._append_record(record)
        self._update_summary()

    def _matches(self, record: Record) -> bool:
        level, logger_name, message, _created = record
        if LEVEL_ORDER.get(level, 20) < self._minimum_level:
            return False
        if self._query:
            haystack = f"{logger_name} {message}".lower()
            if self._query not in haystack:
                return False
        return True

    def _rebuild_view(self) -> None:
        self.console.clear()
        for record in list(self._records)[-MAX_BLOCKS:]:
            if self._matches(record):
                self._append_record(record, force=True)
        self._update_summary()

    # --------------------------------------------------------------- display
    def _append_record(self, record: Record, force: bool = False) -> None:
        level, logger_name, message, created = record
        follow = force or self.follow_check.isChecked() or self._at_bottom()
        text = self._format_record(record)
        cursor = self.console.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if self.console.document().characterCount() > 1:
            cursor.insertBlock()
        fmt = QTextCharFormat()
        color = LEVEL_COLORS.get(level)
        if color:
            fmt.setForeground(QColor(color))
        else:
            fmt.setForeground(QApplication.palette().text().color())
        if level in ("ERROR", "CRITICAL"):
            fmt.setFontWeight(QFont.Weight.Bold)
        cursor.insertText(text, fmt)
        if follow:
            self._scroll_to_end()

    def _format_record(self, record: Record) -> str:
        level, logger_name, message, created = record
        stamp = time.strftime("%H:%M:%S", time.localtime(created))
        return f"{stamp}  {level:<8}  {logger_name:<28}  {message}"

    def _at_bottom(self) -> bool:
        bar = self.console.verticalScrollBar()
        return bar.value() >= bar.maximum() - 2

    def _scroll_to_end(self) -> None:
        bar = self.console.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _update_summary(self) -> None:
        visible = sum(1 for record in self._records if self._matches(record))
        text = self.tr(
            "logs.summary",
            visible=visible,
            total=len(self._records),
            path=str(self._log_path),
        )
        if self.pause_button.isChecked():
            text = f"{text}  —  {self.tr('logs.paused')}"
        self.summary_label.setText(text)

    # ------------------------------------------------------------- lifecycle
    def retranslate(self) -> None:
        self.level_label.setText(self.tr("logs.level"))
        self.search_edit.setPlaceholderText(self.tr("placeholder.log_search"))
        self.follow_check.setText(self.tr("logs.follow"))
        self.pause_button.setText(
            self.tr("logs.resume")
            if self.pause_button.isChecked()
            else self.tr("logs.pause")
        )
        self.clear_button.setText(self.tr("action.clear"))
        self.open_button.setText(self.tr("action.open_logs"))
        self._update_summary()
