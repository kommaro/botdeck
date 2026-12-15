"""Offline Telegram demo bot using the official Bot API contract.

The demo runs without aiogram and without network access. A real bot file can
use aiogram 3.x and expose the same describe/control surface.
"""

from __future__ import annotations

import asyncio
from typing import Any, Mapping

from core.base_bot import BaseBot

BOT_CLASS = "DummyTelegramBot"

DEFAULT_CHATS: tuple[dict[str, Any], ...] = (
    {
        "id": "-1001234567890",
        "title": "BotDeck Demo Chat",
        "type": "supergroup",
        "username": "botdeck_demo",
    },
    {
        "id": "-1001234567891",
        "title": "Qt & Python News",
        "type": "channel",
        "username": "qt_python_news",
    },
    {
        "id": "42",
        "title": "Demo private chat",
        "type": "private",
        "username": "demo_user",
    },
)


class DummyTelegramBot(BaseBot):
    platform = "telegram"
    requires_token = False
    cogs = ("General",)
    handlers = ("message", "callback_query", "chat_member")
    commands = {
        "General": {
            "start": "Greet the user and show the main menu.",
            "help": "Show available commands.",
            "echo": "Repeat the supplied text.",
        }
    }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._stop = asyncio.Event()
        self._chats = self._initial_chats()
        self._ticks = 0

    def _initial_chats(self) -> list[dict[str, Any]]:
        configured = self.config.get("fake_chats")
        if isinstance(configured, list) and configured:
            chats: list[dict[str, Any]] = []
            for item in configured:
                if not isinstance(item, Mapping):
                    continue
                chat_id = str(item.get("id") or "")
                if not chat_id:
                    continue
                chats.append(
                    {
                        "id": chat_id,
                        "title": str(item.get("title") or "Unnamed chat"),
                        "type": str(item.get("type") or "group"),
                        "username": str(item.get("username") or ""),
                    }
                )
            if chats:
                return chats
        return [dict(item) for item in DEFAULT_CHATS]

    async def run(self) -> None:
        self.logger.info(
            "Dummy Telegram bot started in offline mode; no token or network is used"
        )
        self.logger.info(
            "Telegram shows only chats observed in updates; %d sample chat(s) loaded",
            len(self._chats),
        )
        self.emit_event(
            "ready",
            message="Dummy Telegram bot is online (offline demo)",
        )
        try:
            while not self._stop.is_set():
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=5.0)
                except asyncio.TimeoutError:
                    self._ticks += 1
                    if self._ticks % 3 == 0:
                        self.logger.debug(
                            "Dummy Telegram heartbeat %d", self._ticks
                        )
        finally:
            self.logger.info("Dummy Telegram bot stopped")

    async def shutdown(self) -> None:
        if not self._stop.is_set():
            self._stop.set()
            self.logger.info("Dummy Telegram shutdown requested")

    def control_chats(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        return {"chats": [dict(item) for item in self._chats]}

    def control_leave_chat(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        chat_id = str(payload.get("chat_id") or "")
        if not chat_id:
            raise ValueError("chat_id is required")
        for index, chat in enumerate(self._chats):
            if str(chat.get("id")) != chat_id:
                continue
            if str(chat.get("type")) == "private":
                raise ValueError("A bot cannot leave a private chat")
            removed = self._chats.pop(index)
            self.logger.warning(
                "Left demo chat %s (%s)",
                removed.get("title"),
                chat_id,
            )
            self.emit_event(
                "chat_left",
                chat_id=chat_id,
                message="Left demo chat " + str(removed.get("title")),
            )
            return {"chat_id": chat_id, "left": True}
        raise ValueError("Unknown chat id: " + chat_id)

    def control_reload_overrides(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        chat_filters = payload.get("chat_filters")
        self.logger.info(
            "Demo chat filters reloaded: %d rule(s)",
            len(chat_filters) if isinstance(chat_filters, list) else 0,
        )
        return {"applied": True}
