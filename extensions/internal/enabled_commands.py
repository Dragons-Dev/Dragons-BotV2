from typing import cast

import discord
from discord import SlashCommandGroup
from discord.ext import commands

from utils import Bot, CommandDisabledError, CustomLogger, is_team

from .repository import EnabledCommandsRepository

PROTECTED_COMMANDS = frozenset({"toggle-command"})


def strip_emoji(command_name: str) -> str:
    if command_name.startswith("🟢 ") or command_name.startswith("🔴 "):
        return command_name[2:]
    return command_name


def _get_toggleable_commands(bot: Bot) -> list[str]:
    return sorted(
        cmd.qualified_name
        for cmd in bot.walk_application_commands()
        if not isinstance(cmd, SlashCommandGroup)
        and cmd.name not in PROTECTED_COMMANDS
        and cmd.qualified_name not in PROTECTED_COMMANDS
    )


async def autocomplete_commands(ctx: discord.AutocompleteContext) -> list[str]:
    bot = cast(Bot, ctx.bot)
    guild = ctx.interaction.guild
    if guild is None:
        return []

    all_commands = _get_toggleable_commands(bot)
    entered = (ctx.value or "").lower()
    candidates = [c for c in all_commands if entered in c.lower()] if entered else all_commands
    candidates = candidates[:25]

    enabled_commands_repo = EnabledCommandsRepository(bot.db.session_maker)
    try:
        disabled = await enabled_commands_repo.get_disabled_commands(guild)
    except Exception as exc:
        bot.logger.critical(f"Error fetching disabled commands list: {exc}")
        return candidates

    return [f"{'🔴' if cmd in disabled else '🟢'} {cmd}" for cmd in candidates]


class EnabledCommands(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)
        self.enabled_commands_repo = EnabledCommandsRepository(self.client.db.session_maker)
        self.client.add_check(self.command_enabled_check)

    def cog_unload(self) -> None:
        self.client.remove_check(self.command_enabled_check)

    async def command_enabled_check(self, ctx: discord.ApplicationContext) -> bool:
        if ctx.guild is None or ctx.command is None:
            return True
        if ctx.command.name in PROTECTED_COMMANDS or ctx.command.qualified_name in PROTECTED_COMMANDS:
            return True
        cmd_enabled = await self.enabled_commands_repo.is_command_enabled(ctx.guild, ctx.command.qualified_name)
        if not cmd_enabled:
            raise CommandDisabledError(f"The command `/{ctx.command.qualified_name}` is disabled in this guild.")
        return True

    @commands.slash_command(
        name="toggle-command",
        description="Toggles whether a command is enabled or disabled",
        contexts={discord.InteractionContextType.guild},
    )
    @is_team()
    @discord.option(
        name="command",
        description="The command to toggle",
        autocomplete=autocomplete_commands,
        required=True,
        parameter_name="cmd",
    )
    async def toggle_command(self, ctx: discord.ApplicationContext, cmd: str) -> None:
        if ctx.guild is None:
            await ctx.respond("This command can only be used in a server.", ephemeral=True)
            return

        command = strip_emoji(cmd).strip()
        if command in PROTECTED_COMMANDS:
            await ctx.respond("The `toggle-command` command cannot be disabled.", ephemeral=True)
            return

        valid_commands = set(_get_toggleable_commands(self.client))
        if command not in valid_commands:
            await ctx.respond(f"Unknown command `{command}`. Please choose a registered command.", ephemeral=True)
            return

        new_state = await self.enabled_commands_repo.toggle_command(ctx.guild, command)
        await ctx.respond(
            f"Command `{'🟢' if new_state else '🔴'} {command}` has been {'enabled' if new_state else 'disabled'}.",
            ephemeral=True,
        )


def setup(client: Bot) -> None:
    client.add_cog(EnabledCommands(client))
