"""Bot dialog token-source behavior."""

from __future__ import annotations

from pathlib import Path

from core.config import ConfigManager
from core.i18n import Translator
from ui.dialogs import BotDialog


def _dialog_env(tmp_path: Path, project_root: Path):
    bots = tmp_path / "bots"
    bots.mkdir()
    (bots / "dummy.py").write_text("x = 1\n", encoding="utf-8")
    config = ConfigManager(tmp_path)
    config.load()
    translator = Translator(project_root / "i18n", "ru")
    return config, translator


def test_bot_token_mode_disables_fields_and_preserves_saved_token(
    tmp_path: Path, project_root: Path, qt_app
) -> None:
    config, translator = _dialog_env(tmp_path, project_root)
    dialog = BotDialog(
        None,
        translator,
        config,
        {
            "name": "Self token",
            "platform": "discord",
            "file": "bots/dummy.py",
            "token": "stored-secret",
            "token_env": "DISCORD_BOT_TOKEN",
            "token_source": "bot",
        },
    )

    assert dialog.token_from_bot_check.isChecked()
    assert not dialog.token_edit.isEnabled()
    assert not dialog.token_env_edit.isEnabled()
    assert not dialog.clear_token_check.isEnabled()

    # Clearing is not possible in bot mode, and switching back must not lose
    # the token that is still stored in config.json.
    dialog.clear_token_check.setChecked(True)
    dialog.accept()
    assert dialog.result_values["token_source"] == "bot"
    assert dialog.result_values["token"] == "stored-secret"
    assert dialog.result_values["token_env"] == "DISCORD_BOT_TOKEN"


def test_bot_token_mode_does_not_store_a_newly_typed_token(
    tmp_path: Path, project_root: Path, qt_app
) -> None:
    config, translator = _dialog_env(tmp_path, project_root)
    dialog = BotDialog(None, translator, config)
    assert not dialog.token_from_bot_check.isChecked()
    assert dialog.token_edit.isEnabled()

    dialog.name_edit.setText("Fresh")
    dialog.file_edit.setText("bots/dummy.py")
    dialog.token_edit.setText("typed-secret")
    dialog.token_from_bot_check.setChecked(True)
    dialog.accept()

    assert dialog.result_values["token_source"] == "bot"
    assert dialog.result_values["token"] == ""
