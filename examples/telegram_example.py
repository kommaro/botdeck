"""Real Telegram bot example for BotDeck.

Create a bot with @BotFather, add it to a test group or channel, then add this
file in BotDeck and paste the token.  Telegram only exposes chats the bot has
seen in an update, so the chat list fills in as the bot is used.
"""

from __future__ import annotations

from typing import Any, Mapping

from aiogram import Bot, Dispatcher, F, Router
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import CallbackQuery, ChatMemberUpdated, Message

from core.base_bot import BaseBot
from core.command_overrides import (
    SidecarError,
    empty_overrides,
    is_command_enabled,
    is_handler_enabled,
    load_sidecar,
    normalize_overrides,
)

BOT_CLASS = "ExampleTelegramBot"

HELP_TEXT = (
    "Commands: /start, /ping, /id, /help. "
    "Admins can use /ban as a reply to a member."
)


def _status(value: Any) -> str:
    return str(getattr(value, "value", value) or "")


def _scope(message: Message) -> dict[str, Any]:
    return {
        "guild_id": "",
        "channel_id": str(message.chat.id),
        "user_id": str(message.from_user.id) if message.from_user else "",
        "role_ids": (),
    }


class ExampleTelegramBot(BaseBot):
    """Long-polling aiogram bot with a small command and handler catalog."""

    platform = "telegram"
    requires_token = True
    cogs = ("General", "Admin")
    handlers = ("message", "callback_query", "chat_member")
    commands = {
        "General": {
            "start": "Show a short introduction",
            "ping": "Check that the bot is alive",
            "id": "Show this chat and your user ID",
            "help": "List available commands",
        },
        "Admin": {
            "ban": "Ban the member this message replies to",
        },
    }
    version = "1.0.0"
    author = "BotDeck"

    def __init__(self, config: Mapping[str, Any], logger: Any, emit_event: Any = None, token: str | None = None) -> None:
        super().__init__(config, logger, emit_event=emit_event, token=token)
        self.bot: Bot | None = None
        self.dispatcher: Dispatcher | None = None
        self.overrides = empty_overrides()
        self._chats: dict[str, dict[str, str]] = {}
        self._load_overrides()

    def _load_overrides(self) -> None:
        try:
            loaded = load_sidecar(__file__)
        except SidecarError as exc:
            self.logger.warning(
                "Command overrides are unreadable; running with defaults: %s", exc
            )
            loaded = None
        self.overrides = loaded if loaded is not None else empty_overrides()

    # ------------------------------------------------------------- utilities
    def _remember_chat(self, chat: Any) -> None:
        if chat is None:
            return
        chat_id = str(chat.id)
        title = getattr(chat, "title", None) or getattr(chat, "full_name", None)
        self._chats[chat_id] = {
            "id": chat_id,
            "title": str(title or chat_id),
            "type": _status(getattr(chat, "type", "")) or "unknown",
            "username": str(getattr(chat, "username", "") or ""),
        }

    def _allowed(self, cog: str, command: str, message: Message) -> bool:
        return is_command_enabled(self.overrides, cog, command, _scope(message))

    def _handler_allowed(self, handler: str, chat_id: int | str) -> bool:
        return is_handler_enabled(self.overrides, handler, str(chat_id))

    async def _disabled(self, message: Message) -> None:
        try:
            await message.answer(
                "This command is disabled here by the BotDeck override rules."
            )
        except TelegramAPIError as exc:
            self.logger.warning("Could not send disabled notice: %s", exc)

    async def _is_admin(self, message: Message) -> bool:
        if message.from_user is None or self.bot is None:
            return False
        try:
            member = await self.bot.get_chat_member(
                message.chat.id, message.from_user.id
            )
        except TelegramAPIError as exc:
            self.logger.warning("Could not check admin rights: %s", exc)
            return False
        return _status(member.status) in {
            ChatMemberStatus.CREATOR.value,
            ChatMemberStatus.ADMINISTRATOR.value,
        }

    # -------------------------------------------------------------- handlers
    def _build_router(self) -> Router:
        router = Router(name="botdeck-example")

        @router.message(Command("start"))
        async def start(message: Message) -> None:
            self._remember_chat(message.chat)
            if not self._allowed("General", "start", message):
                await self._disabled(message)
                return
            await message.answer(
                "Hello from a BotDeck-managed example bot. " + HELP_TEXT
            )

        @router.message(Command("ping"))
        async def ping(message: Message) -> None:
            self._remember_chat(message.chat)
            if not self._allowed("General", "ping", message):
                await self._disabled(message)
                return
            await message.answer("Pong. The bot is polling Telegram.")

        @router.message(Command("id"))
        async def show_id(message: Message) -> None:
            self._remember_chat(message.chat)
            if not self._allowed("General", "id", message):
                await self._disabled(message)
                return
            user_id = message.from_user.id if message.from_user else "unknown"
            await message.answer(
                f"Chat ID: {message.chat.id}\nYour user ID: {user_id}"
            )

        @router.message(Command("help"))
        async def help_command(message: Message) -> None:
            self._remember_chat(message.chat)
            if not self._allowed("General", "help", message):
                await self._disabled(message)
                return
            await message.answer(HELP_TEXT)

        @router.message(Command("ban"))
        async def ban(message: Message) -> None:
            self._remember_chat(message.chat)
            if not self._allowed("Admin", "ban", message):
                await self._disabled(message)
                return
            if not await self._is_admin(message):
                await message.answer("Only chat administrators can use this command.")
                return
            target = message.reply_to_message
            if target is None or target.from_user is None:
                await message.answer("Reply to the member you want to ban.")
                return
            if target.from_user.id == message.from_user.id:
                await message.answer("You cannot ban yourself.")
                return
            try:
                await message.bot.ban_chat_member(
                    message.chat.id, target.from_user.id
                )
            except TelegramAPIError as exc:
                await message.answer(f"Telegram refused the ban: {exc.message}")
                return
            self.emit_event(
                "member_banned",
                chat_id=str(message.chat.id),
                user_id=str(target.from_user.id),
            )
            await message.answer(
                f"Banned {target.from_user.full_name} from this chat."
            )

        @router.message(F.text)
        async def on_text(message: Message) -> None:
            self._remember_chat(message.chat)
            if not message.text or message.text.startswith("/"):
                return
            if not self._handler_allowed("message", message.chat.id):
                return
            lowered = message.text.casefold()
            if "hello" in lowered or "привет" in lowered:
                await message.answer(
                    f"Hello, {message.from_user.full_name if message.from_user else 'there'}!"
                )

        @router.callback_query()
        async def on_callback(query: CallbackQuery) -> None:
            if query.message is not None:
                self._remember_chat(query.message.chat)
            if not self._handler_allowed("callback_query", query.message.chat.id if query.message else 0):
                return
            await query.answer("BotDeck received your click")

        @router.my_chat_member()
        async def on_my_chat_member(event: ChatMemberUpdated) -> None:
            self._remember_chat(event.chat)
            old = _status(event.old_chat_member.status)
            new = _status(event.new_chat_member.status)
            if new in {ChatMemberStatus.MEMBER.value, ChatMemberStatus.ADMINISTRATOR.value} and old in {
                ChatMemberStatus.LEFT.value,
                ChatMemberStatus.KICKED.value,
            }:
                try:
                    await event.bot.send_message(
                        event.chat.id,
                        "Thanks for adding me. " + HELP_TEXT,
                    )
                except TelegramAPIError as exc:
                    self.logger.warning("Could not send the greeting: %s", exc)

        @router.chat_member()
        async def on_chat_member(event: ChatMemberUpdated) -> None:
            self._remember_chat(event.chat)
            if not self._handler_allowed("chat_member", event.chat.id):
                return
            old = _status(event.old_chat_member.status)
            new = _status(event.new_chat_member.status)
            if new != ChatMemberStatus.MEMBER.value:
                return
            if old not in {
                ChatMemberStatus.LEFT.value,
                ChatMemberStatus.KICKED.value,
            }:
                return
            try:
                await event.bot.send_message(
                    event.chat.id,
                    f"Welcome, {event.new_chat_member.user.full_name}!",
                )
            except TelegramAPIError as exc:
                self.logger.warning("Could not greet the new member: %s", exc)

        return router

    # ------------------------------------------------------------ lifecycle
    async def run(self) -> None:
        bot = Bot(self.token)
        dispatcher = Dispatcher()
        dispatcher.include_router(self._build_router())
        self.bot = bot
        self.dispatcher = dispatcher
        me = await bot.get_me()
        self.emit_event("ready", username=me.username or "")
        self.logger.info("Logged in as @%s (%s)", me.username, me.id)
        try:
            await dispatcher.start_polling(
                bot,
                handle_signals=False,
                close_bot_session=False,
            )
        finally:
            self.logger.info("Telegram polling stopped")

    async def shutdown(self) -> None:
        dispatcher = self.dispatcher
        if dispatcher is not None:
            try:
                await dispatcher.stop_polling()
            except RuntimeError:
                pass
        bot = self.bot
        if bot is not None:
            await bot.session.close()

    # ------------------------------------------------------------- controls
    async def control_chats(self) -> dict[str, Any]:
        chats = sorted(
            self._chats.values(), key=lambda item: item["title"].casefold()
        )
        return {"chats": chats}

    async def control_leave_chat(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        chat_id = str(payload.get("chat_id") or "")
        info = self._chats.get(chat_id)
        if info is None:
            raise ValueError("The bot has not seen that chat yet")
        if info["type"] == ChatType.PRIVATE.value:
            raise ValueError("A bot cannot leave a private chat")
        if self.bot is None:
            raise ValueError("The bot is not connected")
        try:
            await self.bot.leave_chat(int(chat_id))
        except (TelegramAPIError, ValueError) as exc:
            raise ValueError(f"Telegram refused to leave the chat: {exc}") from exc
        self._chats.pop(chat_id, None)
        self.emit_event("left_chat", chat_id=chat_id, title=info["title"])
        self.logger.info("Left chat %s (%s)", info["title"], chat_id)
        return {"chat_id": chat_id, "title": info["title"]}

    async def control_reload_overrides(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        before = len(self.overrides.get("scopes", []))
        self.overrides = normalize_overrides(payload)
        after = len(self.overrides.get("scopes", []))
        self.logger.info(
            "Reloaded command overrides: %s scope rules (was %s)", after, before
        )
        self.emit_event("overrides_reloaded", scopes=after)
        return {"scopes": after}

    def describe(self) -> dict[str, Any]:
        info = super().describe()
        info["version"] = self.version
        info["author"] = self.author
        return info


__all__ = ["BOT_CLASS", "ExampleTelegramBot"]
