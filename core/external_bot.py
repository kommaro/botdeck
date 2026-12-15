"""Adapters for conventional discord.py/disnake bots.

BotDeck normally expects a class derived from core.base_bot.BaseBot.
Many existing bots are instead a discord.Client or commands.Bot subclass with
their own main().  The adapter in this module lets BotDeck supervise such a bot
without changing its source: the worker supplies the token, owns the process,
and calls start()/close() on the client.
"""

from __future__ import annotations

import inspect
import sys
from collections.abc import Mapping
from typing import Any

from .base_bot import BaseBot
from .bot_token import resolve_bot_token
from .security import register_secret

#: Top-level packages whose client classes are understood by the adapter.
_DISCORD_PACKAGE_ROOTS = frozenset({"discord", "disnake"})

#: Names used by discord.py/disnake for the actual gateway client.
_DISCORD_CLIENT_NAMES = frozenset(
    {
        "AutoShardedBot",
        "AutoShardedClient",
        "AutoShardedInteractionBot",
        "Bot",
        "Client",
        "InteractionBot",
    }
)


def external_platform(bot_class: type[Any]) -> str | None:
    """Return the platform for a conventional Discord client subclass.

    Detection deliberately uses the class MRO instead of importing discord.py
    or disnake.  The worker may be running a bot that uses either library, and
    neither is a hard BotDeck dependency.  None means the class is not a
    recognised framework client.
    """

    if not isinstance(bot_class, type):
        return None
    try:
        mro = bot_class.__mro__
    except AttributeError:
        return None
    for base in mro:
        module = str(getattr(base, "__module__", ""))
        root = module.split(".", 1)[0]
        if root in _DISCORD_PACKAGE_ROOTS and base.__name__ in _DISCORD_CLIENT_NAMES:
            return "discord"
    return None


def is_external_discord_bot(bot_class: type[Any]) -> bool:
    """Whether bot_class can be supervised by wrap_external_bot()."""

    if not isinstance(bot_class, type) or issubclass(bot_class, BaseBot):
        return False
    if external_platform(bot_class) is None:
        return False
    return callable(getattr(bot_class, "start", None)) and callable(
        getattr(bot_class, "close", None)
    )


def _guild_payload(guild: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": str(getattr(guild, "id", "")),
        "name": str(getattr(guild, "name", "")),
    }
    member_count = getattr(guild, "member_count", None)
    if isinstance(member_count, int):
        payload["member_count"] = member_count
    owner = getattr(guild, "owner", None)
    if owner is not None:
        payload["owner"] = str(getattr(owner, "name", owner))
    elif getattr(guild, "owner_id", None) is not None:
        payload["owner"] = str(guild.owner_id)
    return payload


def _command_catalog(client: Any) -> tuple[tuple[str, ...], dict[str, dict[str, str]]]:
    """Build a Commands-tab catalogue from a live client object."""

    groups: dict[str, dict[str, str]] = {}

    def add(command: Any, default_group: str) -> None:
        cog = getattr(command, "cog", None)
        group = str(
            getattr(cog, "qualified_name", None)
            or getattr(getattr(cog, "__class__", None), "__name__", "")
            or default_group
        )
        if group in {"", "type"}:
            group = default_group
        name = str(
            getattr(command, "qualified_name", None)
            or getattr(command, "name", "")
        )
        if not name:
            return
        description = str(getattr(command, "description", "") or "")
        groups.setdefault(group, {})[name] = description

    for command in getattr(client, "application_commands", ()) or ():
        add(command, "Application commands")
    for command in getattr(client, "commands", ()) or ():
        add(command, "Prefix commands")

    if not groups:
        extensions = getattr(client, "extensions", None)
        if isinstance(extensions, Mapping):
            for name in extensions:
                groups.setdefault(str(name), {})

    cogs = tuple(sorted(groups))
    return cogs, {cog: dict(groups[cog]) for cog in cogs}


