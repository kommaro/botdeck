"""Checks for the real Discord and Telegram reference bots."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from core.base_bot import BaseBot
from core.bot_loader import load_bot_class

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


@pytest.mark.parametrize(
    ("filename", "platform", "cog", "command"),
    [
        ("discord_example.py", "discord", "General", "ping"),
        ("telegram_example.py", "telegram", "General", "ping"),
    ],
)
def test_example_exports_a_complete_bot(
    filename: str, platform: str, cog: str, command: str
) -> None:
    loaded = load_bot_class(EXAMPLES / filename, ROOT)
    bot_class = loaded.bot_class
    assert issubclass(bot_class, BaseBot)
    assert bot_class.platform == platform
    assert bot_class.requires_token is True
    assert cog in bot_class.cogs
    assert command in bot_class.commands[cog]


def test_telegram_example_builds_its_router() -> None:
    loaded = load_bot_class(EXAMPLES / "telegram_example.py", ROOT)
    bot = loaded.bot_class(
        {"id": "telegram-example", "name": "Example"}, logging.getLogger("test")
    )
    router = bot._build_router()
    assert router.name == "botdeck-example"
    assert router.message.handlers
    assert router.callback_query.handlers
    assert router.chat_member.handlers
