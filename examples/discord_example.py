"""Real Discord bot example for BotDeck.

Create a Discord application at https://discord.com/developers/applications,
enable the Message Content and Server Members intents, invite the bot, then
add this file in BotDeck and paste the bot token.  BotDeck runs the file in a
separate process; this module only uses the official discord.py library.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Mapping

import discord
from discord.ext import commands as dcommands

from core.base_bot import BaseBot
from core.command_overrides import (
    SidecarError,
    empty_overrides,
    is_command_enabled,
    is_handler_enabled,
    load_sidecar,
    normalize_overrides,
)

BOT_CLASS = "ExampleDiscordBot"

HELP_TEXT = (
    "Commands: !ping, !serverinfo, !kick @member [reason], "
    "!ban @member [reason], !purge <1-100>"
)


def _member_scope(
    guild: discord.Guild | None,
    channel: Any,
    user: Any,
) -> dict[str, Any]:
    """Translate a Discord context into the override scope vocabulary."""

    roles = tuple(
        str(role.id)
        for role in getattr(user, "roles", ())
        if not getattr(role, "is_default", lambda: False)()
    )
    return {
        "guild_id": str(guild.id) if guild is not None else "",
        "channel_id": str(getattr(channel, "id", "") or ""),
        "user_id": str(getattr(user, "id", "") or ""),
        "role_ids": roles,
    }


class General(dcommands.Cog, name="General"):
    """Small utility commands and the passive message/member handlers."""

    def __init__(self, bot: "ExampleDiscordBot") -> None:
        self.bot = bot

    @dcommands.hybrid_command(name="ping", description="Check that the bot is alive")
    async def ping(self, ctx: dcommands.Context) -> None:
        latency = round(self.bot.client.latency * 1000) if self.bot.client else 0
        await ctx.reply(f"Pong. Gateway latency: {latency} ms.")

    @dcommands.hybrid_command(
        name="serverinfo", description="Show basic information about this server"
    )
    async def serverinfo(self, ctx: dcommands.Context) -> None:
        guild = ctx.guild
        if guild is None:
            await ctx.reply("This command only works inside a server.")
            return
        created = guild.created_at.strftime("%Y-%m-%d")
        await ctx.reply(
            f"{guild.name}: {guild.member_count} members, created {created}, "
            f"owner <@{guild.owner_id}>."
        )

    @dcommands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or self.bot.user is None:
            return
        if not self.bot.handler_enabled(
            "on_message", message.guild, message.channel, message.author
        ):
            return
        if self.bot.user in message.mentions:
            await message.reply(
                "Hello. " + HELP_TEXT, mention_author=False
            )

    @dcommands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        if not self.bot.handler_enabled(
            "on_member_join", member.guild, None, member
        ):
            return
        channel = member.guild.system_channel
        if channel is None:
            return
        try:
            await channel.send(f"Welcome to {member.guild.name}, {member.mention}!")
        except discord.HTTPException as exc:
            self.bot.logger.warning("Could not greet %s: %s", member.id, exc)

    @dcommands.Cog.listener()
    async def on_command_error(
        self, ctx: dcommands.Context, error: BaseException
    ) -> None:
        if isinstance(error, dcommands.CommandNotFound):
            return
        if isinstance(error, dcommands.CheckFailure):
            message = str(error) or "You cannot use this command here."
        elif isinstance(error, dcommands.MissingPermissions):
            message = "You do not have permission to use this command."
        elif isinstance(error, dcommands.BotMissingPermissions):
            message = "I do not have the permissions needed for this command."
        elif isinstance(error, dcommands.CommandOnCooldown):
            message = f"Try again in {error.retry_after:.1f} seconds."
        elif isinstance(error, dcommands.MissingRequiredArgument):
            message = f"Missing argument: {error.param.name}."
        elif isinstance(error, dcommands.BadArgument):
            message = "One of the arguments is not valid."
        else:
            self.bot.logger.exception(
                "Unhandled command error in %s", getattr(ctx.command, "name", "?")
            )
            message = "Something went wrong while running that command."
        try:
            await ctx.reply(message, mention_author=False)
        except discord.HTTPException:
            pass


class Moderation(dcommands.Cog, name="Moderation"):
    """Minimal moderation commands that respect Discord permissions."""

    def __init__(self, bot: "ExampleDiscordBot") -> None:
        self.bot = bot

    @dcommands.hybrid_command(name="kick", description="Kick a member")
    @dcommands.has_permissions(kick_members=True)
    @dcommands.bot_has_permissions(kick_members=True)
    async def kick(
        self,
        ctx: dcommands.Context,
        member: discord.Member,
        *,
        reason: str = "No reason given",
    ) -> None:
        if member.id == ctx.author.id:
            await ctx.reply("You cannot kick yourself.", mention_author=False)
            return
        await member.kick(reason=reason)
        await ctx.reply(
            f"Kicked {member}. Reason: {reason}", mention_author=False
        )

    @dcommands.hybrid_command(name="ban", description="Ban a member")
    @dcommands.has_permissions(ban_members=True)
    @dcommands.bot_has_permissions(ban_members=True)
    async def ban(
        self,
        ctx: dcommands.Context,
        member: discord.Member,
        *,
        reason: str = "No reason given",
    ) -> None:
        if member.id == ctx.author.id:
            await ctx.reply("You cannot ban yourself.", mention_author=False)
            return
        await member.ban(reason=reason, delete_message_seconds=0)
        await ctx.reply(
            f"Banned {member}. Reason: {reason}", mention_author=False
        )

    @dcommands.hybrid_command(name="purge", description="Delete recent messages")
    @dcommands.has_permissions(manage_messages=True)
    @dcommands.bot_has_permissions(manage_messages=True)
    async def purge(self, ctx: dcommands.Context, amount: int) -> None:
        if amount < 1 or amount > 100:
            await ctx.reply(
                "Choose a number between 1 and 100.", mention_author=False
            )
            return
        slash = ctx.interaction is not None
        limit = amount if slash else amount + 1
        deleted = await ctx.channel.purge(limit=min(100, limit))
        removed = len(deleted) if slash else max(0, len(deleted) - 1)
        await ctx.reply(
            f"Deleted {removed} messages.",
            mention_author=False,
            delete_after=5,
        )


class ExampleDiscordBot(BaseBot):
    """A production-shaped discord.py bot managed by BotDeck."""

    platform = "discord"
    requires_token = True
    cogs = ("General", "Moderation")
    handlers = ("on_message", "on_member_join")
    commands = {
        "General": {
            "ping": "Check that the bot is alive",
            "serverinfo": "Show basic information about this server",
        },
        "Moderation": {
            "kick": "Kick a member",
            "ban": "Ban a member",
            "purge": "Delete recent messages",
        },
    }
    version = "1.0.0"
    author = "BotDeck"

    def __init__(self, config: Mapping[str, Any], logger: Any, emit_event: Any = None, token: str | None = None) -> None:
        super().__init__(config, logger, emit_event=emit_event, token=token)
        self.prefix = str(self.config.get("command_prefix") or "!")
        self.client: dcommands.Bot | None = None
        self._synced = False
        self.overrides = empty_overrides()
        self._load_overrides()

    @property
    def user(self) -> Any:
        return self.client.user if self.client is not None else None

    def _load_overrides(self) -> None:
        try:
            loaded = load_sidecar(__file__)
        except SidecarError as exc:
            self.logger.warning(
                "Command overrides are unreadable; running with defaults: %s", exc
            )
            loaded = None
        self.overrides = loaded if loaded is not None else empty_overrides()

    def handler_enabled(
        self,
        handler: str,
        guild: discord.Guild | None,
        channel: Any,
        user: Any,
    ) -> bool:
        channel_id = str(getattr(channel, "id", "") or "") or None
        return is_handler_enabled(self.overrides, handler, channel_id)

    async def _check_command(self, ctx: dcommands.Context) -> bool:
        if ctx.command is None:
            return True
        cog = ctx.cog.qualified_name if ctx.cog is not None else "General"
        scope = _member_scope(ctx.guild, ctx.channel, ctx.author)
        if not is_command_enabled(self.overrides, cog, ctx.command.name, scope):
            raise dcommands.CheckFailure(
                "This command is disabled here by the BotDeck override rules."
            )
        return True

    async def _check_interaction(self, interaction: discord.Interaction) -> bool:
        command = interaction.command
        if command is None:
            return True
        binding = getattr(command, "binding", None)
        cog = getattr(binding, "qualified_name", None) or "General"
        scope = _member_scope(
            interaction.guild, interaction.channel, interaction.user
        )
        if not is_command_enabled(self.overrides, cog, command.name, scope):
            message = (
                "This command is disabled here by the BotDeck override rules."
            )
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
            return False
        return True

    async def run(self) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        client = dcommands.Bot(
            command_prefix=self.prefix,
            intents=intents,
            help_command=None,
            case_insensitive=True,
        )
        self.client = client
        client.add_check(self._check_command)
        client.tree.interaction_check = self._check_interaction

        @client.event
        async def on_ready() -> None:
            self.logger.info(
                "Logged in as %s (%s); connected to %s guilds",
                client.user,
                getattr(client.user, "id", "?"),
                len(client.guilds),
            )
            if self._synced:
                return
            self._synced = True
            try:
                synced = await client.tree.sync()
                self.logger.info("Synced %s application commands", len(synced))
            except discord.HTTPException as exc:
                self.logger.warning("Could not sync application commands: %s", exc)

        await client.add_cog(General(self))
        await client.add_cog(Moderation(self))
        self.emit_event("ready", username=str(client.user or ""), guilds=0)
        try:
            await client.start(self.token)
        finally:
            self.logger.info("Discord client stopped")

    async def shutdown(self) -> None:
        client = self.client
        if client is not None and not client.is_closed():
            await client.close()

    async def control_guilds(self) -> dict[str, Any]:
        client = self.client
        if client is None or not client.is_ready():
            return {"guilds": []}
        return {
            "guilds": [
                {
                    "id": str(guild.id),
                    "name": guild.name,
                    "member_count": guild.member_count or 0,
                    "owner_id": str(guild.owner_id),
                }
                for guild in sorted(client.guilds, key=lambda item: item.name.casefold())
            ]
        }

    async def control_leave_guild(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        guild_id = str(payload.get("guild_id") or "")
        client = self.client
        guild = client.get_guild(int(guild_id)) if client and guild_id.isdigit() else None
        if guild is None:
            raise ValueError("The bot is not a member of that guild")
        name = guild.name
        await guild.leave()
        self.emit_event("left_guild", guild_id=guild_id, name=name)
        self.logger.info("Left guild %s (%s)", name, guild_id)
        return {"guild_id": guild_id, "name": name}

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
        info["prefix"] = self.prefix
        return info


__all__ = ["BOT_CLASS", "ExampleDiscordBot", "General", "Moderation"]
