"""XDG autostart helpers (no sudo, no system-wide changes)."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

APP_ID = "botdeck"
DESKTOP_FILENAME = "botdeck.desktop"


class AutostartError(RuntimeError):
    """Raised when the per-user XDG autostart file cannot be managed."""


def config_home(xdg_config_home: str | Path | None = None) -> Path:
    if xdg_config_home is not None:
        return Path(xdg_config_home).expanduser()
    env = os.environ.get("XDG_CONFIG_HOME")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".config"


def desktop_file_path(
    app_id: str = APP_ID, xdg_config_home: str | Path | None = None
) -> Path:
    return config_home(xdg_config_home) / "autostart" / f"{app_id}.desktop"


def _quote_exec_arg(value: str | Path) -> str:
    """Quote one Exec argument according to the Desktop Entry specification."""

    text = str(value)
    # Percent signs are field codes in desktop files.
    text = text.replace("%", "%%")
    text = text.replace(chr(92), chr(92) * 2)
    text = text.replace('"', chr(92) + '"')
    text = text.replace(chr(96), chr(92) + chr(96))
    text = text.replace("$", chr(92) + "$")
    return f'"{text}"'


def build_desktop_entry(
    main_script: str | Path,
    python_executable: str | Path | None = None,
    display_name: str = "BotDeck",
    app_id: str = APP_ID,
) -> str:
    script = Path(main_script).expanduser().resolve()
    python = Path(python_executable or sys.executable).expanduser().resolve()
    workdir = script.parent
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.0",
        f"Name={display_name}",
        "Comment=Discord and Telegram bot manager",
        f"Exec={_quote_exec_arg(python)} {_quote_exec_arg(script)}",
        f"Path={workdir}",
        "Terminal=false",
        "StartupNotify=false",
        "X-GNOME-Autostart-enabled=true",
        "Categories=Utility;",
        f"X-BotDeck-AppId={app_id}",
        "",
    ]
    return "\n".join(lines)


def _atomic_write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    temporary_path = Path(temporary)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary_path, mode)
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def set_autostart(
    enabled: bool,
    main_script: str | Path,
    python_executable: str | Path | None = None,
    display_name: str = "BotDeck",
    app_id: str = APP_ID,
    xdg_config_home: str | Path | None = None,
) -> Path:
    """Create or remove the current user's autostart desktop entry.

    Returns the path of the desktop entry. Removing a file that is already
    absent is a successful no-op.
    """

    path = desktop_file_path(app_id, xdg_config_home)
    try:
        if not enabled:
            path.unlink(missing_ok=True)
            return path
        script = Path(main_script).expanduser().resolve()
        if not script.is_file():
            raise AutostartError(f"main script not found: {script}")
        if script.suffix != ".py":
            raise AutostartError(f"main script must be a .py file: {script}")
        _atomic_write(
            path,
            build_desktop_entry(script, python_executable, display_name, app_id),
        )
        return path
    except OSError as exc:
        raise AutostartError(str(exc)) from exc


def is_autostart_enabled(
    app_id: str = APP_ID, xdg_config_home: str | Path | None = None
) -> bool:
    return desktop_file_path(app_id, xdg_config_home).is_file()
