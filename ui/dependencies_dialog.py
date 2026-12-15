"""Dialog for installing Python dependencies from a requirements file."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.config import ConfigManager
from core.dependency_installer import (
    DependencyError,
    DependencyInstaller,
    build_install_command,
    describe_install_command,
    externally_managed_marker,
    is_virtual_environment,
)
from core.i18n import Translator

MAX_OUTPUT_BLOCKS = 4000


class DependenciesDialog(QDialog):
    """Install packages into the virtual environment that runs BotDeck.

    The dialog is intentionally the only place that starts pip. It never uses a
    shell, refuses a system interpreter, and keeps the user informed with a
    streamed, masked log and an explicit success/failure state.
    """

    def __init__(
        self,
        config: ConfigManager,
        translator: Translator,
        requirements_path: str | Path,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.tr = translator
        self.installer = DependencyInstaller(self)
        self._running = False
        self._status_key = "deps.status.ready"
        self._status_args: dict[str, object] = {}
        self._status_state = "idle"
        self._environment_ok = False

        self.setModal(True)
        self.setMinimumSize(680, 520)
        self.resize(800, 620)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 18, 18, 14)
        outer.setSpacing(10)

        self.title_label = QLabel()
        self.title_label.setObjectName("PageTitle")
        outer.addWidget(self.title_label)

        self.subtitle_label = QLabel()
        self.subtitle_label.setObjectName("MutedLabel")
        self.subtitle_label.setWordWrap(True)
        outer.addWidget(self.subtitle_label)

        self.file_group = QGroupBox()
        form = QFormLayout(self.file_group)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.file_label = QLabel()
        self.path_edit = QLineEdit()
        self.path_edit.setText(str(Path(requirements_path)))
        self.path_edit.textChanged.connect(self._update_command)
        self.browse_button = QPushButton()
        self.browse_button.clicked.connect(self._browse)
        path_row = QHBoxLayout()
        path_row.setContentsMargins(0, 0, 0, 0)
        path_row.setSpacing(6)
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(self.browse_button)
        path_widget = QWidget()
        path_widget.setLayout(path_row)
        form.addRow(self.file_label, path_widget)

        self.interpreter_label = QLabel()
        self.interpreter_edit = QLineEdit(sys.executable)
        self.interpreter_edit.setReadOnly(True)
        self.interpreter_edit.setCursorPosition(0)
        form.addRow(self.interpreter_label, self.interpreter_edit)

        self.environment_label = QLabel()
        self.environment_label.setObjectName("MutedLabel")
        self.environment_label.setWordWrap(True)
        form.addRow(self.environment_label)

        self.command_label = QLabel()
        self.command_edit = QLineEdit()
        self.command_edit.setReadOnly(True)
        self.command_edit.setCursorPosition(0)
        form.addRow(self.command_label, self.command_edit)
        outer.addWidget(self.file_group)

        self.output_group = QGroupBox()
        output_layout = QVBoxLayout(self.output_group)
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(MAX_OUTPUT_BLOCKS)
        self.console.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        font = QFont("JetBrains Mono")
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setPointSize(9)
        self.console.setFont(font)
        output_layout.addWidget(self.console, 1)
        outer.addWidget(self.output_group, 1)

        self.status_label = QLabel()
        self.status_label.setObjectName("DependencyStatus")
        self.status_label.setProperty("state", self._status_state)
        self.status_label.setWordWrap(True)
        outer.addWidget(self.status_label)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        outer.addWidget(self.progress)

        self.restart_note = QLabel()
        self.restart_note.setObjectName("MutedLabel")
        self.restart_note.setWordWrap(True)
        outer.addWidget(self.restart_note)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.install_button = QPushButton()
        self.install_button.setProperty("primary", True)
        self.install_button.clicked.connect(self._start_install)
        buttons.addWidget(self.install_button)
        self.cancel_button = QPushButton()
        self.cancel_button.setProperty("danger", True)
        self.cancel_button.setVisible(False)
        self.cancel_button.clicked.connect(self._cancel_install)
        buttons.addWidget(self.cancel_button)
        buttons.addStretch(1)
        self.close_button = QPushButton()
        self.close_button.clicked.connect(self.close)
        buttons.addWidget(self.close_button)
        outer.addLayout(buttons)

        self.installer.output_received.connect(self._append_output)
        self.installer.completed.connect(self._on_completed)
        self.installer.started.connect(self._on_started)

        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._shutdown_installer)

        self._update_environment()
        self.retranslate()

    # ------------------------------------------------------------------ helpers
    def _requirements_path(self) -> Path:
        raw = self.path_edit.text().strip()
        if not raw:
            raise DependencyError(
                "Choose a requirements file first.", code="missing_path"
            )
        return self.config.resolve_path(raw)

    def _set_status(self, key: str, state: str, **kwargs: object) -> None:
        self._status_key = key
        self._status_args = kwargs
        self._status_state = state
        self.status_label.setProperty("state", state)
        self._apply_status()

    def _apply_status(self) -> None:
        self.status_label.setText(self.tr(self._status_key, **self._status_args))
        style = self.status_label.style()
        if style is not None:
            style.unpolish(self.status_label)
            style.polish(self.status_label)
        self.status_label.update()

    def _update_environment(self) -> None:
        self._environment_ok = is_virtual_environment()
        if self._environment_ok:
            self.environment_label.setText(
                self.tr("deps.venv_ok", path=sys.prefix)
            )
        else:
            marker = externally_managed_marker()
            if marker is not None:
                self.environment_label.setText(
                    self.tr("deps.venv_managed", path=str(marker))
                )
            else:
                self.environment_label.setText(self.tr("deps.venv_required"))
        self._update_install_enabled()

    def _update_install_enabled(self) -> None:
        self.install_button.setEnabled(
            not self._running and self._environment_ok
        )

    def _update_command(self) -> None:
        raw = self.path_edit.text().strip()
        if not raw:
            self.command_edit.clear()
            return
        try:
            path = self.config.resolve_path(raw)
            command = build_install_command(
                path, self.installer.python_executable
            )
        except (OSError, ValueError):
            self.command_edit.clear()
            return
        self.command_edit.setText(describe_install_command(command))
        self.command_edit.setCursorPosition(0)

    def _append_output(self, text: str) -> None:
        if not text:
            return
        bar = self.console.verticalScrollBar()
        at_bottom = bar.value() >= bar.maximum() - 2
        cursor = QTextCursor(self.console.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        if at_bottom:
            bar.setValue(bar.maximum())

    def _set_running(self, running: bool) -> None:
        self._running = running
        self.path_edit.setEnabled(not running)
        self.browse_button.setEnabled(not running)
        self._update_install_enabled()
        self.cancel_button.setVisible(running)
        self.cancel_button.setEnabled(running)
        self.progress.setVisible(running)

    # ------------------------------------------------------------------- actions
    def _browse(self) -> None:
        current = self.path_edit.text().strip()
        start = str(Path(current).expanduser().parent) if current else str(self.config.base_dir)
        selected, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("dialog.choose_requirements"),
            start,
            self.tr("deps.file_filter"),
        )
        if selected:
            self.path_edit.setText(selected)

    def _start_install(self) -> None:
        if self._running:
            return
        try:
            path = self._requirements_path()
        except DependencyError as error:
            self._show_start_error(error)
            return
        self.console.clear()
        self._set_running(True)
        self._set_status("deps.status.running", "running")
        try:
            self.installer.start(path)
        except DependencyError as error:
            self._set_running(False)
            self._set_status("deps.status.ready", "idle")
            self._show_start_error(error)
            return
        self._append_output(self.tr("deps.output.started", path=str(path)) + "\n")
        self.console.verticalScrollBar().setValue(
            self.console.verticalScrollBar().maximum()
        )

    def _cancel_install(self) -> None:
        if not self._running:
            return
        if self.installer.cancel():
            self.cancel_button.setEnabled(False)
            self._set_status("deps.status.cancelling", "running")

    def _on_started(self) -> None:
        if self._running:
            self._set_status("deps.status.running", "running")

    def _on_completed(
        self, success: bool, exit_code: int, cancelled: bool, error: str
    ) -> None:
        self._set_running(False)
        if error:
            self._append_output(f"\n{error}\n")
        if cancelled:
            self._set_status("deps.status.cancelled", "cancelled")
        elif success:
            self._set_status("deps.status.success", "success")
        else:
            self._set_status(
                "deps.status.failed", "failure", code=exit_code
            )

    def _show_start_error(self, error: DependencyError) -> None:
        messages = {
            "missing_path": "deps.error.missing_path",
            "missing_file": "deps.error.missing_file",
            "not_file": "deps.error.not_file",
            "unreadable": "deps.error.unreadable",
            "relative_path": "deps.error.relative_path",
            "externally_managed": "deps.error.externally_managed",
            "not_virtualenv": "deps.error.not_virtualenv",
            "pip_missing": "deps.error.pip_missing",
            "busy": "deps.error.busy",
            "no_python": "deps.error.no_python",
        }
        key = messages.get(error.code, "deps.error.start")
        QMessageBox.critical(
            self,
            self.tr("dialog.error.title"),
            self.tr(key, error=str(error), code=error.code),
        )

    def _confirm_close(self) -> bool:
        if not self._running:
            return True
        answer = QMessageBox.question(
            self,
            self.tr("deps.close.title"),
            self.tr("deps.close.body"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        self.installer.shutdown()
        self._set_running(False)
        return True

    def _shutdown_installer(self) -> None:
        self.installer.shutdown()

    # ------------------------------------------------------------------ overrides
    def reject(self) -> None:
        if self._confirm_close():
            super().reject()

    def closeEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if self._confirm_close():
            event.accept()
        else:
            event.ignore()

    # --------------------------------------------------------------- translation
    def retranslate(self) -> None:
        self.setWindowTitle(self.tr("deps.title"))
        self.title_label.setText(self.tr("deps.title"))
        self.subtitle_label.setText(self.tr("deps.subtitle"))
        self.file_group.setTitle(self.tr("deps.group.file"))
        self.file_label.setText(self.tr("deps.file"))
        self.browse_button.setText(self.tr("action.browse"))
        self.interpreter_label.setText(self.tr("deps.interpreter"))
        self.command_label.setText(self.tr("deps.command"))
        self.output_group.setTitle(self.tr("deps.group.output"))
        self.console.setPlaceholderText(self.tr("deps.output.placeholder"))
        self.install_button.setText(self.tr("deps.install"))
        self.cancel_button.setText(self.tr("deps.cancel"))
        self.close_button.setText(self.tr("action.close"))
        self.restart_note.setText(self.tr("deps.restart_note"))
        self._apply_status()
        self._update_environment()
        self._update_command()