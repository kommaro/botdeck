"""Install Python dependencies from a requirements file.

The installer deliberately targets the interpreter that runs BotDeck. It never
falls back to the system pip: on Linux distributions that protect the system
Python with PEP 668 that would either fail or (with the usual escape hatch)
damage the distribution-managed packages. The application venv is the only
supported target, and every install is executed without a shell so paths and
arguments cannot be reinterpreted by the operating system.
"""

from __future__ import annotations

import codecs
import importlib.util
import logging
import os
import shlex
import sys
import sysconfig
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal

from core.security import mask_text

logger = logging.getLogger(__name__)

DEFAULT_REQUIREMENTS_NAME = "requirements.txt"

# How long pip may take to exit after SIGTERM before it is forcibly killed.
TERMINATION_GRACE_MS = 5000


class DependencyError(RuntimeError):
    """Raised when an installation cannot be started.

    The code attribute is a stable identifier so the GUI can translate the
    problem while the exception text stays useful in logs and tracebacks.
    """

    def __init__(self, message: str, code: str = "error") -> None:
        super().__init__(message)
        self.code = code


def _absolute_path(value: str | Path) -> Path:
    """Make a path absolute without resolving symlinks.

    Resolving the interpreter symlink would turn .venv/bin/python into the
    system interpreter and silently defeat virtual-environment detection.
    """

    return Path(os.path.abspath(os.path.expanduser(str(value))))


def default_requirements_path(base_dir: str | Path) -> Path:
    """Return the conventional application requirements path."""

    return (Path(base_dir).expanduser().resolve() / DEFAULT_REQUIREMENTS_NAME)


def requirements_candidates(
    base_dir: str | Path, bot_file: str | Path | None = None
) -> list[Path]:
    """Return requirements files that may belong to a bot, best match first.

    A bot may ship its own requirements.txt next to its entry point. Falling
    back to the project file keeps the common single-environment setup working
    without asking the user to browse for the file every time.
    """

    result: list[Path] = []
    if bot_file:
        bot_path = Path(bot_file).expanduser()
        if not bot_path.is_absolute():
            bot_path = Path(base_dir).expanduser() / bot_path
        result.append(bot_path.resolve().parent / DEFAULT_REQUIREMENTS_NAME)
    result.append(default_requirements_path(base_dir))

    unique: list[Path] = []
    for path in result:
        if path not in unique:
            unique.append(path)
    return unique


def find_requirements_for_bot(
    base_dir: str | Path, bot_file: str | Path | None = None
) -> Path:
    """Find an existing bot-specific or application requirements file."""

    candidates = requirements_candidates(base_dir, bot_file)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    # The sibling location is the most useful starting point for the file
    # chooser when a bot-specific file does not exist yet.
    return candidates[0] if bot_file else candidates[-1]


def validate_requirements_file(path: str | Path) -> Path:
    """Validate a requirements file and return its resolved path."""

    raw = Path(str(path)).expanduser()
    if not raw.is_absolute():
        raise DependencyError(
            "The requirements file path must be absolute.", code="relative_path"
        )
    resolved = raw.resolve()
    if not resolved.exists():
        raise DependencyError(
            f"The requirements file does not exist: {resolved}", code="missing_file"
        )
    if not resolved.is_file():
        raise DependencyError(
            f"The requirements path is not a regular file: {resolved}", code="not_file"
        )
    if not os.access(resolved, os.R_OK):
        raise DependencyError(
            f"The requirements file is not readable: {resolved}", code="unreadable"
        )
    return resolved


def is_virtual_environment() -> bool:
    """Return True when BotDeck itself runs inside a virtual environment."""

    return sys.prefix != sys.base_prefix or bool(getattr(sys, "real_prefix", None))


def externally_managed_marker() -> Path | None:
    """Return the PEP 668 marker for the current interpreter, if present."""

    for key in ("stdlib", "purelib", "platlib"):
        root = sysconfig.get_path(key)
        if not root:
            continue
        marker = Path(root) / "EXTERNALLY-MANAGED"
        if marker.is_file():
            return marker
    return None


def ensure_install_environment(
    executable: str | Path | None = None,
) -> Path:
    """Validate that packages may safely be installed by this process.

    Installation is limited to the running virtual environment. Refusing a
    system interpreter is intentional: it prevents the GUI from silently
    breaking distribution-managed Python installations.
    """

    target = _absolute_path(executable or sys.executable)
    if not target.is_file():
        raise DependencyError(
            f"The Python interpreter does not exist: {target}", code="no_python"
        )
    if not is_virtual_environment():
        marker = externally_managed_marker()
        if marker is not None:
            raise DependencyError(
                "BotDeck is running on a PEP 668 protected system interpreter; "
                f"refusing to install packages ({marker}).",
                code="externally_managed",
            )
        raise DependencyError(
            "BotDeck is not running inside a virtual environment; refusing to "
            "install packages into the system interpreter.",
            code="not_virtualenv",
        )
    if target == _absolute_path(sys.executable):
        try:
            has_pip = importlib.util.find_spec("pip") is not None
        except (ImportError, ValueError):
            has_pip = False
        if not has_pip:
            raise DependencyError(
                "The pip module is not available in this virtual environment.",
                code="pip_missing",
            )
    return target


def build_install_command(
    requirements_path: str | Path, python_executable: str | Path | None = None
) -> list[str]:
    """Build a shell-free python -m pip install -r command."""

    executable = str(_absolute_path(python_executable or sys.executable))
    return [
        executable,
        "-m",
        "pip",
        "install",
        "--disable-pip-version-check",
        "--no-input",
        "--no-color",
        "--progress-bar",
        "off",
        "-r",
        str(Path(requirements_path).expanduser().resolve()),
    ]


