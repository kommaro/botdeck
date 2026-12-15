"""Application preferences page."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.autostart import AutostartError, desktop_file_path, is_autostart_enabled, set_autostart
from core.config import LOG_LEVELS, LANGUAGES, THEMES, ConfigManager, ConfigError
from core.dependency_installer import default_requirements_path
from core.i18n import Translator
from ui.dependencies_dialog import DependenciesDialog


class SettingsPage(QWidget):
    """Edit config.json application preferences without a restart."""

    settings_saved = Signal(object)

    def __init__(
        self,
        config: ConfigManager,
        translator: Translator,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.tr = translator

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 12)
        outer.setSpacing(10)

        self.title_label = QLabel()
        self.title_label.setObjectName("PageTitle")
        outer.addWidget(self.title_label)
        self.subtitle_label = QLabel()
        self.subtitle_label.setObjectName("MutedLabel")
        self.subtitle_label.setWordWrap(True)
        outer.addWidget(self.subtitle_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 8, 0)
        content_layout.setSpacing(12)

        # ---------------------------------------------------------- appearance
        self.appearance_group = QGroupBox()
        appearance = QFormLayout(self.appearance_group)
        appearance.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.language_label = QLabel()
        self.language_combo = QComboBox()
        self.language_combo.addItem("Русский", "ru")
        self.language_combo.addItem("English", "en")
        appearance.addRow(self.language_label, self.language_combo)
        self.theme_label = QLabel()
        self.theme_combo = QComboBox()
        for value in THEMES:
            self.theme_combo.addItem(value.title(), value)
        appearance.addRow(self.theme_label, self.theme_combo)
        content_layout.addWidget(self.appearance_group)

        # ------------------------------------------------------------ behavior
        self.behavior_group = QGroupBox()
        behavior = QVBoxLayout(self.behavior_group)
        self.close_to_tray_check = QCheckBox()
        behavior.addWidget(self.close_to_tray_check)
        self.autostart_gui_check = QCheckBox()
        behavior.addWidget(self.autostart_gui_check)
        self.autostart_bots_check = QCheckBox()
        behavior.addWidget(self.autostart_bots_check)
        self.autostart_note = QLabel()
        self.autostart_note.setObjectName("MutedLabel")
        self.autostart_note.setWordWrap(True)
        behavior.addWidget(self.autostart_note)
        content_layout.addWidget(self.behavior_group)

        # ------------------------------------------------------------- runtime
        self.runtime_group = QGroupBox()
        runtime = QFormLayout(self.runtime_group)
        runtime.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.log_level_label = QLabel()
        self.log_level_combo = QComboBox()
        for level in LOG_LEVELS:
            self.log_level_combo.addItem(level, level)
        runtime.addRow(self.log_level_label, self.log_level_combo)

        self.health_label = QLabel()
        self.health_spin = QSpinBox()
        self.health_spin.setRange(1, 300)
        self.health_spin.setSuffix(" s")
        runtime.addRow(self.health_label, self.health_spin)

        self.stop_timeout_label = QLabel()
        self.stop_timeout_spin = QSpinBox()
        self.stop_timeout_spin.setRange(1, 120)
        self.stop_timeout_spin.setSuffix(" s")
        runtime.addRow(self.stop_timeout_label, self.stop_timeout_spin)

        self.restarts_label = QLabel()
        self.restarts_spin = QSpinBox()
        self.restarts_spin.setRange(0, 50)
        runtime.addRow(self.restarts_label, self.restarts_spin)

        self.restart_delay_label = QLabel()
        self.restart_delay_spin = QSpinBox()
        self.restart_delay_spin.setRange(1, 60)
        self.restart_delay_spin.setSuffix(" s")
        runtime.addRow(self.restart_delay_label, self.restart_delay_spin)

        self.logs_dir_label = QLabel()
        logs_row = QHBoxLayout()
        logs_row.setContentsMargins(0, 0, 0, 0)
        self.logs_dir_edit = QLineEdit()
        self.logs_dir_browse = QPushButton()
        self.logs_dir_browse.clicked.connect(self._browse_logs_dir)
        logs_row.addWidget(self.logs_dir_edit, 1)
        logs_row.addWidget(self.logs_dir_browse)
        logs_widget = QWidget()
        logs_widget.setLayout(logs_row)
        runtime.addRow(self.logs_dir_label, logs_widget)
        content_layout.addWidget(self.runtime_group)

        # --------------------------------------------------------- dependencies
        self.dependencies_group = QGroupBox()
        dependencies = QVBoxLayout(self.dependencies_group)
        self.dependencies_note = QLabel()
        self.dependencies_note.setObjectName("MutedLabel")
        self.dependencies_note.setWordWrap(True)
        dependencies.addWidget(self.dependencies_note)
        self.dependencies_button = QPushButton()
        self.dependencies_button.clicked.connect(self._open_dependencies)
        dependencies.addWidget(self.dependencies_button, 0, Qt.AlignmentFlag.AlignLeft)
        content_layout.addWidget(self.dependencies_group)

        # ------------------------------------------------------------- storage
        self.storage_group = QGroupBox()
        storage = QVBoxLayout(self.storage_group)
        self.config_label = QLabel()
        self.config_label.setWordWrap(True)
        self.config_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        storage.addWidget(self.config_label)
        self.autostart_path_label = QLabel()
        self.autostart_path_label.setWordWrap(True)
        self.autostart_path_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        storage.addWidget(self.autostart_path_label)
        self.local_note = QLabel()
        self.local_note.setObjectName("MutedLabel")
        self.local_note.setWordWrap(True)
        storage.addWidget(self.local_note)
        content_layout.addWidget(self.storage_group)

        content_layout.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.revert_button = QPushButton()
        self.revert_button.clicked.connect(self.load)
        buttons.addWidget(self.revert_button)
        self.save_button = QPushButton()
        self.save_button.setObjectName("PrimaryButton")
        self.save_button.clicked.connect(self.save)
        buttons.addWidget(self.save_button)
        outer.addLayout(buttons)

        self.load()
        self.retranslate()

    # ------------------------------------------------------------------- data
    def load(self) -> None:
        app = self.config.app
        self._select(self.language_combo, str(app.get("language", "ru")))
        self._select(self.theme_combo, str(app.get("theme", "system")))
        self._select(self.log_level_combo, str(app.get("log_level", "INFO")))
        self.close_to_tray_check.setChecked(bool(app.get("close_to_tray", True)))
        self.autostart_bots_check.setChecked(bool(app.get("autostart_bots", True)))
        self.autostart_gui_check.setChecked(bool(app.get("autostart_gui", False)))
        self.health_spin.setValue(int(app.get("health_check_interval", 2)))
        self.stop_timeout_spin.setValue(int(app.get("stop_timeout", 5)))
        self.restarts_spin.setValue(int(app.get("max_restart_attempts", 3)))
        self.restart_delay_spin.setValue(int(app.get("restart_base_delay", 5)))
        self.logs_dir_edit.setText(str(app.get("logs_dir", "logs")))
        self._update_paths()

    def _select(self, combo: QComboBox, value: str) -> None:
        index = combo.findData(value)
        combo.setCurrentIndex(index if index >= 0 else 0)

    def _update_paths(self) -> None:
        self.config_label.setText(
            self.tr("settings.config_path", path=str(self.config.config_path))
        )
        self.autostart_path_label.setText(
            self.tr("settings.autostart_path", path=str(desktop_file_path()))
        )
        self.autostart_note.setText(
            self.tr("settings.autostart_note", path=str(desktop_file_path()))
        )

    def _open_dependencies(self) -> None:
        dialog = DependenciesDialog(
            self.config,
            self.tr,
            default_requirements_path(self.config.base_dir),
            self,
        )
        dialog.exec()

    def _browse_logs_dir(self) -> None:
        start = self.config.resolve_path(self.logs_dir_edit.text().strip() or "logs")
        chosen = QFileDialog.getExistingDirectory(
            self, self.tr("dialog.choose_logs_dir"), str(start)
        )
        if chosen:
            self.logs_dir_edit.setText(chosen)

    # ------------------------------------------------------------------- save
    def save(self) -> bool:
        logs_text = self.logs_dir_edit.text().strip()
        if not logs_text:
            QMessageBox.warning(
                self, self.tr("settings.title"), self.tr("settings.logs_required")
            )
            return False
        logs_path = self.config.resolve_path(logs_text)
        try:
            logs_path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(
                self,
                self.tr("settings.title"),
                self.tr("settings.logs_error", error=str(exc)),
            )
            return False

        previous_autostart = is_autostart_enabled()
        desired_autostart = self.autostart_gui_check.isChecked()
        if desired_autostart != previous_autostart:
            try:
                set_autostart(desired_autostart)
            except (AutostartError, OSError) as exc:
                self.autostart_gui_check.setChecked(previous_autostart)
                QMessageBox.warning(
                    self,
                    self.tr("settings.title"),
                    self.tr("settings.autostart_error", error=str(exc)),
                )
                desired_autostart = previous_autostart

        values: dict[str, Any] = {
            "language": str(self.language_combo.currentData() or "ru"),
            "theme": str(self.theme_combo.currentData() or "system"),
            "close_to_tray": self.close_to_tray_check.isChecked(),
            "autostart_gui": bool(desired_autostart),
            "autostart_bots": self.autostart_bots_check.isChecked(),
            "log_level": str(self.log_level_combo.currentData() or "INFO"),
            "logs_dir": logs_text,
            "health_check_interval": self.health_spin.value(),
            "stop_timeout": self.stop_timeout_spin.value(),
            "max_restart_attempts": self.restarts_spin.value(),
            "restart_base_delay": self.restart_delay_spin.value(),
        }
        try:
            updated = self.config.update_app(**values)
        except (ConfigError, OSError) as exc:
            QMessageBox.critical(
                self,
                self.tr("settings.title"),
                self.tr("settings.save_error", error=str(exc)),
            )
            return False
        self._update_paths()
        self.settings_saved.emit(updated)
        return True

    # ------------------------------------------------------------------- i18n
    def retranslate(self) -> None:
        self.title_label.setText(self.tr("settings.title"))
        self.subtitle_label.setText(self.tr("settings.subtitle"))
        self.appearance_group.setTitle(self.tr("settings.appearance"))
        self.behavior_group.setTitle(self.tr("settings.behavior"))
        self.runtime_group.setTitle(self.tr("settings.runtime"))
        self.storage_group.setTitle(self.tr("settings.storage"))
        self.language_label.setText(self.tr("field.language"))
        self.theme_label.setText(self.tr("field.theme"))
        self._set_items(
            self.theme_combo,
            {
                "system": self.tr("theme.system"),
                "light": self.tr("theme.light"),
                "dark": self.tr("theme.dark"),
            },
        )
        self.close_to_tray_check.setText(self.tr("field.close_to_tray"))
        self.autostart_gui_check.setText(self.tr("field.autostart_gui"))
        self.autostart_bots_check.setText(self.tr("field.autostart_bots"))
        self.log_level_label.setText(self.tr("field.log_level"))
        self.health_label.setText(self.tr("field.health_interval"))
        self.stop_timeout_label.setText(self.tr("field.stop_timeout"))
        self.restarts_label.setText(self.tr("field.max_restarts"))
        self.restart_delay_label.setText(self.tr("field.restart_delay"))
        self.logs_dir_label.setText(self.tr("field.logs_dir"))
        self.logs_dir_browse.setText(self.tr("action.browse"))
        self.dependencies_group.setTitle(self.tr("settings.dependencies"))
        self.dependencies_note.setText(self.tr("settings.dependencies_note"))
        self.dependencies_button.setText(self.tr("deps.manage"))
        self.local_note.setText(self.tr("settings.local_only"))
        self.revert_button.setText(self.tr("action.revert"))
        self.save_button.setText(self.tr("action.save"))
        self._update_paths()

    def _set_items(self, combo: QComboBox, labels: dict[str, str]) -> None:
        for index in range(combo.count()):
            value = str(combo.itemData(index) or "")
            if value in labels:
                combo.setItemText(index, labels[value])