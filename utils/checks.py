from typing import cast

import discord
from discord.ext import commands
from discord.utils import get_or_fetch

from .bot import Bot
from .classes import InsufficientPermission
from .enums import SettingsEnum


def _has_fallback_admin_perms(member: discord.Member) -> bool:
    perms = member.guild_permissions
    return perms.administrator or perms.manage_guild


def is_team():
    """
    Decorator to check if the member executing the command has the configured team role.
    If no team role is set, it falls back to checking administrator or manage_guild permissions.
    """

    async def predicate(ctx: discord.ApplicationContext) -> bool:
        if ctx.guild is None or not isinstance(ctx.author, discord.Member):
            raise InsufficientPermission("This command can only be used in a server.")

        client = cast(Bot, ctx.bot)
        team_role = await client.db.get_setting(setting=SettingsEnum.TeamRole, guild=ctx.guild)
        if team_role is None:
            if _has_fallback_admin_perms(ctx.author):
                return True
            raise InsufficientPermission(
                "You need to be an administrator or have the manage_guild permission to execute this command."
            )

        role = await get_or_fetch(ctx.guild, discord.Role, team_role.value, default=None)
        if role is None:
            raise InsufficientPermission("The team role is not set up correctly. Please contact the guild owner!")

        if role in ctx.author.roles:
            return True

        raise InsufficientPermission("You do not have the required team role to execute this command.")

    return commands.check(predicate)  # type: ignore[arg-type]
