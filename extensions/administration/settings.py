from collections.abc import Sequence
from typing import cast

import discord
from discord.ext import commands

from utils import Bot, CustomLogger, Settings, SettingsEnum, checks

REMOVE_SETTING_LABEL = "❌ Remove Setting ❌"
REMOVE_SETTING_VALUE = "__remove__"

CHANNEL_TYPE_BY_SETTING: dict[SettingsEnum, type[discord.abc.GuildChannel]] = {
    SettingsEnum.ModLogChannel: discord.TextChannel,
    SettingsEnum.ModmailChannel: discord.TextChannel,
    SettingsEnum.VerificationChannel: discord.TextChannel,
    SettingsEnum.Join2CreateChannel: discord.VoiceChannel,
    SettingsEnum.AuditLogChannel: discord.TextChannel,
    SettingsEnum.TagesschauChannel: discord.TextChannel,
    SettingsEnum.FeedbackChannel: discord.TextChannel,
}


async def _can_manage_settings(bot: Bot, guild: discord.Guild, member: discord.Member) -> bool:
    if member.guild_permissions.administrator:
        return True
    team_setting = await bot.db.get_setting(SettingsEnum.TeamRole, guild)
    if not isinstance(team_setting, Settings):
        return False
    return any(role.id == team_setting.value for role in member.roles)


def _role_choices(guild: discord.Guild, entered: str, *, allow_default: bool) -> list[discord.OptionChoice]:
    choices: list[discord.OptionChoice] = [discord.OptionChoice(name=REMOVE_SETTING_LABEL, value=REMOVE_SETTING_VALUE)]
    for role in guild.roles:
        if not allow_default and role.is_default():
            continue
        if entered in role.name.lower():
            choices.append(discord.OptionChoice(name=role.name[:100], value=str(role.id)))
            if len(choices) >= 25:
                break
    return choices


def _channel_choices(
    guild: discord.Guild,
    entered: str,
    expected_type: type[discord.abc.GuildChannel],
) -> list[discord.OptionChoice]:
    choices: list[discord.OptionChoice] = [discord.OptionChoice(name=REMOVE_SETTING_LABEL, value=REMOVE_SETTING_VALUE)]
    for channel in guild.channels:
        if not isinstance(channel, expected_type):
            continue
        if entered in channel.name.lower():
            choices.append(discord.OptionChoice(name=channel.name[:100], value=str(channel.id)))
            if len(choices) >= 25:
                break
    return choices


def setting_choices(ctx: discord.AutocompleteContext) -> list[str]:
    """Supplies matching settings from utils/enums.py for commands."""
    entered = (ctx.value or "").lower()
    return sorted(setting.value for setting in SettingsEnum if entered in setting.value.lower())[:25]


async def value_choices(ctx: discord.AutocompleteContext) -> list[discord.OptionChoice]:
    """Responds with ID-based Role or Channel choices for authorized staff."""
    guild = ctx.interaction.guild
    user = ctx.interaction.user
    if guild is None or not isinstance(user, discord.Member):
        return []

    bot = cast(Bot, ctx.bot)
    if not await _can_manage_settings(bot, guild, user):
        return []

    setting_raw: str | None = ctx.options.get("setting")
    if not setting_raw:
        return []

    try:
        db_setting = SettingsEnum(setting_raw)
    except ValueError:
        return []

    if db_setting == SettingsEnum.TeamRole and not user.guild_permissions.administrator:
        return []

    entered = (ctx.value or "").lower()
    if db_setting.value.endswith("Role"):
        return _role_choices(guild, entered, allow_default=db_setting != SettingsEnum.TeamRole)

    expected_type = CHANNEL_TYPE_BY_SETTING.get(db_setting, discord.TextChannel)
    return _channel_choices(guild, entered, expected_type)


def _resolve_role(guild: discord.Guild, value: str) -> discord.Role | None:
    if value.isdigit():
        role = guild.get_role(int(value))
        if role is not None:
            return role
    return discord.utils.find(lambda r: r.name == value, guild.roles)


