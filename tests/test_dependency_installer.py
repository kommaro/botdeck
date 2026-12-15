"""Dependency installer helpers, process lifecycle and dialog behaviour."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("XDG_RUNTIME_DIR", "/tmp")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

import core.dependency_installer as installer_module
from core.config import ConfigManager
from core.dependency_installer import (
    DependencyError,
    DependencyInstaller,
    build_install_command,
    default_requirements_path,
    describe_install_command,
    ensure_install_environment,
    find_requirements_for_bot,
    is_virtual_environment,
    requirements_candidates,
    validate_requirements_file,
)
from core.i18n import Translator
from ui.dependencies_dialog import DependenciesDialog


def write_requirements(path: Path, text: str = "discord.py>=2.3,<3\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run_until_complete(installer: DependencyInstaller, timeout_ms: int = 10000):
    events: list[tuple[bool, int, bool, str]] = []
    installer.completed.connect(lambda *args: events.append(tuple(args)))
    QTimer.singleShot(timeout_ms, lambda: None)
    deadline = time.monotonic() + (timeout_ms / 1000)
    app = QApplication.instance()
    while not events and time.monotonic() < deadline:
        if app is not None:
            app.processEvents()
        time.sleep(0.01)
    assert events, "the installer did not report completion"
    return events[0]


# --------------------------------------------------------------------- helpers
def test_requirements_candidates_prefer_the_bot_directory(tmp_path: Path) -> None:
    base = tmp_path / "project"
    base.mkdir()
    bot_file = base / "bots" / "demo.py"
    bot_file.parent.mkdir()
    bot_file.write_text("print('demo')\n", encoding="utf-8")
    bot_requirements = write_requirements(bot_file.parent / "requirements.txt")
    project_requirements = write_requirements(base / "requirements.txt")

    assert default_requirements_path(base) == project_requirements
    assert requirements_candidates(base, bot_file) == [
        bot_requirements,
        project_requirements,
    ]
    assert find_requirements_for_bot(base, bot_file) == bot_requirements


def test_find_requirements_falls_back_to_the_project_file(tmp_path: Path) -> None:
    base = tmp_path / "project"
    base.mkdir()
    bot_file = base / "bots" / "demo.py"
    bot_file.parent.mkdir()
    bot_file.write_text("print('demo')\n", encoding="utf-8")
    project_requirements = write_requirements(base / "requirements.txt")

    assert requirements_candidates(base, bot_file)[0] == (
        bot_file.parent / "requirements.txt"
    )
    assert find_requirements_for_bot(base, bot_file) == project_requirements
    assert find_requirements_for_bot(base) == project_requirements


def test_requirements_candidates_are_deduplicated(tmp_path: Path) -> None:
    base = tmp_path / "project"
    base.mkdir()
    bot_file = base / "bot.py"
    bot_file.write_text("print('demo')\n", encoding="utf-8")
    project_requirements = write_requirements(base / "requirements.txt")

    assert requirements_candidates(base, bot_file) == [project_requirements]


def test_validate_requirements_file_reports_stable_codes(tmp_path: Path) -> None:
    with pytest.raises(DependencyError) as relative:
        validate_requirements_file("requirements.txt")
    assert relative.value.code == "relative_path"

    missing = tmp_path / "missing.txt"
    with pytest.raises(DependencyError) as missing_error:
        validate_requirements_file(missing)
    assert missing_error.value.code == "missing_file"

    directory = tmp_path / "directory"
    directory.mkdir()
    with pytest.raises(DependencyError) as directory_error:
        validate_requirements_file(directory)
    assert directory_error.value.code == "not_file"

    readable = write_requirements(tmp_path / "requirements.txt")
    assert validate_requirements_file(readable) == readable.resolve()


def test_validate_requirements_file_detects_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    requirements = write_requirements(tmp_path / "requirements.txt")
    monkeypatch.setattr(installer_module.os, "access", lambda *args: False)
    with pytest.raises(DependencyError) as error:
        validate_requirements_file(requirements)
    assert error.value.code == "unreadable"


def test_install_environment_returns_the_running_interpreter() -> None:
    assert is_virtual_environment()
    assert ensure_install_environment() == Path(os.path.abspath(sys.executable))


def test_install_environment_refuses_system_python(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    executable = tmp_path / "python"
    executable.write_text("", encoding="utf-8")
    monkeypatch.setattr(installer_module, "is_virtual_environment", lambda: False)
    monkeypatch.setattr(
        installer_module, "externally_managed_marker", lambda: tmp_path / "marker"
    )
    with pytest.raises(DependencyError) as managed:
        ensure_install_environment(executable)
    assert managed.value.code == "externally_managed"

    monkeypatch.setattr(
        installer_module, "externally_managed_marker", lambda: None
    )
    with pytest.raises(DependencyError) as unprotected:
        ensure_install_environment(executable)
    assert unprotected.value.code == "not_virtualenv"


def test_install_environment_detects_missing_interpreter_and_pip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(DependencyError) as missing:
        ensure_install_environment(tmp_path / "nope")
    assert missing.value.code == "no_python"

    monkeypatch.setattr(installer_module.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(DependencyError) as pip_missing:
        ensure_install_environment()
    assert pip_missing.value.code == "pip_missing"


def test_build_install_command_never_resolves_the_interpreter_symlink(
    tmp_path: Path,
) -> None:
    requirements = write_requirements(tmp_path / "requirements.txt")
    venv_python = tmp_path / ".venv" / "bin" / "python"
    venv_python.parent.mkdir(parents=True)
    venv_python.symlink_to(sys.executable)

    command = build_install_command(requirements, venv_python)

    assert command[0] == str(venv_python)
    assert command[1:4] == ["-m", "pip", "install"]
    assert command[-2:] == ["-r", str(requirements.resolve())]
    assert "--no-input" in command
    assert "--disable-pip-version-check" in command
    assert "--break-system-packages" not in command
    assert str(requirements.resolve()) in describe_install_command(command)


# -------------------------------------------------------------------- lifecycle
def test_failed_install_reports_exit_code_and_masks_tokens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, qt_app: QApplication
) -> None:
    requirements = write_requirements(tmp_path / "requirements.txt")
    token = "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghij"
    script = (
        "import sys\n"
        f"print('installing {token}')\n"
        "print('boom')\n"
        "sys.exit(3)\n"
    )
    monkeypatch.setattr(
        installer_module,
        "build_install_command",
        lambda path, executable=None: [sys.executable, "-c", script],
    )

    installer = DependencyInstaller()
    output: list[str] = []
    started: list[bool] = []
    installer.output_received.connect(output.append)
    installer.started.connect(lambda: started.append(True))
    installer.start(requirements)

    assert installer.is_running
    success, exit_code, cancelled, error = run_until_complete(installer)
    text = "".join(output)

    assert started
    assert success is False
    assert exit_code == 3
    assert cancelled is False
    assert error == ""
    assert "boom" in text
    assert token not in text
    assert "1234...ghij" in text
    assert installer.is_running is False
    assert installer.exit_code == 3


def test_cancelled_install_stops_the_process_and_completes_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, qt_app: QApplication
) -> None:
    requirements = write_requirements(tmp_path / "requirements.txt")
    script = "import time; print('started', flush=True); time.sleep(30)"
    monkeypatch.setattr(
        installer_module,
        "build_install_command",
        lambda path, executable=None: [sys.executable, "-c", script],
    )

    installer = DependencyInstaller()
    events: list[tuple[bool, int, bool, str]] = []
    output: list[str] = []
    installer.output_received.connect(output.append)
    installer.completed.connect(lambda *args: events.append(tuple(args)))
    installer.start(requirements)
    app = QApplication.instance()
    assert app is not None
    deadline = time.monotonic() + 5
    while not output and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert "started" in "".join(output)

    assert installer.cancel() is True
    assert installer.cancelled is True
    assert installer.cancel() is True

    deadline = time.monotonic() + 10
    while not events and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)

    assert events, "cancellation did not finish"
    assert len(events) == 1
    success, _exit_code, cancelled, _error = events[0]
    assert success is False
    assert cancelled is True
    assert "started" in "".join(output)
    assert installer.is_running is False


def test_installer_rejects_missing_and_relative_requirements(tmp_path: Path) -> None:
    installer = DependencyInstaller()
    with pytest.raises(DependencyError) as missing:
        installer.start(tmp_path / "missing.txt")
    assert missing.value.code == "missing_file"
    assert installer.is_running is False

    with pytest.raises(DependencyError) as relative:
        installer.start("requirements.txt")
    assert relative.value.code == "relative_path"
    assert installer.is_running is False


# ------------------------------------------------------------------------ dialog
def test_dialog_shows_resolved_paths_and_translations(
    tmp_path: Path, qt_app: QApplication, project_root: Path
) -> None:
    requirements = write_requirements(tmp_path / "requirements.txt")
    config = ConfigManager(tmp_path)
    translator = Translator(project_root / "i18n", "ru")
    dialog = DependenciesDialog(config, translator, requirements)

    try:
        assert dialog.path_edit.text() == str(requirements)
        assert dialog.title_label.text() == translator("deps.title")
        assert dialog.install_button.text() == translator("deps.install")
        assert dialog.status_label.text() == translator("deps.status.ready")
        assert dialog.status_label.property("state") == "idle"
        assert "-m pip install" in dialog.command_edit.text()
        assert str(requirements.resolve()) in dialog.command_edit.text()

        dialog._append_output("first line\n")
        assert dialog.console.toPlainText() == "first line\n"

        dialog._set_status("deps.status.failed", "failure", code=7)
        assert "7" in dialog.status_label.text()
        assert dialog.status_label.property("state") == "failure"
    finally:
        dialog.installer.shutdown()
        dialog.deleteLater()


def test_dialog_rejects_an_empty_path_without_opening_a_process(
    tmp_path: Path, qt_app: QApplication, project_root: Path
) -> None:
    config = ConfigManager(tmp_path)
    translator = Translator(project_root / "i18n", "ru")
    dialog = DependenciesDialog(config, translator, tmp_path / "requirements.txt")
    messages: list[str] = []

    try:
        dialog.path_edit.clear()
        with pytest.raises(DependencyError) as error:
            dialog._requirements_path()
        assert error.value.code == "missing_path"

        original = QMessageBox.critical
        QMessageBox.critical = staticmethod(  # type: ignore[assignment]
            lambda parent, title, message, *args, **kwargs: messages.append(message)
        )
        try:
            dialog._start_install()
        finally:
            QMessageBox.critical = original  # type: ignore[assignment]

        assert messages == [translator("deps.error.missing_path")]
        assert dialog.install_button.isEnabled() is True
        assert dialog.cancel_button.isVisible() is False
        assert dialog.installer.is_running is False
    finally:
        dialog.installer.shutdown()
        dialog.deleteLater()