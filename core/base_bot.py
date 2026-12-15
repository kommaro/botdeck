"""Contract implemented by every file in the bots directory.

Bot modules are loaded in a dedicated worker process. They must not import
PySide6 or any GUI module; the only supported integration point is this class.
"""

from __future__ import annotations

import inspect
import logging
from abc import ABC, abstractmethod
from typing import Any, Awaitable, Callable, Mapping

EventCallback = Callable[[str, Mapping[str, Any]], None]


class BaseBot(ABC):
    """Base class for Discord and Telegram bots.

    Subclasses must define platform, cogs/handlers (for the command catalog)
    and implement run(). Optional control_* methods implement GUI actions such
    as listing guilds or leaving a chat.
    """

    platform: str = ""
    requires_token: bool = True
    cogs: tuple[str, ...] = ()
    handlers: tuple[str, ...] = ()
    commands: Mapping[str, Mapping[str, str]] = {}

    def __init__(
        self,
        config: Mapping[str, Any],
        logger: logging.Logger,
        emit_event: EventCallback | None = None,
        token: str | None = None,
    ) -> None:
        self.config = dict(config)
        self.logger = logger
        self.token = token or ""
        self._emit_event_callback = emit_event

    @property
    def bot_id(self) -> str:
        return str(self.config.get("id") or "")

    @property
    def name(self) -> str:
        return str(self.config.get("name") or "Bot")

    def emit_event(self, event: str, **data: Any) -> None:
        if self._emit_event_callback is None:
            return
        try:
            self._emit_event_callback(event, data)
        except Exception:
            self.logger.debug("Could not emit bot event", exc_info=True)

    @abstractmethod
    async def run(self) -> None:
        """Run until shutdown() is called or a fatal error occurs."""

    async def shutdown(self) -> None:
        """Release network resources. Must be safe to call more than once."""

    async def handle_control(
        self, action: str, payload: Mapping[str, Any] | None
    ) -> dict[str, Any]:
        """Handle a request from the GUI.

        Actions are implemented as control_<action> methods. Synchronous and
        asynchronous methods are both accepted.
        """

        payload = dict(payload or {})
        if action == "ping":
            return {"ok": True, "data": {"pong": True}}
        method = getattr(self, f"control_{action}", None)
        if method is None or not callable(method):
            return {"ok": False, "error": f"Unsupported control action: {action}"}
        try:
            result = method(payload)
            if inspect.isawaitable(result):
                result = await result
            return {"ok": True, "data": result}
        except Exception as exc:
            self.logger.exception("Control action %s failed", action)
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def describe(self) -> dict[str, Any]:
        """Return the metadata displayed by the Commands tab."""

        cogs = list(self.cogs)
        commands: dict[str, dict[str, str]] = {}
        for cog in cogs:
            values = self.commands.get(cog, {})
            commands[cog] = {str(key): str(value) for key, value in values.items()}
        return {
            "id": self.bot_id,
            "name": self.name,
            "platform": self.platform,
            "requires_token": bool(self.requires_token),
            "cogs": cogs,
            "handlers": [str(item) for item in self.handlers],
            "commands": commands,
        }


# A conventional export for bot files that want to be explicit.
Bot = BaseBot
