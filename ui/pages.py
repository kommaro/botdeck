"""Main bot list and platform overview pages."""

from __future__ import annotations

from typing import Any, Callable, Mapping, Sequence

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.config import ConfigManager
from core.i18n import Translator
from ui.bot_card import BotCard

STATUS_VALUES = (
    "starting",
    "running",
    "stopping",
    "stopped",
    "restarting",
    "crashed",
)


class BotsPage(QWidget):
    add_requested = Signal()
    start_requested = Signal(str)
    stop_requested = Signal(str)
    restart_requested = Signal(str)
    delete_requested = Signal(str)
    edit_requested = Signal(str)
    pin_requested = Signal(str, bool)
    autostart_requested = Signal(str, bool)
    logs_requested = Signal(str)
    commands_requested = Signal(str)

    def __init__(
        self,
        config: ConfigManager,
        translator: Translator,
        status_provider: Callable[[str], str],
        detail_provider: Callable[[str], str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.tr = translator
        self._status_provider = status_provider
        self._detail_provider = detail_provider
        self._cards: dict[str, BotCard] = {}
        self._statuses: dict[str, str] = {}
        self._descriptions: dict[str, Mapping[str, Any]] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 12)
        outer.setSpacing(10)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.search_edit = QLineEdit()
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumWidth(220)
        toolbar.addWidget(self.search_edit, 1)

        self.status_filter = QComboBox()
        self.platform_filter = QComboBox()
        toolbar.addWidget(self.status_filter)
        toolbar.addWidget(self.platform_filter)

        self.refresh_button = QPushButton()
        self.refresh_button.clicked.connect(self.refresh)
        toolbar.addWidget(self.refresh_button)

        self.add_button = QPushButton()
        self.add_button.setProperty("primary", True)
        self.add_button.clicked.connect(self.add_requested.emit)
        toolbar.addWidget(self.add_button)
        outer.addLayout(toolbar)

        self.count_label = QLabel()
        self.count_label.setObjectName("MutedLabel")
        outer.addWidget(self.count_label)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        container = QWidget()
        self.cards_layout = QVBoxLayout(container)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.cards_layout.setSpacing(10)
        self.empty_label = QLabel()
        self.empty_label.setObjectName("EmptyState")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        self.empty_label.setMinimumHeight(140)
        self.cards_layout.addWidget(self.empty_label)
        self.cards_layout.addStretch(1)
        self.scroll.setWidget(container)
        outer.addWidget(self.scroll, 1)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(140)
        self._search_timer.timeout.connect(self._apply_filters)
        self.search_edit.textChanged.connect(lambda _text: self._search_timer.start())
        self.status_filter.currentIndexChanged.connect(self._apply_filters)
        self.platform_filter.currentIndexChanged.connect(self._apply_filters)

        self._build_filters()
        self.refresh()

    def _build_filters(self) -> None:
        current_status = self.status_filter.currentData()
        current_platform = self.platform_filter.currentData()
        self.status_filter.blockSignals(True)
        self.platform_filter.blockSignals(True)
        self.status_filter.clear()
        self.status_filter.addItem(self.tr("filter.all_statuses"), "")
        for status in STATUS_VALUES:
            self.status_filter.addItem(self.tr(f"status.{status}"), status)
        self.platform_filter.clear()
        self.platform_filter.addItem(self.tr("filter.all_platforms"), "")
        self.platform_filter.addItem("Discord", "discord")
        self.platform_filter.addItem("Telegram", "telegram")
        for combo, value in (
            (self.status_filter, current_status),
            (self.platform_filter, current_platform),
        ):
            index = combo.findData(value)
            combo.setCurrentIndex(max(0, index))
        self.status_filter.blockSignals(False)
        self.platform_filter.blockSignals(False)
        self.search_edit.setPlaceholderText(self.tr("placeholder.search_bots"))
        self.refresh_button.setText(self.tr("action.refresh"))
        self.add_button.setText(self.tr("action.add_bot"))
        self.empty_label.setText(self.tr("empty.no_bots"))

    def set_descriptions(self, descriptions: Mapping[str, Mapping[str, Any]]) -> None:
        self._descriptions = dict(descriptions)

    def refresh(self) -> None:
        while self.cards_layout.count():
            item = self.cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None and widget is not self.empty_label:
                widget.setParent(None)
                widget.deleteLater()
        self._cards.clear()
        bots = sorted(
            self.config.bots,
            key=lambda bot: (
                not bool(bot.get("pinned", False)),
                str(bot.get("name") or "").casefold(),
            ),
        )
        known_ids = set()
        self.cards_layout.addWidget(self.empty_label)
        for bot in bots:
            bot_id = str(bot.get("id") or "")
            if not bot_id:
                continue
            known_ids.add(bot_id)
            status = self._status_provider(bot_id)
            self._statuses[bot_id] = status
            card = BotCard(
                bot,
                self.tr,
                status=status,
                detail=self._detail_provider(bot_id),
            )
            card.start_requested.connect(self.start_requested.emit)
            card.stop_requested.connect(self.stop_requested.emit)
            card.restart_requested.connect(self.restart_requested.emit)
            card.delete_requested.connect(self.delete_requested.emit)
            card.edit_requested.connect(self.edit_requested.emit)
            card.pin_requested.connect(self.pin_requested.emit)
            card.autostart_requested.connect(self.autostart_requested.emit)
            card.logs_requested.connect(self.logs_requested.emit)
            card.commands_requested.connect(self.commands_requested.emit)
            self.cards_layout.addWidget(card)
            self._cards[bot_id] = card
        for stale_id in set(self._statuses) - known_ids:
            self._statuses.pop(stale_id, None)
        self.cards_layout.addStretch(1)
        self._apply_filters()

    def update_bot(self, bot: Mapping[str, Any]) -> None:
        bot_id = str(bot.get("id") or "")
        card = self._cards.get(bot_id)
        if card is None:
            self.refresh()
            return
        card.update_bot(bot)
        self._apply_filters()

    def update_status(self, bot_id: str, status: str, detail: str = "") -> None:
        self._statuses[bot_id] = status
        card = self._cards.get(bot_id)
        if card is not None:
            card.update_status(status, detail)
        self._apply_filters()
        self._update_count()

    def remove_bot(self, bot_id: str) -> None:
        card = self._cards.pop(bot_id, None)
        if card is not None:
            card.setParent(None)
            card.deleteLater()
        self._statuses.pop(bot_id, None)
        self._apply_filters()

    def _apply_filters(self) -> None:
        query = self.search_edit.text().strip().casefold()
        wanted_status = str(self.status_filter.currentData() or "")
        wanted_platform = str(self.platform_filter.currentData() or "")
        visible = 0
        for bot_id, card in self._cards.items():
            bot = card.bot
            haystack = " ".join(
                (
                    str(bot.get("name") or ""),
                    str(bot.get("file") or ""),
                    str(bot.get("platform") or ""),
                    str(bot.get("id") or ""),
                )
            ).casefold()
            matches = not query or query in haystack
            if matches and wanted_status:
                matches = self._statuses.get(bot_id, "stopped") == wanted_status
            if matches and wanted_platform:
                matches = str(bot.get("platform") or "") == wanted_platform
            card.setVisible(matches)
            if matches:
                visible += 1
        has_bots = bool(self._cards)
        self.empty_label.setVisible(visible == 0)
        self.empty_label.setText(
            self.tr("empty.no_bots") if not has_bots else self.tr("empty.no_matches")
        )
        self._visible_count = visible
        self._update_count()

    def _update_count(self) -> None:
        total = len(self._cards)
        running = sum(
            1
            for bot_id in self._cards
            if self._statuses.get(bot_id) in {"running", "starting", "restarting"}
        )
        self.count_label.setText(
            self.tr(
                "bots.count",
                total=total,
                visible=getattr(self, "_visible_count", total),
                running=running,
            )
        )

    def retranslate(self) -> None:
        self._build_filters()
        for card in self._cards.values():
            card.retranslate()
        self._apply_filters()


class PlatformPage(QWidget):
    """Discord guilds or Telegram chats observed by a running bot."""

    refresh_requested = Signal(str)
    leave_requested = Signal(str, str)

    def __init__(
        self,
        platform: str,
        translator: Translator,
        status_provider: Callable[[str], str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.platform = platform
        self.tr = translator
        self._status_provider = status_provider
        self._bots: list[Mapping[str, Any]] = []
        self._rows: list[Mapping[str, Any]] = []
        self._loading = False
        self.setObjectName(f"{platform.title()}Page")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 12)
        outer.setSpacing(10)

        self.hint_label = QLabel()
        self.hint_label.setObjectName("MutedLabel")
        self.hint_label.setWordWrap(True)
        outer.addWidget(self.hint_label)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.bot_label = QLabel()
        toolbar.addWidget(self.bot_label)
        self.bot_combo = QComboBox()
        self.bot_combo.setMinimumWidth(240)
        self.bot_combo.currentIndexChanged.connect(self._on_bot_changed)
        toolbar.addWidget(self.bot_combo)
        self.refresh_button = QPushButton()
        self.refresh_button.clicked.connect(self._request_refresh)
        toolbar.addWidget(self.refresh_button)
        self.leave_button = QPushButton()
        self.leave_button.setProperty("danger", True)
        self.leave_button.clicked.connect(self._request_leave)
        toolbar.addWidget(self.leave_button)
        toolbar.addStretch(1)
        outer.addLayout(toolbar)

        self.table = QTableWidget(0, 4)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        outer.addWidget(self.table, 1)

        self.status_label = QLabel()
        self.status_label.setObjectName("MutedLabel")
        outer.addWidget(self.status_label)
        self._update_buttons()

    def set_bots(self, bots: Sequence[Mapping[str, Any]]) -> None:
        current = self.current_bot_id()
        self._bots = [
            dict(bot)
            for bot in bots
            if str(bot.get("platform") or "") == self.platform
        ]
        self.bot_combo.blockSignals(True)
        self.bot_combo.clear()
        for bot in self._bots:
            self.bot_combo.addItem(str(bot.get("name") or bot.get("id")), bot.get("id"))
        index = self.bot_combo.findData(current)
        self.bot_combo.setCurrentIndex(max(0, index))
        self.bot_combo.blockSignals(False)
        if self.current_bot_id() != current:
            self._reset_table()
        self._update_buttons()

    def current_bot_id(self) -> str:
        data = self.bot_combo.currentData()
        return str(data) if data else ""

    def _reset_table(self) -> None:
        self._loading = False
        self._rows = []
        self.table.setRowCount(0)
        self.status_label.clear()

    def _on_bot_changed(self, _index: int = -1) -> None:
        self._reset_table()
        self._update_buttons()

    def _request_refresh(self) -> None:
        bot_id = self.current_bot_id()
        if not bot_id:
            return
        if self._status_provider(bot_id) not in {"running", "starting"}:
            self.status_label.setText(self.tr("platform.bot_not_running"))
            return
        self._loading = True
        self.status_label.setText(self.tr("platform.loading"))
        self._update_buttons()
        self.refresh_requested.emit(bot_id)

    def _request_leave(self) -> None:
        bot_id = self.current_bot_id()
        row = self.table.currentRow()
        if not bot_id or row < 0 or row >= len(self._rows):
            return
        self._loading = True
        self.status_label.setText(self.tr("platform.loading"))
        self._update_buttons()
        self.leave_requested.emit(bot_id, str(self._rows[row].get("id") or ""))

    def handle_result(self, action: str, data: Any, bot_id: str = "") -> None:
        if action not in ("guilds", "chats", "leave_guild", "leave_chat"):
            return
        if bot_id and bot_id != self.current_bot_id():
            return
        self._loading = False
        self._update_buttons()
        if action in ("guilds", "chats"):
            key = "guilds" if action == "guilds" else "chats"
            raw = data.get(key, []) if isinstance(data, Mapping) else data
            if not isinstance(raw, list):
                raw = []
            self._rows = [dict(item) for item in raw if isinstance(item, Mapping)]
            self._populate()
            self.status_label.setText(
                self.tr("platform.found", count=len(self._rows))
            )
        else:
            self.status_label.setText(self.tr("platform.left"))
            self._update_buttons()
            QTimer.singleShot(250, self._request_refresh)

    def handle_error(
        self, action: str, message: str, bot_id: str = ""
    ) -> None:
        if action not in ("guilds", "chats", "leave_guild", "leave_chat"):
            return
        if bot_id and bot_id != self.current_bot_id():
            return
        self._loading = False
        self._update_buttons()
        self.status_label.setText(self.tr("platform.error", message=message))

    def refresh_buttons(self) -> None:
        """Re-evaluate button state after a bot status change."""
        self._update_buttons()

    def _populate(self) -> None:
        self.table.setRowCount(len(self._rows))
        for row, item in enumerate(self._rows):
            values = self._row_values(item)
            for column, value in enumerate(values):
                cell = QTableWidgetItem(str(value))
                if column == 1:
                    cell.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight
                        | Qt.AlignmentFlag.AlignVCenter
                    )
                self.table.setItem(row, column, cell)
        self._update_buttons()

    def _row_values(self, item: Mapping[str, Any]) -> list[Any]:
        if self.platform == "discord":
            return [
                item.get("name") or item.get("id") or "",
                item.get("id") or "",
                item.get("member_count", item.get("members", "—")),
                item.get("owner") or item.get("owner_id") or "—",
            ]
        return [
            item.get("title") or item.get("name") or item.get("id") or "",
            item.get("id") or "",
            item.get("type") or item.get("chat_type") or "—",
            item.get("username") or item.get("note") or "—",
        ]

    def _update_buttons(self) -> None:
        bot_id = self.current_bot_id()
        running = bool(bot_id) and self._status_provider(bot_id) in {
            "running",
            "starting",
        }
        self.refresh_button.setEnabled(running and not self._loading)
        self.leave_button.setEnabled(
            running and not self._loading and self.table.currentRow() >= 0
        )

    def retranslate(self) -> None:
        if self.platform == "discord":
            self.hint_label.setText(self.tr("guilds.hint"))
            self.bot_label.setText(self.tr("guilds.bot"))
        else:
            self.hint_label.setText(self.tr("chats.hint"))
            self.bot_label.setText(self.tr("chats.bot"))
        self.refresh_button.setText(self.tr("action.refresh"))
        self.leave_button.setText(
            self.tr("action.leave_guild")
            if self.platform == "discord"
            else self.tr("action.leave_chat")
        )
        if self.platform == "discord":
            headers = [
                self.tr("column.guild"),
                self.tr("column.id"),
                self.tr("column.members"),
                self.tr("column.owner"),
            ]
        else:
            headers = [
                self.tr("column.chat"),
                self.tr("column.id"),
                self.tr("column.type"),
                self.tr("column.username"),
            ]
        self.table.setHorizontalHeaderLabels(headers)
