"""Main application window that connects every page to the bot manager."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QCloseEvent, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QStyle,
    QSystemTrayIcon,
    QTabWidget,
    QToolBar,
)

from core.bot_manager import BotManager
from core.config import ConfigError, ConfigManager
from core.i18n import Translator
from core.logging_setup import LogController, setup_logging
from core.security import mask_text
from ui.commands_page import CommandsPage
from ui.dialogs import BotDialog
from ui.log_bridge import LogBridge
from ui.logs_page import LogsPage
from ui.pages import BotsPage, PlatformPage
from ui.settings_page import SettingsPage
from ui.tasks import IntrospectionService
from ui.theme import apply_theme
from ui.tray import TrayIcon


class MainWindow(QMainWindow):
    """Top level window: pages, toolbar, tray and application shutdown."""

    def __init__(
        self,
        config: ConfigManager,
        translator: Translator,
        log_controller: LogController,
        log_bridge: LogBridge,
        parent: QMainWindow | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.tr = translator
        self.log_controller = log_controller
        self.log_bridge = log_bridge
        self.manager = BotManager(config, self)
        self.introspection = IntrospectionService(self)
        self._description_cache: dict[str, dict[str, Any]] = {}
        self._shutting_down = False
        self._quitting = False
        self._tray_notice_shown = False
        self.tray: TrayIcon | None = None
        self._actions: dict[str, QAction] = {}

        self.setObjectName("MainWindow")
        self.resize(1180, 760)
        self.setMinimumSize(900, 600)

        self._build_pages()
        self._build_toolbar()
        self._build_statusbar()
        self._build_tray()
        self._connect_signals()
        self._retranslate_ui()
        self._refresh_bot_lists(reload_commands=False)
        self._update_status_summary()

    # ----------------------------------------------------------------- setup
    def _build_pages(self) -> None:
        self.tabs = QTabWidget()
        self.tabs.setObjectName("MainTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.setMovable(False)
        self.tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self.setCentralWidget(self.tabs)

        self.bots_page = BotsPage(
            self.config,
            self.tr,
            self.manager.status_of,
            self.manager.detail_of,
            self,
        )
        self.discord_page = PlatformPage(
            "discord", self.tr, self.manager.status_of, self
        )
        self.telegram_page = PlatformPage(
            "telegram", self.tr, self.manager.status_of, self
        )
        self.commands_page = CommandsPage(
            self.config, self.tr, self._description_provider, self
        )
        self.logs_page = LogsPage(self.tr, self.log_controller.path, self)
        self.settings_page = SettingsPage(self.config, self.tr, self)

        self.tabs.addTab(self.bots_page, "")
        self.tabs.addTab(self.discord_page, "")
        self.tabs.addTab(self.telegram_page, "")
        self.tabs.addTab(self.commands_page, "")
        self.tabs.addTab(self.logs_page, "")
        self.tabs.addTab(self.settings_page, "")

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("main")
        toolbar.setObjectName("MainToolBar")
        toolbar.setMovable(False)
        toolbar.setFloatable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar)
        self.toolbar = toolbar

        self._actions["add"] = self._make_action(
            "SP_FileDialogNewFolder",
            "action.add_bot",
            self._open_add_dialog,
            "Ctrl+N",
        )
        toolbar.addAction(self._actions["add"])
        toolbar.addSeparator()

        self._actions["start_all"] = self._make_action(
            "SP_MediaPlay", "action.start_all", self._start_all
        )
        toolbar.addAction(self._actions["start_all"])
        self._actions["stop_all"] = self._make_action(
            "SP_MediaStop", "action.stop_all", self._stop_all
        )
        toolbar.addAction(self._actions["stop_all"])
        toolbar.addSeparator()

        self._actions["refresh"] = self._make_action(
            "SP_BrowserReload", "action.refresh", self._refresh_all, "F5"
        )
        toolbar.addAction(self._actions["refresh"])
        self._actions["settings"] = self._make_action(
            "SP_FileDialogDetailedView",
            "action.settings",
            self._open_settings,
            "Ctrl+,",
        )
        toolbar.addAction(self._actions["settings"])

    def _make_action(
        self,
        icon_name: str,
        text_key: str,
        slot: Any,
        shortcut: str | None = None,
    ) -> QAction:
        icon = self.style().standardIcon(getattr(QStyle.StandardPixmap, icon_name))
        action = QAction(icon, self.tr(text_key), self)
        action.setData(text_key)
        action.triggered.connect(slot)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        return action

    def _build_statusbar(self) -> None:
        bar = self.statusBar()
        bar.setSizeGripEnabled(True)
        self.status_summary = QLabel()
        self.status_summary.setObjectName("StatusSummary")
        self.status_summary.setContentsMargins(8, 0, 8, 0)
        bar.addPermanentWidget(self.status_summary)

    def _build_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = None
            return
        self.tray = TrayIcon(self.tr, self)
        self.tray.show_requested.connect(self._show_from_tray)
        self.tray.start_all_requested.connect(self._start_all)
        self.tray.stop_all_requested.connect(self._stop_all)
        self.tray.quit_requested.connect(self._quit_from_tray)
        self.tray.show()

    def _connect_signals(self) -> None:
        self.manager.status_changed.connect(self._on_status_changed)
        # Worker records are re-emitted into the logging tree by BotManager and
        # arrive through the log bridge; connecting log_message as well would
        # append every worker line twice.
        self.manager.operation_finished.connect(self._on_operation_finished)
        self.manager.description_ready.connect(self._on_manager_description)
        self.manager.bot_event.connect(self._on_bot_event)
        self.manager.bot_removed.connect(self._on_bot_removed)
        self.manager.restart_scheduled.connect(self._on_restart_scheduled)

        self.introspection.description_ready.connect(self._on_introspection_ready)
        self.introspection.description_failed.connect(
            self._on_introspection_failed
        )
        self.log_bridge.record.connect(self.logs_page.append_log)

        self.bots_page.add_requested.connect(self._open_add_dialog)
        self.bots_page.start_requested.connect(self._on_start_requested)
        self.bots_page.stop_requested.connect(self._on_stop_requested)
        self.bots_page.restart_requested.connect(self._on_restart_requested)
        self.bots_page.delete_requested.connect(self._on_delete_requested)
        self.bots_page.edit_requested.connect(self._open_edit_dialog)
        self.bots_page.pin_requested.connect(self._on_pin_requested)
        self.bots_page.autostart_requested.connect(self._on_autostart_requested)
        self.bots_page.logs_requested.connect(self._show_bot_logs)
        self.bots_page.commands_requested.connect(self._show_bot_commands)

        self.discord_page.refresh_requested.connect(
            lambda bot_id: self._request_platform_refresh(
                self.discord_page, "guilds", bot_id
            )
        )
        self.discord_page.leave_requested.connect(
            lambda bot_id, target: self._on_leave_requested(
                self.discord_page, "guild", bot_id, target
            )
        )
        self.telegram_page.refresh_requested.connect(
            lambda bot_id: self._request_platform_refresh(
                self.telegram_page, "chats", bot_id
            )
        )
        self.telegram_page.leave_requested.connect(
            lambda bot_id, target: self._on_leave_requested(
                self.telegram_page, "chat", bot_id, target
            )
        )

        self.commands_page.overrides_saved.connect(self._on_overrides_saved)
        self.commands_page.metadata_requested.connect(self._on_metadata_requested)
        self.settings_page.settings_saved.connect(self._on_settings_saved)
        self.logs_page.open_folder_requested.connect(self._open_logs_folder)

    # ------------------------------------------------------------- translating
    def _retranslate_ui(self) -> None:
        self.setWindowTitle(self.tr("window.title"))
        self.tabs.setTabText(0, self.tr("tab.bots"))
        self.tabs.setTabText(1, self.tr("tab.discord"))
        self.tabs.setTabText(2, self.tr("tab.telegram"))
        self.tabs.setTabText(3, self.tr("tab.commands"))
        self.tabs.setTabText(4, self.tr("tab.logs"))
        self.tabs.setTabText(5, self.tr("tab.settings"))
        for action in self._actions.values():
            key = str(action.data() or "")
            if key:
                action.setText(self.tr(key))
        self.bots_page.retranslate()
        self.discord_page.retranslate()
        self.telegram_page.retranslate()
        self.commands_page.retranslate()
        self.logs_page.retranslate()
        self.settings_page.retranslate()
        if self.tray is not None:
            self.tray.retranslate()
        self._update_status_summary()

    # ------------------------------------------------------------ collections
    def start_autostart_bots(self) -> None:
        """Start every bot marked for autostart, unless it is already active."""
        if not bool(self.config.app.get("autostart_bots", False)):
            return
        for bot in self.config.bots:
            bot_id = str(bot.get("id") or "")
            if not bot_id or not bool(bot.get("autostart", False)):
                continue
            if not self.manager.is_active(bot_id):
                self.manager.start_bot(bot_id)
        self._update_status_summary()

    def _refresh_bot_lists(self, reload_commands: bool = True) -> None:
        self.bots_page.refresh()
        self.discord_page.set_bots(self.config.bots)
        self.telegram_page.set_bots(self.config.bots)
        if reload_commands:
            self.commands_page.reload_bots()
        self._update_status_summary()

    def _refresh_all(self) -> None:
        self._refresh_bot_lists(reload_commands=True)
        self._update_status_summary()

    def _update_status_summary(self) -> None:
        bots = list(self.config.bots)
        total = len(bots)
        active = sum(1 for bot in bots if self.manager.is_active(str(bot.get("id"))))
        running = sum(
            1 for bot in bots if self.manager.status_of(str(bot.get("id"))) == "running"
        )
        self.status_summary.setText(
            self.tr("status.running", running=running, total=total)
        )
        if "start_all" in self._actions:
            self._actions["start_all"].setEnabled(total > active)
            self._actions["stop_all"].setEnabled(active > 0)
        if self.tray is not None:
            self.tray.update_status(running, total)

    # ------------------------------------------------------------------ bots
    def _open_add_dialog(self) -> None:
        dialog = BotDialog(self, self.tr, self.config)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            bot = self.config.add_bot(dialog.result_values)
        except ConfigError as exc:
            self._error_dialog(self.tr("dialog.error.title"), str(exc))
            return
        self._refresh_bot_lists(reload_commands=True)
        self.commands_page.select_bot(str(bot.get("id")))
        self._request_description(str(bot.get("id")), force=True)

    def _open_edit_dialog(self, bot_id: str) -> None:
        bot = self.config.get_bot(bot_id)
        if bot is None:
            return
        dialog = BotDialog(self, self.tr, self.config, bot)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dict(dialog.result_values)
        try:
            self.config.update_bot(bot_id, **values)
        except ConfigError as exc:
            self._error_dialog(self.tr("dialog.error.title"), str(exc))
            return
        self._description_cache.pop(bot_id, None)
        self._refresh_bot_lists(reload_commands=True)
        self.commands_page.select_bot(bot_id)
        self._request_description(bot_id, force=True)
        critical = ("file", "platform", "token", "token_env", "token_source")
        changed = any(
            str(bot.get(key) or "") != str(values.get(key) or "") for key in critical
        )
        if changed and self.manager.is_active(bot_id):
            if self._confirm(
                self.tr("dialog.restart.title"),
                self.tr(
                    "dialog.restart.body", name=str(bot.get("name") or bot_id)
                ),
                self.tr("action.restart"),
            ):
                self.manager.restart_bot(bot_id)

    def _on_delete_requested(self, bot_id: str) -> None:
        bot = self.config.get_bot(bot_id)
        if bot is None:
            return
        name = str(bot.get("name") or bot_id)
        if bool(bot.get("pinned", False)):
            body = self.tr("dialog.delete_pinned", name=name)
        else:
            body = self.tr("dialog.delete.body", name=name)
        if not self._confirm(
            self.tr("dialog.delete.title"),
            body,
            self.tr("action.delete"),
            destructive=True,
        ):
            return
        self.manager.remove_bot(bot_id)

    def _on_pin_requested(self, bot_id: str, pinned: bool) -> None:
        try:
            self.config.update_bot(bot_id, pinned=bool(pinned))
        except ConfigError as exc:
            self._error_dialog(self.tr("dialog.error.title"), str(exc))
            return
        self._refresh_bot_lists(reload_commands=False)

    def _on_autostart_requested(self, bot_id: str, value: bool) -> None:
        try:
            self.config.update_bot(bot_id, autostart=bool(value))
        except ConfigError as exc:
            self._error_dialog(self.tr("dialog.error.title"), str(exc))
            return
        self._refresh_bot_lists(reload_commands=False)

    def _on_start_requested(self, bot_id: str) -> None:
        self.manager.start_bot(bot_id)
        self._update_status_summary()

    def _on_stop_requested(self, bot_id: str) -> None:
        self.manager.stop_bot(bot_id, manual=True)
        self._update_status_summary()

    def _on_restart_requested(self, bot_id: str) -> None:
        self.manager.restart_bot(bot_id)
        self._update_status_summary()

    def _start_all(self) -> None:
        for bot in self.config.bots:
            bot_id = str(bot.get("id") or "")
            if bot_id and not self.manager.is_active(bot_id):
                self.manager.start_bot(bot_id)
        self._update_status_summary()

    def _stop_all(self) -> None:
        for bot in self.config.bots:
            bot_id = str(bot.get("id") or "")
            if bot_id and self.manager.is_active(bot_id):
                self.manager.stop_bot(bot_id, manual=True)
        self._update_status_summary()

    def _show_bot_logs(self, bot_id: str) -> None:
        bot = self.config.get_bot(bot_id)
        if bot is not None:
            self.logs_page.search_edit.setText(str(bot.get("name") or ""))
        self.tabs.setCurrentWidget(self.logs_page)

    def _show_bot_commands(self, bot_id: str) -> None:
        if not self.commands_page.reload_bots():
            return
        self.commands_page.select_bot(bot_id)
        self.tabs.setCurrentWidget(self.commands_page)
        self._on_metadata_requested(bot_id)

    # -------------------------------------------------------------- platform
    def _request_platform_refresh(
        self, page: PlatformPage, action: str, bot_id: str
    ) -> None:
        if not bot_id:
            return
        self.manager.request(bot_id, action)

    def _on_leave_requested(
        self, page: PlatformPage, kind: str, bot_id: str, target_id: str
    ) -> None:
        if not target_id:
            return
        row = page.table.currentRow()
        name = target_id
        if row >= 0:
            item = page.table.item(row, 0)
            if item is not None and item.text():
                name = item.text()
        if not self._confirm(
            self.tr("dialog.leave.title"),
            self.tr("dialog.leave.body", name=name),
            self.tr("action.leave"),
            destructive=True,
        ):
            return
        action = "leave_guild" if kind == "guild" else "leave_chat"
        key = "guild_id" if kind == "guild" else "chat_id"
        self.manager.request(bot_id, action, {key: target_id})

    # -------------------------------------------------------------- metadata
    def _description_provider(self, bot_id: str) -> dict[str, Any] | None:
        return self._description_cache.get(bot_id)

    def _request_description(self, bot_id: str, force: bool = False) -> None:
        bot = self.config.get_bot(bot_id)
        if bot is None:
            return
        cached = self._description_cache.get(bot_id)
        if cached is not None:
            self.commands_page.set_description(bot_id, cached)
            if not force:
                return
        raw = str(bot.get("file") or "")
        if not raw:
            self.commands_page.set_description(bot_id, None)
            self._status_message(self.tr("commands.no_bot_file"))
            return
        path = self.config.resolve_bot_file(bot)
        if not path.is_file():
            self.commands_page.set_description(bot_id, None)
            self._status_message(self.tr("error.file_missing", path=path))
            return
        self.introspection.request(bot_id, path, self.config.base_dir)

    def _on_metadata_requested(self, bot_id: str) -> None:
        self._request_description(bot_id, force=True)

    def _on_manager_description(self, bot_id: str, payload: Any) -> None:
        if not isinstance(payload, Mapping):
            return
        self._store_description(bot_id, dict(payload))

    def _on_introspection_ready(self, bot_id: str, payload: Any) -> None:
        if not isinstance(payload, Mapping):
            self._on_introspection_failed(bot_id, "Invalid metadata payload")
            return
        if not payload.get("ok", False):
            self._on_introspection_failed(bot_id, str(payload.get("error") or ""))
            return
        data = payload.get("data")
        if not isinstance(data, Mapping):
            self._on_introspection_failed(bot_id, "Invalid metadata payload")
            return
        self._store_description(bot_id, dict(data))

    def _on_introspection_failed(self, bot_id: str, message: str) -> None:
        self.commands_page.set_description(bot_id, None)
        if message:
            self._status_message(
                mask_text(self.tr("commands.load_error", error=message))
            )

    def _store_description(self, bot_id: str, description: dict[str, Any]) -> None:
        if not description:
            self._description_cache.pop(bot_id, None)
            self.commands_page.set_description(bot_id, None)
            return
        self._description_cache[bot_id] = description
        self.commands_page.set_description(bot_id, description)
        self.bots_page.set_descriptions(self._description_cache)

    def _on_overrides_saved(self, bot_id: str, document: Any) -> None:
        if not self.manager.is_active(bot_id):
            return
        self.manager.request(bot_id, "reload_overrides", document)

    # ------------------------------------------------------------ manager UI
    def _on_status_changed(self, bot_id: str, status: str, detail: str) -> None:
        self.bots_page.update_status(bot_id, status, detail)
        self.discord_page.refresh_buttons()
        self.telegram_page.refresh_buttons()
        self._update_status_summary()

    def _on_operation_finished(
        self,
        bot_id: str,
        action: str,
        ok: bool,
        data: Any,
        error: str,
    ) -> None:
        if action in ("guilds", "leave_guild"):
            page = self.discord_page
        elif action in ("chats", "leave_chat"):
            page = self.telegram_page
        else:
            page = None
        if page is not None:
            if ok:
                page.handle_result(action, data, bot_id)
            else:
                page.handle_error(action, error or "", bot_id)
            return
        if action == "start" and not ok:
            self._status_message(
                self.tr("status.start_failed", error=error or "")
            )
        elif action == "delete" and not ok:
            self._error_dialog(self.tr("dialog.error.title"), error or "")

    def _on_bot_removed(self, bot_id: str) -> None:
        self._description_cache.pop(bot_id, None)
        self.commands_page.set_description(bot_id, None)
        self._refresh_bot_lists(reload_commands=True)
        self._status_message(self.tr("status.bot_deleted"))

    def _on_restart_scheduled(self, bot_id: str, seconds: int) -> None:
        bot = self.config.get_bot(bot_id)
        name = str(bot.get("name") or bot_id) if bot else bot_id
        self._status_message(
            self.tr("status.restart_scheduled", name=name, seconds=seconds)
        )

    def _on_bot_event(self, bot_id: str, event: str, payload: Any) -> None:
        if not isinstance(payload, Mapping):
            return
        message = payload.get("message")
        if message:
            self._status_message(mask_text(str(message)))

    # --------------------------------------------------------------- settings
    def _open_settings(self) -> None:
        self.tabs.setCurrentWidget(self.settings_page)

    def _on_settings_saved(self, values: Mapping[str, Any]) -> None:
        language = str(self.config.app.get("language") or "ru")
        theme = str(self.config.app.get("theme") or "system")
        if language != getattr(self.tr, "language", language):
            self.tr.set_language(language)
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, theme)
        self.manager.apply_app_config()

        logging_error: str | None = None
        old_dir = self.log_controller.path.parent
        new_dir = self.config.logs_path()
        level = str(self.config.app.get("log_level") or "INFO")
        if new_dir != old_dir:
            try:
                self.log_controller = setup_logging(
                    self.config.base_dir,
                    new_dir,
                    level,
                    self.log_bridge.publish,
                )
            except (OSError, ValueError) as exc:
                logging_error = str(exc)
                self.config.update_app(logs_dir=str(old_dir))
                try:
                    self.log_controller = setup_logging(
                        self.config.base_dir,
                        old_dir,
                        level,
                        self.log_bridge.publish,
                    )
                except (OSError, ValueError):
                    pass
                self.settings_page.load()
            else:
                self.logs_page.set_log_path(self.log_controller.path)
        else:
            self.log_controller.set_level(level)

        self._retranslate_ui()
        if logging_error:
            self._error_dialog(
                self.tr("dialog.error.title"),
                self.tr("settings.logs_error", error=logging_error),
            )

    # ------------------------------------------------------------------ logs
    def _open_logs_folder(self) -> None:
        folder = self.log_controller.path.parent
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self._status_message(str(folder))

    # ------------------------------------------------------------------- tray
    def _show_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_from_tray(self) -> None:
        self._quitting = True
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    # --------------------------------------------------------------- messages
    def _status_message(self, message: str) -> None:
        self.statusBar().showMessage(mask_text(str(message)), 8000)

    def _error_dialog(self, title: str, message: str) -> None:
        QMessageBox.critical(self, title, mask_text(str(message)))

    def _confirm(
        self, title: str, body: str, accept_text: str, destructive: bool = False
    ) -> bool:
        box = QMessageBox(self)
        box.setIcon(
            QMessageBox.Icon.Warning if destructive else QMessageBox.Icon.Question
        )
        box.setWindowTitle(title)
        box.setText(body)
        role = (
            QMessageBox.ButtonRole.DestructiveRole
            if destructive
            else QMessageBox.ButtonRole.AcceptRole
        )
        accept = box.addButton(accept_text, role)
        cancel = box.addButton(self.tr("action.cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is accept

    # -------------------------------------------------------------- lifecycle
    def closeEvent(self, event: QCloseEvent) -> None:
        if self._quitting:
            self._shutdown()
            event.accept()
            return
        close_to_tray = bool(self.config.app.get("close_to_tray", False))
        if (
            close_to_tray
            and self.tray is not None
            and QSystemTrayIcon.isSystemTrayAvailable()
        ):
            event.ignore()
            self.hide()
            if not self._tray_notice_shown:
                self._tray_notice_shown = True
                self.tray.notify(
                    self.tr("tray.hidden.title"), self.tr("tray.hidden.body")
                )
            return
        self._shutdown()
        event.accept()

    def _shutdown(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        try:
            self.introspection.shutdown()
        except Exception:
            pass
        try:
            self.manager.shutdown_all()
        except Exception:
            pass
        try:
            self.log_controller.close()
        except Exception:
            pass
        if self.tray is not None:
            self.tray.hide()
