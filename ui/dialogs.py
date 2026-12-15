"""Modal dialogs for bot configuration and command overrides."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Mapping

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.config import ConfigManager, PLATFORMS
from core.i18n import Translator


def _button_box(dialog: QDialog, translator: Translator) -> QDialogButtonBox:
    box = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )
    box.button(QDialogButtonBox.StandardButton.Ok).setText(translator("action.save"))
    box.button(QDialogButtonBox.StandardButton.Cancel).setText(
        translator("action.cancel")
    )
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    return box


class BotDialog(QDialog):
    """Create or edit a bot entry."""

    def __init__(
        self,
        parent: QWidget | None,
        translator: Translator,
        config: ConfigManager,
        bot: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(parent)
        self.tr = translator
        self.config = config
        self._bot = dict(bot) if bot else None
        self.setWindowTitle(
            self.tr("dialog.bot.edit") if self._bot else self.tr("dialog.bot.add")
        )
        self.setMinimumWidth(560)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.name_label = QLabel(self.tr("field.name"))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(self.tr("placeholder.bot_name"))
        form.addRow(self.name_label, self.name_edit)

        self.platform_label = QLabel(self.tr("field.platform"))
        self.platform_combo = QComboBox()
        self.platform_combo.addItem("Discord", "discord")
        self.platform_combo.addItem("Telegram", "telegram")
        form.addRow(self.platform_label, self.platform_combo)

        self.file_label = QLabel(self.tr("field.file"))
        file_row = QHBoxLayout()
        file_row.setContentsMargins(0, 0, 0, 0)
        self.file_edit = QLineEdit()
        self.file_edit.setPlaceholderText(self.tr("placeholder.bot_file"))
        self.browse_button = QPushButton(self.tr("action.browse"))
        self.browse_button.clicked.connect(self._browse)
        file_row.addWidget(self.file_edit, 1)
        file_row.addWidget(self.browse_button)
        file_widget = QWidget()
        file_widget.setLayout(file_row)
        form.addRow(self.file_label, file_widget)

        self.token_from_bot_check = QCheckBox(self.tr("field.token_from_bot"))
        form.addRow("", self.token_from_bot_check)

        self.token_label = QLabel(self.tr("field.token"))
        self.token_edit = QLineEdit()
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_edit.setPlaceholderText(self.tr("placeholder.token"))
        form.addRow(self.token_label, self.token_edit)

        self.token_env_label = QLabel(self.tr("field.token_env"))
        self.token_env_edit = QLineEdit()
        form.addRow(self.token_env_label, self.token_env_edit)

        self.clear_token_check = QCheckBox(self.tr("field.clear_token"))
        self.clear_token_check.setVisible(
            bool(self._bot and str(self._bot.get("token") or ""))
        )
        form.addRow("", self.clear_token_check)

        layout.addLayout(form)

        self.token_help = QLabel(self.tr("hint.token"))
        self.token_help.setWordWrap(True)
        self.token_help.setObjectName("MutedLabel")
        layout.addWidget(self.token_help)

        self.autostart_check = QCheckBox(self.tr("field.bot_autostart"))
        self.auto_restart_check = QCheckBox(self.tr("field.auto_restart"))
        self.pinned_check = QCheckBox(self.tr("field.pinned"))
        layout.addWidget(self.autostart_check)
        layout.addWidget(self.auto_restart_check)
        layout.addWidget(self.pinned_check)

        layout.addWidget(_button_box(self, self.tr))

        self.platform_combo.currentIndexChanged.connect(self._platform_changed)
        self.token_from_bot_check.toggled.connect(self._token_source_changed)
        if self._bot:
            self._populate(self._bot)
        else:
            self._platform_changed()
            self._token_source_changed(False)
        self.name_edit.setFocus()

    def _populate(self, bot: Mapping[str, Any]) -> None:
        self.name_edit.setText(str(bot.get("name") or ""))
        index = self.platform_combo.findData(str(bot.get("platform") or "discord"))
        self.platform_combo.setCurrentIndex(max(0, index))
        file_value = str(bot.get("file") or "")
        if file_value:
            self.file_edit.setText(str(self.config.resolve_path(file_value)))
        self.token_env_edit.setText(str(bot.get("token_env") or ""))
        self.token_from_bot_check.setChecked(
            str(bot.get("token_source") or "settings") == "bot"
        )
        self.autostart_check.setChecked(bool(bot.get("autostart", False)))
        self.auto_restart_check.setChecked(bool(bot.get("auto_restart", True)))
        self.pinned_check.setChecked(bool(bot.get("pinned", False)))

    def _platform_changed(self) -> None:
        platform = str(self.platform_combo.currentData() or "discord")
        default_env = (
            "DISCORD_BOT_TOKEN" if platform == "discord" else "TELEGRAM_BOT_TOKEN"
        )
        current = self.token_env_edit.text().strip()
        known = {"", "DISCORD_BOT_TOKEN", "TELEGRAM_BOT_TOKEN"}
        if current in known:
            self.token_env_edit.setText(default_env)

    def _token_source_changed(self, use_bot: bool) -> None:
        self.token_edit.setEnabled(not use_bot)
        self.token_env_edit.setEnabled(not use_bot)
        self.clear_token_check.setEnabled(not use_bot)
        self.token_help.setText(
            self.tr("hint.token_from_bot") if use_bot else self.tr("hint.token")
        )

    def _browse(self) -> None:
        start_dir = str(self.config.base_dir / "bots")
        path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("dialog.choose_bot_file"),
            start_dir,
            self.tr("filter.python"),
        )
        if not path:
            return
        self.file_edit.setText(path)
        if not self.name_edit.text().strip():
            self.name_edit.setText(Path(path).stem.replace("_", " ").title())

    def _store_path(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.config.base_dir).as_posix()
        except ValueError:
            return str(path.resolve())

    def accept(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(
                self, self.tr("dialog.bot.add"), self.tr("error.name_required")
            )
            return
        raw_file = self.file_edit.text().strip()
        if not raw_file:
            QMessageBox.warning(
                self, self.tr("dialog.bot.add"), self.tr("error.file_required")
            )
            return
        path = self.config.resolve_path(raw_file)
        if not path.is_file():
            QMessageBox.warning(
                self,
                self.tr("dialog.bot.add"),
                self.tr("error.file_missing", path=path),
            )
            return
        platform = str(self.platform_combo.currentData() or "discord")
        if platform not in PLATFORMS:
            platform = "discord"
        token = self.token_edit.text().strip()
        token_from_bot = self.token_from_bot_check.isChecked()
        if token_from_bot:
            # Bot mode never uses or reveals the saved token, but toggling back
            # to settings mode must not silently lose it.  A newly typed value is
            # discarded because the field is disabled in this mode.
            token = str(self._bot.get("token") or "") if self._bot else ""
        elif self._bot and not token and not self.clear_token_check.isChecked():
            token = str(self._bot.get("token") or "")
        if not token_from_bot and self.clear_token_check.isChecked():
            token = ""
        env_name = self.token_env_edit.text().strip()
        if not env_name:
            env_name = (
                "DISCORD_BOT_TOKEN"
                if platform == "discord"
                else "TELEGRAM_BOT_TOKEN"
            )
        self.result_values = {
            "name": name,
            "platform": platform,
            "file": self._store_path(path),
            "token": token,
            "token_env": env_name,
            "token_source": "bot" if token_from_bot else "settings",
            "pinned": self.pinned_check.isChecked(),
            "autostart": self.autostart_check.isChecked(),
            "auto_restart": self.auto_restart_check.isChecked(),
        }
        super().accept()


class ScopeRuleDialog(QDialog):
    """Add one scoped command override rule."""

    def __init__(
        self,
        parent: QWidget | None,
        translator: Translator,
        cogs: Mapping[str, Mapping[str, str]],
        rule: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(parent)
        self.tr = translator
        self.cogs = {str(k): dict(v) for k, v in cogs.items()}
        self._rule = dict(rule) if rule else None
        self.result_rule: dict[str, Any] | None = None
        self.setWindowTitle(self.tr("dialog.scope.title"))
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        hint = QLabel(self.tr("hint.scope_order"))
        hint.setWordWrap(True)
        hint.setObjectName("MutedLabel")
        layout.addWidget(hint)

        form = QFormLayout()
        self.cog_label = QLabel(self.tr("field.cog"))
        self.cog_combo = QComboBox()
        self.cog_combo.setEditable(True)
        self.cog_combo.addItem(self.tr("filter.any_cog"), "")
        for cog in self.cogs:
            self.cog_combo.addItem(cog, cog)
        form.addRow(self.cog_label, self.cog_combo)

        self.command_label = QLabel(self.tr("field.command"))
        self.command_combo = QComboBox()
        self.command_combo.setEditable(True)
        self.command_combo.addItem(self.tr("filter.any_command"), "")
        form.addRow(self.command_label, self.command_combo)

        self.guild_label = QLabel(self.tr("field.guild_id"))
        self.guild_edit = QLineEdit()
        form.addRow(self.guild_label, self.guild_edit)

        self.channel_label = QLabel(self.tr("field.channel_id"))
        self.channel_edit = QLineEdit()
        form.addRow(self.channel_label, self.channel_edit)

        self.role_label = QLabel(self.tr("field.role_id"))
        self.role_edit = QLineEdit()
        form.addRow(self.role_label, self.role_edit)

        self.user_label = QLabel(self.tr("field.user_id"))
        self.user_edit = QLineEdit()
        form.addRow(self.user_label, self.user_edit)

        self.note_label = QLabel(self.tr("field.note"))
        self.note_edit = QLineEdit()
        form.addRow(self.note_label, self.note_edit)

        self.enabled_check = QCheckBox(self.tr("field.rule_enabled"))
        self.enabled_check.setChecked(True)
        form.addRow("", self.enabled_check)
        layout.addLayout(form)

        layout.addWidget(_button_box(self, self.tr))
        self.cog_combo.currentIndexChanged.connect(self._refresh_commands)
        if self._rule:
            self._populate(self._rule)
        self._refresh_commands()

    def _populate(self, rule: Mapping[str, Any]) -> None:
        cog = str(rule.get("cog") or "")
        index = self.cog_combo.findData(cog)
        if index < 0 and cog:
            self.cog_combo.addItem(cog, cog)
            index = self.cog_combo.findData(cog)
        self.cog_combo.setCurrentIndex(max(0, index))
        self._refresh_commands()
        command = str(rule.get("command") or "")
        index = self.command_combo.findData(command)
        if index < 0 and command:
            self.command_combo.addItem(command, command)
            index = self.command_combo.findData(command)
        self.command_combo.setCurrentIndex(max(0, index))
        self.guild_edit.setText(str(rule.get("guild_id") or ""))
        self.channel_edit.setText(str(rule.get("channel_id") or ""))
        self.role_edit.setText(str(rule.get("role_id") or ""))
        self.user_edit.setText(str(rule.get("user_id") or ""))
        self.note_edit.setText(str(rule.get("note") or ""))
        self.enabled_check.setChecked(bool(rule.get("enabled", False)))

    def _refresh_commands(self) -> None:
        current = str(self.command_combo.currentData() or "")
        self.command_combo.blockSignals(True)
        self.command_combo.clear()
        self.command_combo.addItem(self.tr("filter.any_command"), "")
        cog = str(self.cog_combo.currentData() or self.cog_combo.currentText()).strip()
        for command in sorted(self.cogs.get(cog, {})):
            self.command_combo.addItem(command, command)
        index = self.command_combo.findData(current)
        self.command_combo.setCurrentIndex(max(0, index))
        self.command_combo.blockSignals(False)

    def accept(self) -> None:
        cog = str(self.cog_combo.currentData() or self.cog_combo.currentText()).strip()
        command = str(
            self.command_combo.currentData() or self.command_combo.currentText()
        ).strip()
        guild = self.guild_edit.text().strip()
        channel = self.channel_edit.text().strip()
        role = self.role_edit.text().strip()
        user = self.user_edit.text().strip()
        if not any((cog, command, guild, channel, role, user)):
            QMessageBox.warning(
                self, self.tr("dialog.scope.title"), self.tr("error.scope_empty")
            )
            return
        self.result_rule = {
            "id": str(self._rule.get("id")) if self._rule else uuid.uuid4().hex[:12],
            "cog": cog,
            "command": command,
            "guild_id": guild,
            "channel_id": channel,
            "role_id": role,
            "user_id": user,
            "enabled": self.enabled_check.isChecked(),
            "note": self.note_edit.text().strip(),
        }
        super().accept()


class ChatFilterDialog(QDialog):
    """Add a Telegram chat filter: handlers on/off for one chat."""

    def __init__(
        self,
        parent: QWidget | None,
        translator: Translator,
        rule: Mapping[str, Any] | None = None,
        known_chats: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(parent)
        self.tr = translator
        self._rule = dict(rule) if rule else None
        self.result_rule: dict[str, Any] | None = None
        self.setWindowTitle(self.tr("dialog.chat_filter.title"))
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        hint = QLabel(self.tr("hint.chat_filter"))
        hint.setWordWrap(True)
        hint.setObjectName("MutedLabel")
        layout.addWidget(hint)

        form = QFormLayout()
        self.chat_label = QLabel(self.tr("field.chat_id"))
        self.chat_combo = QComboBox()
        self.chat_combo.setEditable(True)
        self.chat_combo.addItem("", "")
        for chat in known_chats or []:
            chat_id = str(chat.get("id") or "")
            title = str(chat.get("title") or chat.get("name") or chat_id)
            if chat_id:
                self.chat_combo.addItem(f"{title} ({chat_id})", chat_id)
        form.addRow(self.chat_label, self.chat_combo)

        self.note_label = QLabel(self.tr("field.note"))
        self.note_edit = QLineEdit()
        form.addRow(self.note_label, self.note_edit)

        self.enabled_check = QCheckBox(self.tr("field.handlers_allowed"))
        self.enabled_check.setChecked(True)
        form.addRow("", self.enabled_check)
        layout.addLayout(form)
        layout.addWidget(_button_box(self, self.tr))

        if self._rule:
            chat_id = str(self._rule.get("chat_id") or "")
            index = self.chat_combo.findData(chat_id)
            if index < 0:
                self.chat_combo.addItem(chat_id, chat_id)
                index = self.chat_combo.findData(chat_id)
            self.chat_combo.setCurrentIndex(max(0, index))
            self.note_edit.setText(str(self._rule.get("note") or ""))
            self.enabled_check.setChecked(bool(self._rule.get("enabled", True)))

    def accept(self) -> None:
        chat_id = str(
            self.chat_combo.currentData() or self.chat_combo.currentText()
        ).strip()
        if not chat_id:
            QMessageBox.warning(
                self,
                self.tr("dialog.chat_filter.title"),
                self.tr("error.chat_required"),
            )
            return
        self.result_rule = {
            "id": str(self._rule.get("id")) if self._rule else uuid.uuid4().hex[:12],
            "chat_id": chat_id,
            "enabled": self.enabled_check.isChecked(),
            "note": self.note_edit.text().strip(),
        }
        super().accept()
