"""Offline bot contract tests without a GUI or network."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from core.bot_loader import load_bot_class


def _load(project_root: Path, name: str):
    loaded = load_bot_class(project_root / "bots" / name, project_root)
    return loaded.bot_class({}, logging.getLogger("test"))


def _control(bot, action: str, payload: dict | None = None) -> dict:
    return asyncio.run(bot.handle_control(action, payload or {}))


def test_discord_demo_metadata_and_controls(project_root: Path) -> None:
    bot = _load(project_root, "dummy_discord.py")
    description = bot.describe()
    assert description["platform"] == "discord"
    assert description["requires_token"] is False
    guilds = bot.control_guilds({})["guilds"]
    assert len(guilds) == 3
    result = _control(bot, "guilds")
    assert result["ok"] is True
    removed = _control(bot, "leave_guild", {"guild_id": guilds[0]["id"]})
    assert removed["ok"] is True
    assert len(bot.control_guilds({})["guilds"]) == 2


def test_telegram_demo_refuses_private_leave(project_root: Path) -> None:
    bot = _load(project_root, "dummy_telegram.py")
    description = bot.describe()
    assert description["platform"] == "telegram"
    chats = bot.control_chats({})["chats"]
    assert any(str(chat["id"]) == "42" for chat in chats)
    result = _control(bot, "leave_chat", {"chat_id": "42"})
    assert result["ok"] is False
    assert "private" in result["error"].lower()


def test_unknown_control_action_is_reported(project_root: Path) -> None:
    bot = _load(project_root, "dummy_discord.py")
    result = _control(bot, "no_such_action")
    assert result["ok"] is False


def test_shutdown_finishes_run_loop(project_root: Path) -> None:
    bot = _load(project_root, "dummy_discord.py")

    async def scenario() -> None:
        task = asyncio.create_task(bot.run())
        await asyncio.sleep(0.05)
        await bot.shutdown()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(scenario())
