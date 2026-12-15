"""A single bot card shown on the Bots tab."""

from __future__ import annotations

from typing import Any, Mapping

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.i18n import Translator

ACTIVE_STATUSES = {"starting", "running", "stopping", "restarting"}


class BotCard(QFrame):
    start_requested = Signal(str)
    stop_requested = Signal(str)
    restart_requested = Signal(str)
    delete_requested = Signal(str)
    pin_requested = Signal(str, bool)
    autostart_requested = Signal(str, bool)
    edit_requested = Signal(str)
    logs_requested = Signal(str)
    commands_requested = Signal(str)

    def __init__(
        self,
        bot: Mapping[str, Any],
        translator: Translator,
        status: str = "stopped",
        detail: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.bot = dict(bot)
        self.tr = translator
        self._status = status or "stopped"
        self._detail = detail
        self.setObjectName("BotCard")
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._open_context_menu)
        self.setToolTip(str(self.bot.get("file") or ""))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(10)
        self.platform_label = QLabel()
        self.platform_label.setObjectName("PlatformBadge")
        self.platform_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(self.platform_label)

        self.name_label = QLabel()
        self.name_label.setObjectName("BotName")
        self.name_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        top.addWidget(self.name_label, 1)

        self.status_label = QLabel()
        self.status_label.setObjectName("StatusPill")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(self.status_label)

        self.pin_button = QToolButton()
        self.pin_button.setObjectName("PinButton")
        self.pin_button.setCheckable(True)
        self.pin_button.setAutoRaise(True)
        self.pin_button.clicked.connect(
            lambda checked: self.pin_requested.emit(str(self.bot["id"]), bool(checked))
        )
        top.addWidget(self.pin_button)
        layout.addLayout(top)

        self.meta_label = QLabel()
        self.meta_label.setObjectName("MutedLabel")
        self.meta_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        layout.addWidget(self.meta_label)

        self.detail_label = QLabel()
        self.detail_label.setObjectName("BotDetail")
        self.detail_label.setWordWrap(True)
        layout.addWidget(self.detail_label)

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.start_button = QPushButton()
        self.start_button.setProperty("primary", True)
        self.start_button.clicked.connect(
            lambda: self.start_requested.emit(str(self.bot["id"]))
        )
        self.stop_button = QPushButton()
        self.stop_button.setProperty("danger", True)
        self.stop_button.clicked.connect(
            lambda: self.stop_requested.emit(str(self.bot["id"]))
        )
        self.restart_button = QPushButton()
        self.restart_button.clicked.connect(
            lambda: self.restart_requested.emit(str(self.bot["id"]))
        )
        self.logs_button = QPushButton()
        self.logs_button.clicked.connect(
            lambda: self.logs_requested.emit(str(self.bot["id"]))
        )
        self.commands_button = QPushButton()
        self.commands_button.clicked.connect(
            lambda: self.commands_requested.emit(str(self.bot["id"]))
        )
        self.edit_button = QPushButton()
        self.edit_button.clicked.connect(
            lambda: self.edit_requested.emit(str(self.bot["id"]))
        )
        for button in (
            self.start_button,
            self.stop_button,
            self.restart_button,
            self.logs_button,
            self.commands_button,
            self.edit_button,
        ):
            button.setProperty("compact", True)
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        self.update_bot(self.bot)
        self.update_status(self._status, self._detail)

    def update_bot(self, bot: Mapping[str, Any]) -> None:
        self.bot = dict(bot)
        name = str(self.bot.get("name") or self.bot.get("id") or "")
        platform = str(self.bot.get("platform") or "discord")
        self.name_label.setText(name)
        self.platform_label.setText(platform.upper())
        self.platform_label.setProperty("platform", platform)
        self._repolish(self.platform_label)
        self.meta_label.setText(
            self.tr("card.meta", platform=platform.title(), file=str(self.bot.get("file") or ""))
        )
        self.pin_button.blockSignals(True)
        self.pin_button.setChecked(bool(self.bot.get("pinned", False)))
        self.pin_button.blockSignals(False)
        self._update_pin_visual()
        self.retranslate()

    def update_status(self, status: str, detail: str = "") -> None:
        self._status = status or "stopped"
        self._detail = detail
        self.status_label.setText(self.tr(f"status.{self._status}"))
        self.status_label.setProperty("status", self._status)
        self._repolish(self.status_label)
        active = self._status in ACTIVE_STATUSES
        self.start_button.setEnabled(not active)
        self.stop_button.setEnabled(active)
        self.restart_button.setEnabled(self._status in {"running", "stopped", "crashed"})
        if self._status == "crashed":
            self.detail_label.setText(detail or self.tr("detail.crashed"))
            self.detail_label.setVisible(True)
        elif detail:
            self.detail_label.setText(detail)
            self.detail_label.setVisible(True)
        else:
            self.detail_label.clear()
            self.detail_label.setVisible(False)

    def retranslate(self) -> None:
        self.start_button.setText(self.tr("action.start"))
        self.stop_button.setText(self.tr("action.stop"))
        self.restart_button.setText(self.tr("action.restart"))
        self.logs_button.setText(self.tr("action.logs"))
        self.commands_button.setText(self.tr("action.commands"))
        self.edit_button.setText(self.tr("action.edit"))
        self.pin_button.setToolTip(
            self.tr("action.unpin") if self.pin_button.isChecked() else self.tr("action.pin")
        )
        self.status_label.setText(self.tr(f"status.{self._status}"))
        self.meta_label.setText(
            self.tr(
                "card.meta",
                platform=str(self.bot.get("platform") or "discord").title(),
                file=str(self.bot.get("file") or ""),
            )
        )
        if self._status == "crashed" and self._detail:
            self.detail_label.setText(self._detail)
        self._update_pin_visual()

    def _update_pin_visual(self) -> None:
        pinned = self.pin_button.isChecked()
        self.pin_button.setText("★" if pinned else "☆")
        self.setProperty("pinned", pinned)
        self._repolish(self)

    @staticmethod
    def _repolish(widget: QWidget) -> None:
        style = widget.style()
        style.unpolish(widget)
        style.polish(widget)
        widget.update()

    def _open_context_menu(self, position: Any) -> None:
        menu = QMenu(self)
        active = self._status in ACTIVE_STATUSES
        start_action = menu.addAction(self.tr("action.start"))
        start_action.setEnabled(not active)
        start_action.triggered.connect(
            lambda: self.start_requested.emit(str(self.bot["id"]))
        )
        stop_action = menu.addAction(self.tr("action.stop"))
        stop_action.setEnabled(active)
        stop_action.triggered.connect(
            lambda: self.stop_requested.emit(str(self.bot["id"]))
        )
        restart_action = menu.addAction(self.tr("action.restart"))
        restart_action.setEnabled(self._status in {"running", "stopped", "crashed"})
        restart_action.triggered.connect(
            lambda: self.restart_requested.emit(str(self.bot["id"]))
        )
        menu.addSeparator()
        edit_action = menu.addAction(self.tr("action.edit"))
        edit_action.triggered.connect(
            lambda: self.edit_requested.emit(str(self.bot["id"]))
        )
        commands_action = menu.addAction(self.tr("action.commands"))
        commands_action.triggered.connect(
            lambda: self.commands_requested.emit(str(self.bot["id"]))
        )
        logs_action = menu.addAction(self.tr("action.logs"))
        logs_action.triggered.connect(
            lambda: self.logs_requested.emit(str(self.bot["id"]))
        )
        menu.addSeparator()
        pin_action = menu.addAction(self.tr("action.pin"))
        pin_action.setCheckable(True)
        pin_action.setChecked(bool(self.bot.get("pinned", False)))
        pin_action.triggered.connect(
            lambda checked: self.pin_requested.emit(str(self.bot["id"]), bool(checked))
        )
        autostart_action = menu.addAction(self.tr("field.bot_autostart"))
        autostart_action.setCheckable(True)
        autostart_action.setChecked(bool(self.bot.get("autostart", False)))
        autostart_action.triggered.connect(
            lambda checked: self.autostart_requested.emit(
                str(self.bot["id"]), bool(checked)
            )
        )
        menu.addSeparator()
        delete_action = menu.addAction(self.tr("action.delete"))
        delete_action.setProperty("danger", True)
        delete_action.triggered.connect(
            lambda: self.delete_requested.emit(str(self.bot["id"]))
        )
        menu.exec(self.mapToGlobal(position))

    def mouseDoubleClickEvent(self, event: Any) -> None:
        self.edit_requested.emit(str(self.bot["id"]))
        super().mouseDoubleClickEvent(event)
