"""Command, scope and chat-filter editor backed by per-bot sidecar files."""

from __future__ import annotations

from typing import Any, Callable, Mapping

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.command_overrides import (
    empty_overrides,
    is_command_enabled,
    is_cog_enabled,
    is_handler_enabled,
    load_sidecar,
    normalize_overrides,
    save_sidecar,
    sidecar_path,
)
from core.config import ConfigManager
from core.i18n import Translator
from ui.dialogs import ChatFilterDialog, ScopeRuleDialog


class CommandsPage(QWidget):
    overrides_saved = Signal(str, object)
    metadata_requested = Signal(str)

    def __init__(
        self,
        config: ConfigManager,
        translator: Translator,
        description_provider: Callable[[str], Mapping[str, Any] | None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.tr = translator
        self._description_provider = description_provider
        self._description: Mapping[str, Any] | None = None
        self._document: dict[str, Any] = empty_overrides()
        self._active_bot_id = ""
        self._dirty = False
        self._load_failed = False
        self._suspend = False
        self._catalog_boxes: list[tuple[str, str | None, QCheckBox]] = []
        self._handler_boxes: list[tuple[str, QCheckBox]] = []
        self._scope_rules: list[dict[str, Any]] = []
        self._chat_rules: list[dict[str, Any]] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 12)
        outer.setSpacing(10)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.bot_label = QLabel()
        toolbar.addWidget(self.bot_label)
        self.bot_combo = QComboBox()
        self.bot_combo.setMinimumWidth(260)
        self.bot_combo.currentIndexChanged.connect(self._on_bot_changed)
        toolbar.addWidget(self.bot_combo, 1)
        self.meta_button = QPushButton()
        self.meta_button.clicked.connect(self._request_metadata)
        toolbar.addWidget(self.meta_button)
        outer.addLayout(toolbar)

        self.meta_label = QLabel()
        self.meta_label.setObjectName("MutedLabel")
        self.meta_label.setWordWrap(True)
        outer.addWidget(self.meta_label)

        self.tabs = QTabWidget()
        outer.addWidget(self.tabs, 1)

        catalog = QWidget()
        catalog_layout = QVBoxLayout(catalog)
        catalog_layout.setContentsMargins(8, 8, 8, 8)
        self.catalog_scroll = QScrollArea()
        self.catalog_scroll.setWidgetResizable(True)
        self.catalog_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.catalog_container = QWidget()
        self.catalog_layout = QVBoxLayout(self.catalog_container)
        self.catalog_layout.setSpacing(10)
        self.catalog_layout.addStretch(1)
        self.catalog_scroll.setWidget(self.catalog_container)
        catalog_layout.addWidget(self.catalog_scroll, 1)
        self.tabs.addTab(catalog, "")

        scopes = QWidget()
        scopes_layout = QVBoxLayout(scopes)
        scopes_layout.setContentsMargins(8, 8, 8, 8)
        scope_hint = QLabel()
        scope_hint.setObjectName("MutedLabel")
        scope_hint.setWordWrap(True)
        self.scope_hint = scope_hint
        scopes_layout.addWidget(scope_hint)
        self.scope_table = QTableWidget(0, 8)
        self.scope_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.scope_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.scope_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.scope_table.verticalHeader().setVisible(False)
        self.scope_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.scope_table.horizontalHeader().setSectionResizeMode(
            7, QHeaderView.ResizeMode.Stretch
        )
        self.scope_table.doubleClicked.connect(lambda _index: self.edit_scope())
        self.scope_table.itemSelectionChanged.connect(self._update_scope_buttons)
        scopes_layout.addWidget(self.scope_table, 1)
        scope_buttons = QHBoxLayout()
        self.add_scope_button = QPushButton()
        self.add_scope_button.clicked.connect(self.add_scope)
        self.edit_scope_button = QPushButton()
        self.edit_scope_button.clicked.connect(self.edit_scope)
        self.remove_scope_button = QPushButton()
        self.remove_scope_button.setProperty("danger", True)
        self.remove_scope_button.clicked.connect(self.remove_scope)
        scope_buttons.addWidget(self.add_scope_button)
        scope_buttons.addWidget(self.edit_scope_button)
        scope_buttons.addWidget(self.remove_scope_button)
        scope_buttons.addStretch(1)
        scopes_layout.addLayout(scope_buttons)
        self.tabs.addTab(scopes, "")

        chats = QWidget()
        chats_layout = QVBoxLayout(chats)
        chats_layout.setContentsMargins(8, 8, 8, 8)
        self.chat_hint = QLabel()
        self.chat_hint.setObjectName("MutedLabel")
        self.chat_hint.setWordWrap(True)
        chats_layout.addWidget(self.chat_hint)
        self.chat_table = QTableWidget(0, 4)
        self.chat_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.chat_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.chat_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.chat_table.verticalHeader().setVisible(False)
        self.chat_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.chat_table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.ResizeMode.Stretch
        )
        self.chat_table.doubleClicked.connect(lambda _index: self.edit_chat())
        self.chat_table.itemSelectionChanged.connect(self._update_chat_buttons)
        chats_layout.addWidget(self.chat_table, 1)
        chat_buttons = QHBoxLayout()
        self.add_chat_button = QPushButton()
        self.add_chat_button.clicked.connect(self.add_chat)
        self.edit_chat_button = QPushButton()
        self.edit_chat_button.clicked.connect(self.edit_chat)
        self.remove_chat_button = QPushButton()
        self.remove_chat_button.setProperty("danger", True)
        self.remove_chat_button.clicked.connect(self.remove_chat)
        chat_buttons.addWidget(self.add_chat_button)
        chat_buttons.addWidget(self.edit_chat_button)
        chat_buttons.addWidget(self.remove_chat_button)
        chat_buttons.addStretch(1)
        chats_layout.addLayout(chat_buttons)
        self.tabs.addTab(chats, "")

        bottom = QHBoxLayout()
        self.status_label = QLabel()
        self.status_label.setObjectName("MutedLabel")
        bottom.addWidget(self.status_label, 1)
        self.reload_button = QPushButton()
        self.reload_button.clicked.connect(self.reload)
        bottom.addWidget(self.reload_button)
        self.save_button = QPushButton()
        self.save_button.setProperty("primary", True)
        self.save_button.clicked.connect(self.save)
        bottom.addWidget(self.save_button)
        outer.addLayout(bottom)

        self._reload_bot_combo()
        self.retranslate()
        if self.bot_combo.count():
            self._load_current()

    # ------------------------------------------------------------------ setup
    def _reload_bot_combo(self) -> None:
        current = self.current_bot_id()
        self.bot_combo.blockSignals(True)
        self.bot_combo.clear()
        for bot in sorted(
            self.config.bots,
            key=lambda item: (
                not bool(item.get("pinned", False)),
                str(item.get("name") or "").casefold(),
            ),
        ):
            self.bot_combo.addItem(
                str(bot.get("name") or bot.get("id")), str(bot.get("id") or "")
            )
        index = self.bot_combo.findData(current)
        self.bot_combo.setCurrentIndex(max(0, index))
        self.bot_combo.blockSignals(False)
        if not self.bot_combo.count():
            self._load_current()

    def current_bot_id(self) -> str:
        data = self.bot_combo.currentData()
        return str(data) if data else ""

    def current_bot(self) -> Mapping[str, Any] | None:
        return self.config.get_bot(self.current_bot_id())

    def _bot_file(self) -> str:
        bot = self.current_bot()
        if not bot:
            return ""
        return str(self.config.resolve_bot_file(bot))

    def _on_bot_changed(self, _index: int) -> None:
        if not self._maybe_save():
            index = self.bot_combo.findData(self._active_bot_id)
            self.bot_combo.blockSignals(True)
            self.bot_combo.setCurrentIndex(max(0, index))
            self.bot_combo.blockSignals(False)
            return
        self._load_current()

    def _maybe_save(self) -> bool:
        if not self._dirty:
            return True
        answer = QMessageBox.question(
            self,
            self.tr("dialog.unsaved.title"),
            self.tr("dialog.unsaved.body"),
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if answer == QMessageBox.StandardButton.Cancel:
            return False
        if answer == QMessageBox.StandardButton.Save:
            return self.save()
        self._dirty = False
        return True

    def _load_current(self) -> bool:
        """Load the selected bot's overrides.

        Returns False when the sidecar exists but could not be parsed.  The
        page then refuses to save until the user fixes or removes the file,
        so a broken document is never silently replaced.
        """

        self._active_bot_id = self.current_bot_id()
        bot = self.current_bot()
        path_text = self._bot_file()
        if not bot or not path_text:
            self._document = empty_overrides()
            self._description = None
            self._dirty = False
            self._load_failed = False
            self.status_label.setText(self.tr("commands.no_bot_file"))
            self._rebuild_catalog()
            self._rebuild_tables()
            self._update_meta()
            return False
        error_text = ""
        try:
            loaded = load_sidecar(path_text)
        except Exception as exc:  # noqa: BLE001 - displayed to the user
            loaded = None
            error_text = str(exc)
        self._document = loaded if loaded is not None else empty_overrides()
        self._description = self._description_provider(self.current_bot_id())
        self._dirty = False
        self._load_failed = bool(error_text)
        if error_text:
            self.status_label.setText(
                self.tr("commands.load_error", error=error_text)
            )
        else:
            self.status_label.clear()
        self._rebuild_catalog()
        self._rebuild_tables()
        self._update_meta()
        return not error_text

    def set_description(
        self, bot_id: str, description: Mapping[str, Any] | None
    ) -> None:
        if bot_id != self.current_bot_id():
            return
        self._description = description
        self._update_meta()
        self._rebuild_catalog()

    def _request_metadata(self) -> None:
        bot_id = self.current_bot_id()
        if bot_id:
            self.meta_button.setEnabled(False)
            self.meta_label.setText(self.tr("commands.meta_loading"))
            self.metadata_requested.emit(bot_id)

    def _update_meta(self) -> None:
        self.meta_button.setEnabled(bool(self.current_bot_id()))
        if not self.current_bot_id():
            self.meta_label.setText(self.tr("commands.no_bots"))
            return
        description = self._description
        if not description:
            self.meta_label.setText(self.tr("commands.meta_missing"))
            return
        cogs = len(description.get("cogs") or [])
        handlers = len(description.get("handlers") or [])
        commands = sum(
            len(values)
            for values in (description.get("commands") or {}).values()
            if isinstance(values, Mapping)
        )
        self.meta_label.setText(
            self.tr(
                "commands.meta",
                cogs=cogs,
                commands=commands,
                handlers=handlers,
            )
        )

    def _known_catalog(self) -> tuple[dict[str, dict[str, str]], list[str]]:
        commands: dict[str, dict[str, str]] = {}
        handlers: list[str] = []
        description = self._description or {}
        raw_commands = description.get("commands")
        if isinstance(raw_commands, Mapping):
            for cog, values in raw_commands.items():
                if isinstance(values, Mapping):
                    commands[str(cog)] = {
                        str(name): str(description_text)
                        for name, description_text in values.items()
                    }
        for cog in description.get("cogs") or []:
            commands.setdefault(str(cog), {})
        for cog in self._document.get("cogs", {}):
            commands.setdefault(str(cog), {})
        for cog, payload in self._document.get("cogs", {}).items():
            if isinstance(payload, Mapping):
                for name in payload.get("commands", {}):
                    commands.setdefault(str(cog), {}).setdefault(str(name), "")
        for handler in description.get("handlers") or []:
            handlers.append(str(handler))
        for handler in self._document.get("handlers", {}):
            if str(handler) not in handlers:
                handlers.append(str(handler))
        return commands, handlers

    def _rebuild_catalog(self) -> None:
        self._suspend = True
        while self.catalog_layout.count():
            item = self.catalog_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._catalog_boxes = []
        self._handler_boxes = []
        commands, handlers = self._known_catalog()

        if not commands and not handlers:
            label = QLabel(self.tr("commands.no_metadata"))
            label.setObjectName("EmptyState")
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setMinimumHeight(120)
            self.catalog_layout.addWidget(label)
            self.catalog_layout.addStretch(1)
            self._suspend = False
            return

        if commands:
            group = QGroupBox(self.tr("commands.cogs_group"))
            group_layout = QVBoxLayout(group)
            for cog in sorted(commands):
                row = QFrame()
                row.setObjectName("CatalogRow")
                row_layout = QVBoxLayout(row)
                row_layout.setContentsMargins(10, 8, 10, 8)
                row_layout.setSpacing(4)
                cog_box = QCheckBox(cog)
                cog_box.setObjectName("CogCheck")
                cog_box.setChecked(is_cog_enabled(self._document, cog))
                cog_box.stateChanged.connect(
                    lambda _state, c=cog: self._catalog_changed()
                )
                row_layout.addWidget(cog_box)
                self._catalog_boxes.append((cog, None, cog_box))
                for command in sorted(commands[cog]):
                    description = commands[cog][command]
                    text = command
                    if description:
                        text = f"{command} — {description}"
                    box = QCheckBox(text)
                    box.setChecked(
                        is_command_enabled(self._document, cog, command)
                    )
                    box.stateChanged.connect(
                        lambda _state, c=cog, n=command: self._catalog_changed()
                    )
                    row_layout.addWidget(box)
                    self._catalog_boxes.append((cog, command, box))
                group_layout.addWidget(row)
            self.catalog_layout.addWidget(group)

        if handlers:
            group = QGroupBox(self.tr("commands.handlers_group"))
            group_layout = QVBoxLayout(group)
            for handler in sorted(handlers):
                box = QCheckBox(handler)
                box.setChecked(is_handler_enabled(self._document, handler))
                box.stateChanged.connect(
                    lambda _state, name=handler: self._catalog_changed()
                )
                group_layout.addWidget(box)
                self._handler_boxes.append((handler, box))
            self.catalog_layout.addWidget(group)
        self.catalog_layout.addStretch(1)
        self._suspend = False

    def _catalog_changed(self) -> None:
        if self._suspend:
            return
        self._dirty = True
        self.status_label.setText(self.tr("commands.unsaved"))

    def _rebuild_tables(self) -> None:
        self._scope_rules = [
            dict(rule)
            for rule in self._document.get("scopes", [])
            if isinstance(rule, Mapping)
        ]
        self._chat_rules = [
            dict(rule)
            for rule in self._document.get("chat_filters", [])
            if isinstance(rule, Mapping)
        ]
        self.scope_table.setRowCount(len(self._scope_rules))
        for row, rule in enumerate(self._scope_rules):
            values = (
                self.tr("common.yes") if rule.get("enabled") else self.tr("common.no"),
                rule.get("cog") or "*",
                rule.get("command") or "*",
                rule.get("guild_id") or "*",
                rule.get("channel_id") or "*",
                rule.get("role_id") or "*",
                rule.get("user_id") or "*",
                rule.get("note") or "",
            )
            for column, value in enumerate(values):
                self.scope_table.setItem(row, column, QTableWidgetItem(str(value)))
        self.chat_table.setRowCount(len(self._chat_rules))
        for row, rule in enumerate(self._chat_rules):
            values = (
                self.tr("common.yes") if rule.get("enabled") else self.tr("common.no"),
                rule.get("chat_id") or "",
                rule.get("note") or "",
                rule.get("id") or "",
            )
            for column, value in enumerate(values):
                self.chat_table.setItem(row, column, QTableWidgetItem(str(value)))
        self._update_scope_buttons()
        self._update_chat_buttons()

    def _update_scope_buttons(self) -> None:
        row = self.scope_table.currentRow()
        has_row = 0 <= row < len(self._scope_rules)
        self.edit_scope_button.setEnabled(has_row)
        self.remove_scope_button.setEnabled(has_row)

    def _update_chat_buttons(self) -> None:
        row = self.chat_table.currentRow()
        has_row = 0 <= row < len(self._chat_rules)
        self.edit_chat_button.setEnabled(has_row)
        self.remove_chat_button.setEnabled(has_row)

    def _cogs_for_dialog(self) -> dict[str, dict[str, str]]:
        commands, _handlers = self._known_catalog()
        return commands

    def add_scope(self) -> None:
        dialog = ScopeRuleDialog(self, self.tr, self._cogs_for_dialog())
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.result_rule:
            return
        self._scope_rules.append(dialog.result_rule)
        self._document["scopes"] = list(self._scope_rules)
        self._mark_dirty()
        self._rebuild_tables()

    def edit_scope(self) -> None:
        row = self.scope_table.currentRow()
        if not 0 <= row < len(self._scope_rules):
            return
        rule = self._scope_rules[row]
        dialog = ScopeRuleDialog(self, self.tr, self._cogs_for_dialog(), rule)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.result_rule:
            return
        self._scope_rules[row] = dialog.result_rule
        self._document["scopes"] = list(self._scope_rules)
        self._mark_dirty()
        self._rebuild_tables()

    def remove_scope(self) -> None:
        row = self.scope_table.currentRow()
        if not 0 <= row < len(self._scope_rules):
            return
        answer = QMessageBox.question(
            self,
            self.tr("dialog.remove_rule.title"),
            self.tr("dialog.remove_rule.body"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._scope_rules.pop(row)
        self._document["scopes"] = list(self._scope_rules)
        self._mark_dirty()
        self._rebuild_tables()

    def add_chat(self) -> None:
        dialog = ChatFilterDialog(self, self.tr)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.result_rule:
            return
        self._chat_rules.append(dialog.result_rule)
        self._document["chat_filters"] = list(self._chat_rules)
        self._mark_dirty()
        self._rebuild_tables()

    def edit_chat(self) -> None:
        row = self.chat_table.currentRow()
        if not 0 <= row < len(self._chat_rules):
            return
        rule = self._chat_rules[row]
        dialog = ChatFilterDialog(self, self.tr, rule)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.result_rule:
            return
        self._chat_rules[row] = dialog.result_rule
        self._document["chat_filters"] = list(self._chat_rules)
        self._mark_dirty()
        self._rebuild_tables()

    def remove_chat(self) -> None:
        row = self.chat_table.currentRow()
        if not 0 <= row < len(self._chat_rules):
            return
        answer = QMessageBox.question(
            self,
            self.tr("dialog.remove_rule.title"),
            self.tr("dialog.remove_rule.body"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._chat_rules.pop(row)
        self._document["chat_filters"] = list(self._chat_rules)
        self._mark_dirty()
        self._rebuild_tables()

    def _mark_dirty(self) -> None:
        self._dirty = True
        self.status_label.setText(self.tr("commands.unsaved"))

    def _collect_catalog(self) -> dict[str, Any]:
        document = normalize_overrides(self._document)
        for cog, command, box in self._catalog_boxes:
            payload = document["cogs"].setdefault(
                cog, {"enabled": True, "commands": {}}
            )
            if command is None:
                payload["enabled"] = box.isChecked()
            else:
                payload.setdefault("commands", {})[command] = box.isChecked()
        for handler, box in self._handler_boxes:
            document["handlers"][handler] = box.isChecked()
        document["scopes"] = [dict(rule) for rule in self._scope_rules]
        document["chat_filters"] = [dict(rule) for rule in self._chat_rules]
        return document

    def save(self) -> bool:
        path_text = self._bot_file()
        if not path_text:
            self.status_label.setText(self.tr("commands.no_bot_file"))
            return False
        if self._load_failed:
            QMessageBox.critical(
                self,
                self.tr("commands.save_blocked_title"),
                self.tr("commands.save_blocked"),
            )
            return False
        document = self._collect_catalog()
        try:
            save_sidecar(path_text, document)
        except Exception as exc:  # noqa: BLE001 - displayed to the user
            QMessageBox.critical(
                self,
                self.tr("commands.save_error_title"),
                self.tr("commands.save_error", error=str(exc)),
            )
            return False
        self._document = document
        self._dirty = False
        self.status_label.setText(self.tr("commands.saved"))
        self.overrides_saved.emit(self.current_bot_id(), document)
        return True

    def reload(self) -> None:
        if not self._maybe_save():
            return
        if self._load_current():
            self.status_label.setText(self.tr("commands.reloaded"))

    def reload_bots(self) -> bool:
        """Refresh the bot selector, honouring unsaved changes.

        Returns False when the user cancelled the save prompt, so callers do
        not navigate away from a page that intentionally kept its state.
        """

        if not self._maybe_save():
            return False
        self._reload_bot_combo()
        self._load_current()
        return True

    def select_bot(self, bot_id: str) -> None:
        index = self.bot_combo.findData(bot_id)
        if index >= 0:
            self.bot_combo.setCurrentIndex(index)

    def retranslate(self) -> None:
        if self._catalog_boxes or self._handler_boxes:
            self._document = self._collect_catalog()
        self._description = self._description_provider(self.current_bot_id())
        self.bot_label.setText(self.tr("commands.bot"))
        self.meta_button.setText(self.tr("action.load_metadata"))
        self.reload_button.setText(self.tr("action.reload"))
        self.save_button.setText(self.tr("action.save"))
        self.add_scope_button.setText(self.tr("action.add"))
        self.edit_scope_button.setText(self.tr("action.edit"))
        self.remove_scope_button.setText(self.tr("action.remove"))
        self.add_chat_button.setText(self.tr("action.add"))
        self.edit_chat_button.setText(self.tr("action.edit"))
        self.remove_chat_button.setText(self.tr("action.remove"))
        self.scope_hint.setText(self.tr("commands.scope_hint"))
        self.chat_hint.setText(self.tr("commands.chat_hint"))
        self.tabs.setTabText(0, self.tr("tab.catalog"))
        self.tabs.setTabText(1, self.tr("tab.scopes"))
        self.tabs.setTabText(2, self.tr("tab.chat_filters"))
        self.scope_table.setHorizontalHeaderLabels(
            [
                self.tr("column.enabled"),
                self.tr("field.cog"),
                self.tr("field.command"),
                self.tr("field.guild_id"),
                self.tr("field.channel_id"),
                self.tr("field.role_id"),
                self.tr("field.user_id"),
                self.tr("field.note"),
            ]
        )
        self.chat_table.setHorizontalHeaderLabels(
            [
                self.tr("column.enabled"),
                self.tr("field.chat_id"),
                self.tr("field.note"),
                self.tr("column.rule_id"),
            ]
        )
        self._update_meta()
        self._rebuild_catalog()
        self._rebuild_tables()
