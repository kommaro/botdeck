"""System tray integration."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QSystemTrayIcon, QWidget

from core.i18n import Translator
from ui.theme import make_app_icon


class TrayIcon(QSystemTrayIcon):
    """Minimal tray controller for a single-window desktop app."""

    show_requested = Signal()
    start_all_requested = Signal()
    stop_all_requested = Signal()
    quit_requested = Signal()

    def __init__(self, translator: Translator, parent: QWidget | None = None) -> None:
        super().__init__(make_app_icon(64), parent)
        self.tr = translator
        self.setToolTip("BotDeck")
        self.menu = QMenu()
        self.show_action = QAction(self.menu)
        self.show_action.triggered.connect(self.show_requested.emit)
        self.menu.addAction(self.show_action)
        self.menu.addSeparator()
        self.start_action = QAction(self.menu)
        self.start_action.triggered.connect(self.start_all_requested.emit)
        self.menu.addAction(self.start_action)
        self.stop_action = QAction(self.menu)
        self.stop_action.triggered.connect(self.stop_all_requested.emit)
        self.menu.addAction(self.stop_action)
        self.menu.addSeparator()
        self.quit_action = QAction(self.menu)
        self.quit_action.triggered.connect(self.quit_requested.emit)
        self.menu.addAction(self.quit_action)
        self.setContextMenu(self.menu)
        self.activated.connect(self._on_activated)
        self.retranslate()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_requested.emit()

    def retranslate(self) -> None:
        self.show_action.setText(self.tr("tray.show"))
        self.start_action.setText(self.tr("tray.start_all"))
        self.stop_action.setText(self.tr("tray.stop_all"))
        self.quit_action.setText(self.tr("tray.quit"))

    def update_status(self, running: int, total: int) -> None:
        self.setToolTip(
            self.tr("tray.tooltip", running=running, total=total)
        )
        self.start_action.setEnabled(total > 0)
        self.stop_action.setEnabled(running > 0)

    def notify(self, title: str, message: str) -> None:
        if QSystemTrayIcon.supportsMessages():
            self.showMessage(
                title,
                message,
                QSystemTrayIcon.MessageIcon.Information,
                5000,
            )