def describe_install_command(arguments: list[str]) -> str:
    """Return a copy-pasteable single line description of a command."""

    return shlex.join(str(part) for part in arguments)


class DependencyInstaller(QObject):
    """Run pip in a child process and stream its combined output.

    The process is a direct child of BotDeck. Its output is decoded
    incrementally (pip may emit arbitrary byte sequences), masked before it is
    shown or logged, and never interpreted as HTML. Only one installation may
    run at a time.
    """

    started = Signal()
    output_received = Signal(str)
    completed = Signal(bool, int, bool, str)

    def __init__(
        self,
        parent: QObject | None = None,
        python_executable: str | Path | None = None,
    ) -> None:
        super().__init__(parent)
        self._executable = _absolute_path(python_executable or sys.executable)
        self._process = QProcess(self)
        self._process.setProcessChannelMode(
            QProcess.ProcessChannelMode.MergedChannels
        )
        self._process.readyReadStandardOutput.connect(self._read_output)
        self._process.started.connect(self._on_started)
        self._process.finished.connect(self._on_finished)
        self._process.errorOccurred.connect(self._on_error)
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._active = False
        self._cancelled = False
        self._completed = False
        self._requirements: Path | None = None
        self._exit_code = -1

    # -------------------------------------------------------------- properties
    @property
    def is_running(self) -> bool:
        return self._active

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    @property
    def requirements_path(self) -> Path | None:
        return self._requirements

    @property
    def python_executable(self) -> Path:
        return self._executable

    @property
    def exit_code(self) -> int:
        return self._exit_code

    # ---------------------------------------------------------------- lifecycle
    def start(self, requirements_path: str | Path) -> None:
        """Start an installation, raising DependencyError if unsafe."""

        if self.is_running:
            raise DependencyError(
                "A dependency installation is already running.", code="busy"
            )
        requirements = validate_requirements_file(requirements_path)
        executable = ensure_install_environment(self._executable)
        arguments = build_install_command(requirements, executable)

        self._requirements = requirements
        self._cancelled = False
        self._completed = False
        self._exit_code = -1
        self._decoder.reset()
        self._active = True

        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("PIP_DISABLE_PIP_VERSION_CHECK", "1")
        environment.insert("PIP_NO_INPUT", "1")
        environment.insert("PIP_PROGRESS_BAR", "off")
        environment.insert("PIP_NO_COLOR", "1")
        environment.insert("NO_COLOR", "1")
        environment.insert("PYTHONIOENCODING", "utf-8")
        environment.insert("PYTHONUNBUFFERED", "1")
        self._process.setProcessEnvironment(environment)
        self._process.setWorkingDirectory(str(requirements.parent))

        logger.info(
            "Installing Python dependencies from %s with %s",
            requirements,
            executable,
        )
        self._process.start(str(executable), arguments[1:])

    def cancel(self) -> bool:
        """Ask the running pip process to stop; force-kill it after a grace."""

        if not self.is_running:
            return False
        self._cancelled = True
        logger.info("Cancelling dependency installation")
        if self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.terminate()
            QTimer.singleShot(TERMINATION_GRACE_MS, self._force_kill)
        else:
            self._complete(False, -1, "")
        return True

    def shutdown(self) -> None:
        """Stop the child process without emitting completion signals.

        Called while the application is quitting. Waiting briefly prevents an
        orphaned pip process from continuing to modify the environment after
        the GUI has disappeared.
        """

        self._completed = True
        if self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.terminate()
            if not self._process.waitForFinished(1500):
                self._process.kill()
                self._process.waitForFinished(1000)
        self._active = False

    # ------------------------------------------------------------------ process
    def _on_started(self) -> None:
        self.started.emit()

    def _read_output(self) -> None:
        data = bytes(self._process.readAllStandardOutput())
        if not data:
            return
        text = self._decoder.decode(data)
        if text:
            self.output_received.emit(mask_text(text))

    def _flush_output(self) -> None:
        tail = self._decoder.decode(b"", final=True)
        self._decoder.reset()
        if tail:
            self.output_received.emit(mask_text(tail))

    def _on_finished(
        self, exit_code: int, exit_status: QProcess.ExitStatus
    ) -> None:
        self._read_output()
        self._flush_output()
        success = (
            exit_status == QProcess.ExitStatus.NormalExit
            and exit_code == 0
            and not self._cancelled
        )
        self._complete(success, exit_code, "")

    def _on_error(self, error: QProcess.ProcessError) -> None:
        if error != QProcess.ProcessError.FailedToStart:
            return
        self._flush_output()
        message = self._process.errorString() or "The process could not be started."
        self._complete(False, -1, message)

    def _force_kill(self) -> None:
        if not self._active:
            return
        if self._process.state() != QProcess.ProcessState.NotRunning:
            logger.warning("pip did not stop in time; killing the process")
            self._process.kill()

    def _complete(self, success: bool, exit_code: int, error: str) -> None:
        if self._completed:
            return
        self._completed = True
        self._active = False
        self._exit_code = exit_code
        self._flush_output()
        if success:
            logger.info("Dependency installation completed successfully")
        elif self._cancelled:
            logger.info("Dependency installation was cancelled")
        else:
            logger.warning(
                "Dependency installation failed (exit code %s): %s",
                exit_code,
                error or "see output above",
            )
        self.completed.emit(bool(success), int(exit_code), bool(self._cancelled), error)