def _resolve_channel(
    guild: discord.Guild,
    value: str,
    expected_type: type[discord.abc.GuildChannel],
) -> discord.abc.GuildChannel | None:
    channel: discord.abc.GuildChannel | None = None
    if value.isdigit():
        found = guild.get_channel(int(value))
        if isinstance(found, discord.abc.GuildChannel):
            channel = found
    if channel is None:
        channel = discord.utils.find(lambda c: c.name == value and isinstance(c, expected_type), guild.channels)
    if channel is None or not isinstance(channel, expected_type):
        return None
    return channel


class SettingsCog(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)

    @commands.slash_command(
        name="setting", description="Set settings for this guild.", contexts={discord.InteractionContextType.guild}
    )
    @commands.check_any(checks.is_team(), commands.has_guild_permissions(administrator=True))  # type: ignore[arg-type]
    @discord.option(
        autocomplete=setting_choices,
        name="setting",
        description="Select the setting you want to change in this guild.",
        required=True,
    )
    @discord.option(
        autocomplete=value_choices,
        name="value",
        description="The value you want to set the setting to.",
        required=True,
    )
    async def setting(self, ctx: discord.ApplicationContext, setting: str, value: str) -> None:
        if ctx.guild is None or not isinstance(ctx.author, discord.Member):
            await ctx.respond("This command can only be used in a server.", ephemeral=True)
            return

        try:
            db_setting = SettingsEnum(setting)
        except ValueError:
            await ctx.respond("Invalid setting selected.", ephemeral=True)
            return

        if db_setting == SettingsEnum.TeamRole and not ctx.author.guild_permissions.administrator:
            await ctx.respond("Only server administrators can modify the Team Role setting.", ephemeral=True)
            return

        if value in (REMOVE_SETTING_VALUE, REMOVE_SETTING_LABEL):
            await self.client.db.delete_setting(db_setting, ctx.guild)
            await ctx.respond(
                embed=discord.Embed(
                    title="Success",
                    description=f"Removed {db_setting.value}!",
                    color=discord.Color.brand_green(),
                ),
                ephemeral=True,
            )
            return

        target: discord.Role | discord.abc.GuildChannel | None
        if db_setting.value.endswith("Role"):
            target = _resolve_role(ctx.guild, value)
            if target is None:
                await ctx.respond("Could not find the selected role in this server.", ephemeral=True)
                return
            if db_setting == SettingsEnum.TeamRole and target.is_default():
                await ctx.respond("`@everyone` cannot be configured as the Team Role.", ephemeral=True)
                return
        else:
            expected_type = CHANNEL_TYPE_BY_SETTING.get(db_setting, discord.TextChannel)
            target = _resolve_channel(ctx.guild, value, expected_type)
            if target is None:
                await ctx.respond(
                    f"Invalid channel selected. `{db_setting.value}` requires a `{expected_type.__name__}`.",
                    ephemeral=True,
                )
                return

        await self.client.db.update_setting(setting=db_setting, value=target.id, guild=ctx.guild)
        await ctx.respond(
            embed=discord.Embed(
                title="Success",
                description=f"Changed {db_setting.value} to {target.mention}!",
                color=discord.Color.brand_green(),
            ),
            ephemeral=True,
        )

    @commands.slash_command(
        name="settings_show",
        description="Shows the currently configured guild settings.",
        contexts={discord.InteractionContextType.guild},
    )
    @commands.check_any(checks.is_team(), commands.has_guild_permissions(administrator=True))  # type: ignore[arg-type]
    async def settings_show(self, ctx: discord.ApplicationContext) -> None:
        if ctx.guild is None:
            await ctx.respond("This command can only be used in a server.", ephemeral=True)
            return

        embed = discord.Embed(title="Guild Settings", color=discord.Color.dark_orange())
        for enum_value in SettingsEnum:
            setting_value = await self.client.db.get_setting(setting=enum_value, guild=ctx.guild)
            if setting_value is None or isinstance(setting_value, Sequence):
                continue
            embed.add_field(
                name=enum_value.value,
                value=f"<@&{setting_value.value}>"
                if enum_value.value.endswith("Role")
                else f"<#{setting_value.value}>",
                inline=True,
            )
        if not embed.fields:
            embed.description = f"No settings are set, use {self.setting.mention} to set some!"
        await ctx.respond(embed=embed, ephemeral=True)


def setup(client: Bot) -> None:
    client.add_cog(SettingsCog(client))
