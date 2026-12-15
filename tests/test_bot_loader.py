"""Dynamic bot loading tests, including failure modes."""

from __future__ import annotations

import asyncio
import logging
import sys
import types
from pathlib import Path

import pytest

import core

from core.bot_loader import (
    BotLoadError,
    load_bot_class,
    prepare_bot_environment,
)


def test_loads_demo_bot(project_root: Path) -> None:
    loaded = load_bot_class(project_root / "bots" / "dummy_discord.py", project_root)
    assert loaded.bot_class.__name__ == "DummyDiscordBot"
    assert loaded.bot_class.platform == "discord"
    assert loaded.bot_class.requires_token is False


def test_loads_sibling_module_from_bot_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "path", list(sys.path))
    helper_name = f"botdeck_helper_{tmp_path.name.replace('-', '_')}"
    (tmp_path / f"{helper_name}.py").write_text(
        "VALUE = 'sibling-ok'\n", encoding="utf-8"
    )
    path = tmp_path / "folder_bot.py"
    path.write_text(
        f"from {helper_name} import VALUE\n"
        "from core.base_bot import BaseBot\n\n"
        "class FolderBot(BaseBot):\n"
        "    platform = 'discord'\n"
        "    requires_token = False\n\n"
        "    async def run(self):\n"
        "        return None\n",
        encoding="utf-8",
    )

    loaded = load_bot_class(path, tmp_path)
    assert loaded.bot_class.__name__ == "FolderBot"
    assert loaded.module.VALUE == "sibling-ok"
    assert sys.path[0] == str(tmp_path.resolve())


def test_worker_environment_uses_bot_folder(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bot_dir = tmp_path / "my-bot"
    bot_dir.mkdir()
    path = bot_dir / "main.py"
    path.write_text("VALUE = 1\n", encoding="utf-8")
    monkeypatch.chdir(project_root)
    monkeypatch.setattr(sys, "path", list(sys.path))

    directory = prepare_bot_environment(path, project_root)

    assert directory == bot_dir.resolve()
    assert Path.cwd() == bot_dir.resolve()
    assert sys.path[0] == str(bot_dir.resolve())


def test_rejects_missing_file(tmp_path: Path) -> None:
    with pytest.raises(BotLoadError):
        load_bot_class(tmp_path / "missing.py", tmp_path)


def test_rejects_module_without_bot_class(tmp_path: Path) -> None:
    path = tmp_path / "plain.py"
    path.write_text("VALUE = 1\n", encoding="utf-8")
    with pytest.raises(BotLoadError):
        load_bot_class(path, tmp_path)


def test_bot_local_core_package_merges_with_botdeck_core(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(core, "__path__", list(core.__path__))
    monkeypatch.delitem(sys.modules, "core.voice", raising=False)
    local_core = tmp_path / "core"
    local_core.mkdir()
    (local_core / "__init__.py").write_text("", encoding="utf-8")
    (local_core / "voice.py").write_text("MARKER = 'voice-ok'\n", encoding="utf-8")
    path = tmp_path / "local_core_bot.py"
    path.write_text(
        "from core.base_bot import BaseBot\n"
        "from core.voice import MARKER\n\n"
        "class LocalCoreBot(BaseBot):\n"
        "    platform = 'discord'\n"
        "    requires_token = False\n\n"
        "    async def run(self):\n"
        "        return None\n",
        encoding="utf-8",
    )

    loaded = load_bot_class(path, tmp_path)

    assert loaded.bot_class.__name__ == "LocalCoreBot"
    assert loaded.module.MARKER == "voice-ok"
    assert load_bot_class(path, tmp_path).module.MARKER == "voice-ok"


def test_wraps_standard_discord_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_discord = types.ModuleType("discord")

    class Client:
        def __init__(self) -> None:
            self.guilds: list[object] = []
            self.started_with: str | None = None
            self.closed = False

        async def start(self, token: str) -> None:
            self.started_with = token

        async def close(self) -> None:
            self.closed = True

    Client.__module__ = "discord"
    fake_discord.Client = Client  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "discord", fake_discord)
    path = tmp_path / "external_bot.py"
    path.write_text(
        "from discord import Client\n\n"
        "class ExternalBot(Client):\n"
        "    async def on_ready(self):\n"
        "        return None\n",
        encoding="utf-8",
    )

    loaded = load_bot_class(path, tmp_path)

    assert loaded.external is True
    assert loaded.bot_class.__name__ == "ExternalBotAdapter"
    bot = loaded.bot_class({}, logging.getLogger("external-test"))
    assert bot.platform == "discord"
    assert bot.requires_token is True
    assert bot.describe()["external"] is True
    assert bot.client.started_with is None

    bot.token = "test-token"
    asyncio.run(bot.run())
    assert bot.client.started_with == "test-token"
    asyncio.run(bot.shutdown())
    assert bot.client.closed is True
    asyncio.run(bot.shutdown())

    guild = types.SimpleNamespace(
        id=42,
        name="Adapter Guild",
        member_count=3,
        owner=types.SimpleNamespace(name="owner"),
        left=False,
    )

    async def leave() -> None:
        guild.left = True

    guild.leave = leave  # type: ignore[attr-defined]
    bot.client.guilds = [guild]
    assert bot.control_guilds({})["guilds"][0]["name"] == "Adapter Guild"
    result = asyncio.run(bot.handle_control("leave_guild", {"guild_id": "42"}))
    assert result == {"ok": True, "data": {"guild_id": "42", "left": True}}
    assert guild.left is True
    missing = asyncio.run(bot.handle_control("leave_guild", {"guild_id": "404"}))
    assert missing["ok"] is False


def test_wraps_standard_client_with_token_from_bot_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_discord = types.ModuleType("discord")

    class Client:
        def __init__(self) -> None:
            self.guilds: list[object] = []
            self.started_with: str | None = None

        async def start(self, token: str) -> None:
            self.started_with = token

        async def close(self) -> None:
            return None

    Client.__module__ = "discord"
    fake_discord.Client = Client  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "discord", fake_discord)
    path = tmp_path / "self_token_bot.py"
    path.write_text(
        "from discord import Client\n\n"
        "def get_token():\n"
        "    return 'bot-code-token'\n\n"
        "class SelfTokenBot(Client):\n"
        "    pass\n",
        encoding="utf-8",
    )

    loaded = load_bot_class(path, tmp_path)
    bot = loaded.bot_class(
        {"token_source": "bot", "token": "ignored-stored-token"},
        logging.getLogger("external-token-test"),
    )
    assert not bot.token
    asyncio.run(bot.run())
    assert bot.client.started_with == "bot-code-token"

    del loaded.module.get_token
    broken = loaded.bot_class(
        {"token_source": "bot"}, logging.getLogger("external-token-test")
    )
    with pytest.raises(RuntimeError, match="Bot code did not provide a token"):
        asyncio.run(broken.run())


def test_rejects_ambiguous_bot_classes(tmp_path: Path) -> None:
    path = tmp_path / "ambiguous.py"
    path.write_text(
        "from core.base_bot import BaseBot\n\n"
        "class First(BaseBot):\n    platform = 'discord'\n\n"
        "class Second(BaseBot):\n    platform = 'telegram'\n",
        encoding="utf-8",
    )
    with pytest.raises(BotLoadError):
        load_bot_class(path, tmp_path)
