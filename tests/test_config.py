"""Configuration persistence, validation and recovery tests."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from core.config import ConfigError, ConfigManager


def _config(tmp_path: Path) -> ConfigManager:
    manager = ConfigManager(tmp_path)
    manager.load()
    return manager


def test_default_config_is_created_and_private(tmp_path: Path) -> None:
    manager = _config(tmp_path)
    path = manager.config_path
    assert path.is_file()
    assert manager.app["language"] in {"ru", "en"}
    assert manager.bots == []
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert "app" in raw and "bots" in raw


def test_bot_roundtrip_keeps_unknown_fields(tmp_path: Path) -> None:
    manager = _config(tmp_path)
    added = manager.add_bot(
        {
            "name": "Demo",
            "platform": "discord",
            "file": "bots/dummy_discord.py",
            "fake_guilds": [{"id": "1", "name": "One"}],
            "custom_note": "preserve me",
        }
    )
    assert added["id"]
    assert added["token_env"] == "DISCORD_BOT_TOKEN"
    assert added["auto_restart"] is True
    updated = manager.update_bot(added["id"], name="Renamed")
    assert updated["name"] == "Renamed"
    assert updated["fake_guilds"][0]["name"] == "One"
    assert updated["custom_note"] == "preserve me"
    reloaded = ConfigManager(tmp_path)
    reloaded.load()
    assert reloaded.get_bot(added["id"])["name"] == "Renamed"


def test_token_source_defaults_to_settings_and_validates(tmp_path: Path) -> None:
    manager = _config(tmp_path)
    default = manager.add_bot({"name": "Default", "platform": "discord"})
    assert default["token_source"] == "settings"

    from_bot = manager.add_bot(
        {"name": "Self", "platform": "discord", "token_source": " BOT "}
    )
    assert from_bot["token_source"] == "bot"

    unknown = manager.add_bot(
        {"name": "Odd", "platform": "telegram", "token_source": "vault"}
    )
    assert unknown["token_source"] == "settings"

    reloaded = ConfigManager(tmp_path)
    reloaded.load()
    assert reloaded.get_bot(from_bot["id"])["token_source"] == "bot"


def test_add_bot_generates_unique_ids(tmp_path: Path) -> None:
    manager = _config(tmp_path)
    first = manager.add_bot({"id": "same", "name": "A", "platform": "telegram"})
    second = manager.add_bot({"id": "same", "name": "B", "platform": "telegram"})
    assert first["id"] == "same"
    assert second["id"] != "same"
    assert len({bot["id"] for bot in manager.bots}) == 2


def test_invalid_bot_requires_name_and_platform(tmp_path: Path) -> None:
    manager = _config(tmp_path)
    with pytest.raises(ConfigError):
        manager.add_bot({"name": "", "platform": "discord"})
    with pytest.raises(ConfigError):
        manager.add_bot({"name": "Bad", "platform": "irc"})


def test_duplicate_ids_are_rejected_on_save(tmp_path: Path) -> None:
    manager = _config(tmp_path)
    document = manager.snapshot()
    document["bots"] = [
        {"id": "dup", "name": "A", "platform": "discord"},
        {"id": "dup", "name": "B", "platform": "discord"},
    ]
    with pytest.raises(ConfigError):
        manager.save(document)


def test_unknown_bot_mutations(tmp_path: Path) -> None:
    manager = _config(tmp_path)
    assert manager.remove_bot("missing") is False
    with pytest.raises(ConfigError):
        manager.update_bot("missing", name="Nope")


def test_corrupt_config_recovers_backup_and_quarantines(tmp_path: Path) -> None:
    manager = _config(tmp_path)
    bot = manager.add_bot({"name": "Keep me", "platform": "telegram"})
    manager.update_app(log_level="DEBUG")
    manager.config_path.write_text("{ this is not json", encoding="utf-8")
    recovered = ConfigManager(tmp_path)
    recovered.load()
    assert recovered.last_warning
    assert recovered.get_bot(bot["id"]) is not None
    assert list(tmp_path.glob("config.json.corrupt-*"))


def test_corrupt_config_without_backup_resets(tmp_path: Path) -> None:
    manager = _config(tmp_path)
    manager.backup_path.unlink(missing_ok=True)
    manager.config_path.write_text("not-json", encoding="utf-8")
    recovered = ConfigManager(tmp_path)
    recovered.load()
    assert "reset" in recovered.last_warning.lower()
    assert recovered.bots == []


def test_app_values_are_clamped(tmp_path: Path) -> None:
    manager = _config(tmp_path)
    app = manager.update_app(health_check_interval=9999, stop_timeout=-10)
    assert app["health_check_interval"] <= 300
    assert app["stop_timeout"] >= 1


def test_resolve_paths(tmp_path: Path) -> None:
    manager = _config(tmp_path)
    bot = manager.add_bot({"name": "P", "platform": "discord", "file": "bots/x.py"})
    assert manager.resolve_bot_file(bot) == (tmp_path / "bots" / "x.py").resolve()
    outside = tmp_path.parent / "external-bot.py"
    assert manager.resolve_path(outside) == outside.resolve()
    assert manager.logs_path() == (tmp_path / manager.app["logs_dir"]).resolve()
