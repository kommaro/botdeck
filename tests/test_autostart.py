"""XDG autostart tests; nothing is written outside the temporary home."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from core.autostart import (
    AutostartError,
    build_desktop_entry,
    desktop_file_path,
    is_autostart_enabled,
    set_autostart,
)


def test_desktop_entry_contents(tmp_path: Path) -> None:
    script = tmp_path / "100% bot.py"
    script.write_text("print('hi')\n", encoding="utf-8")
    entry = build_desktop_entry(script, sys.executable, "BotDeck Test")
    assert entry.startswith("[Desktop Entry]\n")
    assert "Name=BotDeck Test" in entry
    assert f"Path={tmp_path}" in entry
    assert '100%% bot.py"' in entry
    assert "X-GNOME-Autostart-enabled=true" in entry
    assert entry.endswith("\n")


def test_enable_and_disable_autostart(tmp_path: Path) -> None:
    script = tmp_path / "main.py"
    script.write_text("print('hi')\n", encoding="utf-8")
    xdg = tmp_path / "xdg"
    path = set_autostart(
        True,
        script,
        python_executable=sys.executable,
        xdg_config_home=xdg,
    )
    assert path == desktop_file_path(xdg_config_home=xdg)
    assert path.is_file()
    assert is_autostart_enabled(xdg_config_home=xdg)
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o644
    set_autostart(False, script, xdg_config_home=xdg)
    assert not path.exists()
    assert not is_autostart_enabled(xdg_config_home=xdg)
    # Disabling twice stays a no-op.
    set_autostart(False, script, xdg_config_home=xdg)


def test_missing_script_rejected(tmp_path: Path) -> None:
    with pytest.raises(AutostartError):
        set_autostart(True, tmp_path / "missing.py", xdg_config_home=tmp_path)


def test_non_python_script_rejected(tmp_path: Path) -> None:
    script = tmp_path / "main.sh"
    script.write_text("#!/bin/sh\n", encoding="utf-8")
    with pytest.raises(AutostartError):
        set_autostart(True, script, xdg_config_home=tmp_path)
