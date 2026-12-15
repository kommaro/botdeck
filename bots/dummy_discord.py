"""Offline Discord demo bot.

It never imports discord.py and never touches the network, but it implements
the same contract as a real bot: metadata, a long running loop and control
actions for the Discord guild page.
"""

from __future__ import annotations

import asyncio
from typing import Any, Mapping

from core.base_bot import BaseBot

BOT_CLASS = "DummyDiscordBot"

DEFAULT_GUILDS: tuple[dict[str, Any], ...] = (
    {
        "id": "100000000000000001",
        "name": "BotDeck Demo Guild",
        "member_count": 42,
        "owner": "demo_owner",
    },
    {
        "id": "100000000000000002",
        "name": "Python & Qt",
        "member_count": 128,
        "owner": "qt_fan",
    },
    {
        "id": "100000000000000003",
        "name": "Discord.py Sandbox",
        "member_count": 7,
        "owner": "sandbox_admin",
    },
)


class DummyDiscordBot(BaseBot):
    platform = "discord"
    requires_token = False
    cogs = ("General", "Moderation", "Music")
    handlers = ("on_message", "on_member_join")
    commands = {
        "General": {
            "ping": "Check whether the bot is alive.",
            "help": "Show the command list.",
            "about": "Show build and version information.",
        },
        "Moderation": {
            "kick": "Kick a member (requires permissions).",
            "ban": "Ban a member (requires permissions).",
            "purge": "Delete the last N messages.",
        },
        "Music": {
            "play": "Queue a track from a URL.",
            "skip": "Skip the current track.",
            "stop": "Stop playback and clear the queue.",
        },
    }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._stop = asyncio.Event()
        self._guilds = self._initial_guilds()
        self._ticks = 0

    def _initial_guilds(self) -> list[dict[str, Any]]:
        configured = self.config.get("fake_guilds")
        if isinstance(configured, list) and configured:
            guilds: list[dict[str, Any]] = []
            for item in configured:
                if not isinstance(item, Mapping):
                    continue
                guild_id = str(item.get("id") or "")
                if not guild_id:
                    continue
                guilds.append(
                    {
                        "id": guild_id,
                        "name": str(item.get("name") or "Unnamed guild"),
                        "member_count": int(item.get("member_count") or 0),
                        "owner": str(item.get("owner") or "unknown"),
                    }
                )
            if guilds:
                return guilds
        return [dict(item) for item in DEFAULT_GUILDS]

    async def run(self) -> None:
        self.logger.info(
            "Dummy Discord bot started in offline mode; no token or network is used"
        )
        self.logger.info(
            "Manage %d sample guild(s) from the Discord tab",
            len(self._guilds),
        )
        self.emit_event(
            "ready",
            message="Dummy Discord bot is online (offline demo)",
        )
        try:
            while not self._stop.is_set():
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=5.0)
                except asyncio.TimeoutError:
                    self._ticks += 1
                    if self._ticks % 3 == 0:
                        self.logger.debug(
                            "Dummy Discord heartbeat %d", self._ticks
                        )
        finally:
            self.logger.info("Dummy Discord bot stopped")

    async def shutdown(self) -> None:
        if not self._stop.is_set():
            self._stop.set()
            self.logger.info("Dummy Discord shutdown requested")

    def control_guilds(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        return {"guilds": [dict(item) for item in self._guilds]}

    def control_leave_guild(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        guild_id = str(payload.get("guild_id") or "")
        if not guild_id:
            raise ValueError("guild_id is required")
        for index, guild in enumerate(self._guilds):
            if str(guild.get("id")) == guild_id:
                removed = self._guilds.pop(index)
                self.logger.warning(
                    "Left demo guild %s (%s)",
                    removed.get("name"),
                    guild_id,
                )
                self.emit_event(
                    "guild_left",
                    guild_id=guild_id,
                    message="Left demo guild " + str(removed.get("name")),
                )
                return {"guild_id": guild_id, "left": True}
        raise ValueError("Unknown guild id: " + guild_id)

    def control_reload_overrides(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        scopes = payload.get("scopes")
        handlers = payload.get("handlers")
        self.logger.info(
            "Demo command overrides reloaded: %d scope rule(s), %d handler rule(s)",
            len(scopes) if isinstance(scopes, list) else 0,
            len(handlers) if isinstance(handlers, dict) else 0,
        )
        return {"applied": True}