def wrap_external_bot(client_class: type[Any]) -> type[BaseBot]:
    """Create a BaseBot adapter around a framework client class.

    The adapter constructs the client without arguments.  Bots that require
    constructor arguments should provide a small BaseBot wrapper instead.
    """

    platform = external_platform(client_class)
    if platform is None or not is_external_discord_bot(client_class):
        raise TypeError(f"{client_class!r} is not a supported external Discord bot")

    adapter_client_class = client_class
    adapter_platform = platform

    class ExternalBotAdapter(BaseBot):
        """Supervise an unmodified discord.py/disnake client."""

        platform = adapter_platform
        requires_token = True
        external = True

        def __init__(
            self,
            config: Mapping[str, Any],
            logger: Any,
            emit_event: Any = None,
            token: str | None = None,
        ) -> None:
            super().__init__(config, logger, emit_event, token)
            self._client = adapter_client_class()
            self._closed = False
            self._refresh_catalog()

        @property
        def client(self) -> Any:
            """The wrapped framework client, exposed for diagnostics/tests."""

            return self._client

        def _refresh_catalog(self) -> None:
            cogs, commands = _command_catalog(self._client)
            self.cogs = cogs
            self.commands = commands
            self.handlers = ()

        async def run(self) -> None:
            if not self.token and str(self.config.get("token_source") or "") == "bot":
                # The worker normally resolves this already.  Keep a fallback
                # here for embedders that construct the adapter directly.
                module = sys.modules.get(adapter_client_class.__module__)
                resolution = resolve_bot_token(module, self.logger)
                if resolution is not None:
                    self.token = resolution.token
                    register_secret(self.token)
            if not self.token:
                if str(self.config.get("token_source") or "") == "bot":
                    raise RuntimeError(
                        "Bot code did not provide a token. Define "
                        "BOTDECK_TOKEN_PROVIDER or get_token()/load_token() in "
                        "the bot entry module."
                    )
                raise RuntimeError("A bot token is required to start this bot")
            self.logger.info(
                "Starting external %s bot %s", self.platform, adapter_client_class.__name__
            )
            await self._client.start(self.token)

        async def shutdown(self) -> None:
            if self._closed:
                return
            self._closed = True
            close = getattr(self._client, "close", None)
            if not callable(close):
                return
            try:
                result = close()
                if inspect.isawaitable(result):
                    await result
            except Exception:
                self.logger.exception("Could not close external bot client")

        def control_guilds(self, payload: Mapping[str, Any]) -> dict[str, Any]:
            guilds = [
                _guild_payload(guild)
                for guild in (getattr(self._client, "guilds", ()) or ())
            ]
            return {"guilds": guilds}

        async def control_leave_guild(
            self, payload: Mapping[str, Any]
        ) -> dict[str, Any]:
            guild_id = str(payload.get("guild_id") or "")
            if not guild_id:
                raise ValueError("guild_id is required")
            for guild in getattr(self._client, "guilds", ()) or ():
                if str(getattr(guild, "id", "")) != guild_id:
                    continue
                name = str(getattr(guild, "name", guild_id))
                result = guild.leave()
                if inspect.isawaitable(result):
                    await result
                self.emit_event(
                    "guild_left",
                    guild_id=guild_id,
                    message=f"Left guild {name}",
                )
                return {"guild_id": guild_id, "left": True}
            raise ValueError(f"Unknown guild id: {guild_id}")

        def describe(self) -> dict[str, Any]:
            data = super().describe()
            data["external"] = True
            data["source_class"] = (
                f"{adapter_client_class.__module__}.{adapter_client_class.__qualname__}"
            )
            return data

    ExternalBotAdapter.__name__ = f"{adapter_client_class.__name__}Adapter"
    ExternalBotAdapter.__qualname__ = ExternalBotAdapter.__name__
    ExternalBotAdapter.__module__ = __name__
    ExternalBotAdapter.__doc__ = (
        f"BotDeck adapter around {adapter_client_class.__qualname__}."
    )
    return ExternalBotAdapter
