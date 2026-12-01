import asyncio
import enum
from functools import partial
import json
from random import choice
from typing import Any, cast

import discord
from discord import DiscordException, ui
from discord.ext import commands

from utils import Bot, CallbackButton, CustomLogger, Settings, SettingsEnum

from .models import Join2Create as Join2CreateModel
from .repository import Join2CreateRepository

_channel_locks: dict[int, asyncio.Lock] = {}


def _get_channel_lock(channel_id: int) -> asyncio.Lock:
    lock = _channel_locks.get(channel_id)
    if lock is None:
        lock = asyncio.Lock()
        _channel_locks[channel_id] = lock
    return lock


class ButtonEnum(enum.Enum):
    SET_USER_LIMIT = enum.auto()
    CLAIM_OWNERSHIP = enum.auto()
    BAN_ROLE = enum.auto()
    UNBAN_ROLE = enum.auto()
    BAN_USER = enum.auto()
    UNBAN_USER = enum.auto()
    CHANGE_BITRATE = enum.auto()
    RESET_PERMISSIONS = enum.auto()


def _get_overwrite_for_item(
    item: discord.Role | discord.Member,
    *,
    banning: bool,
    team_role_id: int | None,
    derived_overwrites: dict[discord.Role | discord.Member, discord.PermissionOverwrite],
) -> tuple[bool, discord.PermissionOverwrite | None]:
    if team_role_id is not None and getattr(item, "id", None) == team_role_id:
        if banning:
            return True, None
        matching_ow = next((ow for t, ow in derived_overwrites.items() if getattr(t, "id", None) == item.id), None)
        team_ow = (
            discord.PermissionOverwrite.from_pair(*matching_ow.pair())
            if matching_ow is not None
            else discord.PermissionOverwrite()
        )
        team_ow.update(view_channel=True, connect=True, move_members=True)
        return True, team_ow

    if banning:
        return True, discord.PermissionOverwrite.from_pair(
            allow=discord.Permissions.none(),
            deny=discord.Permissions.all(),
        )

    matching_ow = next((ow for t, ow in derived_overwrites.items() if getattr(t, "id", None) == item.id), None)
    if matching_ow is not None:
        return True, matching_ow

    return False, None


async def create_overwrite_from_select(
    *, channel: discord.VoiceChannel, overwrite_items: list[discord.Role | discord.Member], banning: bool, bot: Bot
) -> dict[discord.Member | discord.Role, discord.PermissionOverwrite]:
    permission_overwrites: dict[discord.Member | discord.Role, discord.PermissionOverwrite] = dict(channel.overwrites)
    derived_overwrites: dict[discord.Role | discord.Member, discord.PermissionOverwrite] = {}
    if not banning:
        join2create_repo = Join2CreateRepository(bot.db.session_maker)
        current_join2create = await join2create_repo.get(channel)
        if current_join2create is not None:
            derived_channel = await bot.get_or_fetch(discord.VoiceChannel, current_join2create.derived_channel)
            if isinstance(derived_channel, discord.VoiceChannel):
                derived_overwrites = dict(derived_channel.overwrites)

    team_role_setting = (
        await bot.db.get_setting(setting=SettingsEnum.TeamRole, guild=channel.guild) if channel.guild else None
    )
    team_role_id = team_role_setting.value if isinstance(team_role_setting, Settings) else None

    for o_item in overwrite_items:
        keep, ow = _get_overwrite_for_item(
            o_item,
            banning=banning,
            team_role_id=team_role_id,
            derived_overwrites=derived_overwrites,
        )
        if keep and ow is not None:
            permission_overwrites[o_item] = ow
        elif not keep:
            permission_overwrites.pop(o_item, None)
    return permission_overwrites


def _apply_j2c_permissions(
    overwrites: dict[discord.Role | discord.Member, discord.PermissionOverwrite],
    target: discord.Role | discord.Member,
) -> None:
    existing_target = next((t for t in overwrites if getattr(t, "id", None) == target.id), None)
    if existing_target is not None:
        existing_ow = overwrites[existing_target]
        ow = discord.PermissionOverwrite.from_pair(*existing_ow.pair())
        key = existing_target
    else:
        ow = discord.PermissionOverwrite()
        key = target
    ow.update(view_channel=True, connect=True, move_members=True)
    overwrites[key] = ow


async def _get_team_role(bot: Bot, guild: discord.Guild) -> discord.Role | None:
    team_role_setting = await bot.db.get_setting(setting=SettingsEnum.TeamRole, guild=guild)
    if not isinstance(team_role_setting, Settings):
        return None
    team_role = guild.get_role(team_role_setting.value)
    if team_role is None and hasattr(guild, "get_or_fetch"):
        team_role = await guild.get_or_fetch(discord.Role, team_role_setting.value, default=None)
    return team_role


async def build_join2create_overwrites(
    *,
    derived_overwrites: dict[discord.Role | discord.Member, discord.PermissionOverwrite],
    guild: discord.Guild | None,
    owner: discord.Member | None,
    bot: Bot,
) -> dict[discord.Role | discord.Member, discord.PermissionOverwrite]:
    overwrites = dict(derived_overwrites)

    if guild is not None:
        team_role = await _get_team_role(bot, guild)
        if team_role is not None:
            _apply_j2c_permissions(overwrites, team_role)

    if owner is not None:
        _apply_j2c_permissions(overwrites, owner)

    return overwrites


async def _verify_j2c_owner(
    interaction: discord.Interaction,
) -> tuple[discord.VoiceChannel, Join2CreateModel] | None:
    """Re-verifies at modal submit time that the caller is still in and owns the temporary voice channel."""
    user = interaction.user
    channel = interaction.channel
    if not isinstance(user, discord.Member) or not isinstance(channel, discord.VoiceChannel):
        await interaction.respond("This action can only be used inside a temporary voice channel.", ephemeral=True)
        return None

    if user.voice is None or user.voice.channel != channel:
        await interaction.respond("You must be in this voice channel to change its settings.", ephemeral=True)
        return None

    client = cast(Bot, interaction.client)
    join2create_repo = Join2CreateRepository(client.db.session_maker)
    temp_voice = await join2create_repo.get(channel)
    if temp_voice is None:
        await interaction.respond("This channel is not a temporary voice channel.", ephemeral=True)
        return None

    if user.id != temp_voice.owner_id:
        await interaction.respond(
            f"You are not the owner of this channel. <@{temp_voice.owner_id}> is the owner!",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        return None

    return channel, temp_voice


async def _dispatch_button_action(
    interaction: discord.Interaction,
    next_function: ButtonEnum,
    channel: discord.VoiceChannel,
    temp_voice: Join2CreateModel,
) -> None:
    match next_function:
        case ButtonEnum.SET_USER_LIMIT:
            await interaction.response.send_modal(SetUserLimit())
        case ButtonEnum.CLAIM_OWNERSHIP:
            await transfer_ownership(interaction, channel, temp_voice)
        case ButtonEnum.BAN_ROLE:
            await interaction.response.send_modal(BanRole())
        case ButtonEnum.UNBAN_ROLE:
            await interaction.response.send_modal(UnbanRole())
        case ButtonEnum.BAN_USER:
            await interaction.response.send_modal(BanUser())
        case ButtonEnum.UNBAN_USER:
            await interaction.response.send_modal(UnbanUser())
        case ButtonEnum.CHANGE_BITRATE:
            max_kbps = int(interaction.guild.bitrate_limit / 1000) if interaction.guild else 96
            await interaction.response.send_modal(ChangeBitRate(max_kbps))
        case ButtonEnum.RESET_PERMISSIONS:
            await reset_permission(interaction, channel, temp_voice)
        case _:
            raise DiscordException(f"Unknown modal function: {next_function}")


async def _next_button_func(interaction: discord.Interaction, next_function: ButtonEnum) -> None:
    """Gate function that validates the user can use the button before dispatching to a modal or action."""
    if interaction is None or interaction.user is None:
        raise DiscordException("Interaction triggered without interaction context.")

    if not isinstance(interaction.user, discord.Member):
        raise DiscordException("Interaction triggered out of guild context.")

    if not interaction.user.voice or not isinstance(interaction.user.voice.channel, discord.VoiceChannel):
        await interaction.respond("You must be in the voice channel to change its settings.", ephemeral=True)
        return

    channel = interaction.user.voice.channel
    if channel != interaction.channel:
        await interaction.respond("You must be in the same channel to change its settings.", ephemeral=True)
        return

    client = cast(Bot, interaction.client)
    join2create_repo = Join2CreateRepository(client.db.session_maker)
    temp_voice = await join2create_repo.get(channel)
    if temp_voice is None:
        await interaction.respond("This channel is not a temporary voice channel.", ephemeral=True)
        return

    if next_function != ButtonEnum.CLAIM_OWNERSHIP and interaction.user.id != temp_voice.owner_id:
        await interaction.respond(
            f"You are not the owner of this channel <@{temp_voice.owner_id}> is the owner!",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        return

    await _dispatch_button_action(interaction, next_function, channel, temp_voice)


class SetUserLimit(ui.DesignerModal):
    def __init__(self) -> None:
        super().__init__(title="Set user limit")
        self.add_item(
            ui.Label("Set member limit").set_input_text(placeholder="0-99"),
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        verified = await _verify_j2c_owner(interaction)
        if verified is None:
            return
        channel, _ = verified

        label = cast(ui.Label, self.children[0])
        component = cast(ui.InputText, label.item)
        try:
            if component.value is None:
                raise ValueError
            parsed_limit = int(component.value)
            if parsed_limit < 0 or parsed_limit > 99:
                raise ValueError
        except ValueError:
            await interaction.respond("Please enter a valid number between 0-99 (0 is unlimited).", ephemeral=True)
            return

        new_limit: int | None = None if parsed_limit == 0 else parsed_limit
        actor_name = interaction.user.global_name if interaction.user else "Unknown"
        async with _get_channel_lock(channel.id):
            try:
                await channel.edit(
                    user_limit=new_limit or 0,
                    reason=f"[J2C] {actor_name} changed user limit to {new_limit or 'no limit'}.",
                )
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                await interaction.respond("Failed to update channel user limit.", ephemeral=True)
                return

        await interaction.respond(f"Changed user limit to {new_limit or 'no limit'}.", ephemeral=True)


def _get_target_overwrite(
    channel: discord.VoiceChannel,
    target: discord.Member | discord.Role,
) -> discord.PermissionOverwrite:
    if hasattr(channel, "overwrites_for"):
        ow = channel.overwrites_for(cast(Any, target))
        if isinstance(ow, discord.PermissionOverwrite):
            return discord.PermissionOverwrite.from_pair(*ow.pair())
    existing = next((t for t in getattr(channel, "overwrites", {}) if getattr(t, "id", None) == target.id), None)
    if existing is not None:
        return discord.PermissionOverwrite.from_pair(*channel.overwrites[existing].pair())
    return discord.PermissionOverwrite()


def _get_derived_owner_overwrite(
    derived_channel: discord.VoiceChannel | None,
    previous_owner_id: int,
    prev_target: discord.Member,
) -> discord.PermissionOverwrite | None:
    if not derived_channel:
        return None
    derived_overwrites = getattr(derived_channel, "overwrites", {})
    has_derived_ow = any(getattr(t, "id", None) == previous_owner_id for t in derived_overwrites)
    if not has_derived_ow:
        return None
    if hasattr(derived_channel, "overwrites_for"):
        ow = derived_channel.overwrites_for(cast(Any, prev_target))
        if isinstance(ow, discord.PermissionOverwrite):
            return discord.PermissionOverwrite.from_pair(*ow.pair())
    prev_ow = next(
        (ow for t, ow in derived_overwrites.items() if getattr(t, "id", None) == previous_owner_id),
        None,
    )
    return discord.PermissionOverwrite.from_pair(*prev_ow.pair()) if prev_ow is not None else None


async def _cleanup_previous_owner_permissions(
    *,
    channel: discord.VoiceChannel,
    previous_owner_id: int,
    derived_channel_id: int,
    bot: Bot,
) -> None:
    if not channel.guild:
        return

    prev_target: discord.Member | None = channel.guild.get_member(previous_owner_id)
    if prev_target is None and hasattr(channel.guild, "fetch_member"):
        try:
            prev_target = await channel.guild.fetch_member(previous_owner_id)
        except (discord.NotFound, discord.HTTPException):
            prev_target = None

    if prev_target is None:
        return

    derived_channel = await bot.get_or_fetch(discord.VoiceChannel, derived_channel_id)
    new_ow = _get_derived_owner_overwrite(
        derived_channel if isinstance(derived_channel, discord.VoiceChannel) else None,
        previous_owner_id,
        prev_target,
    )

    try:
        await channel.set_permissions(prev_target, overwrite=new_ow)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        pass


async def transfer_ownership(
    interaction: discord.Interaction,
    channel: discord.VoiceChannel,
    temp_voice: Join2CreateModel,
) -> None:
    """Transfers ownership of the temporary voice channel to the interaction user."""
    user = interaction.user
    if not isinstance(user, discord.Member):
        await interaction.respond("This action can only be used in a server.", ephemeral=True)
        return

    async with _get_channel_lock(channel.id):
        if user.id == temp_voice.owner_id:
            await interaction.respond("You are already the owner of this channel.", ephemeral=True)
            return

        if temp_voice.owner_id in [m.id for m in channel.members]:
            await interaction.respond("The owner of this channel is still in the channel.", ephemeral=True)
            return

        client = cast(Bot, interaction.client)
        owner_ow = _get_target_overwrite(channel, user)
        owner_ow.update(view_channel=True, connect=True, move_members=True)
        try:
            await channel.set_permissions(user, overwrite=owner_ow)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
            logger = CustomLogger("Join2Create/VoiceBoard", client.boot_time)
            logger.error(f"Failed to set permissions for new owner {user.id}: {exc}")
            await interaction.respond(
                "Failed to update channel permissions. Ownership was not transferred.", ephemeral=True
            )
            return

        join2create_repo = Join2CreateRepository(client.db.session_maker)
        await join2create_repo.update(channel, user)

        await _cleanup_previous_owner_permissions(
            channel=channel,
            previous_owner_id=temp_voice.owner_id,
            derived_channel_id=temp_voice.derived_channel,
            bot=client,
        )

        if interaction.message:
            try:
                await interaction.message.edit(view=VoiceBoard(client=client, voice_owner=user))
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                pass
        await interaction.respond(f"You are now the owner of {channel.name}.", ephemeral=True)


class BanRole(ui.DesignerModal):
    def __init__(self) -> None:
        super().__init__(title="Ban Role")
        self.add_item(
            ui.Label(
                "Select roles to ban",
                ui.Select(
                    select_type=discord.ComponentType.role_select, placeholder="Select a role to ban", max_values=10
                ),
            )
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        verified = await _verify_j2c_owner(interaction)
        if verified is None:
            return
        channel, _ = verified

        label = cast(ui.Label, self.children[0])
        select = cast(ui.Select, label.item)
        selected_roles = cast(list[discord.Role], list(select.values or []))
        if not selected_roles:
            return

        client = cast(Bot, interaction.client)
        team_role_setting = (
            await client.db.get_setting(setting=SettingsEnum.TeamRole, guild=interaction.guild)
            if interaction.guild
            else None
        )
        if isinstance(team_role_setting, Settings):
            selected_roles = [role for role in selected_roles if role.id != team_role_setting.value]
            if not selected_roles:
                await interaction.respond("The team role cannot be banned.", ephemeral=True)
                return

        async with _get_channel_lock(channel.id):
            overwrites = await create_overwrite_from_select(
                channel=channel,
                overwrite_items=cast(list[discord.Role | discord.Member], selected_roles),
                banning=True,
                bot=client,
            )
            try:
                await channel.edit(overwrites=overwrites)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                await interaction.respond("Failed to update channel permissions.", ephemeral=True)
                return

        await interaction.respond(
            f"Banned {'\n'.join([role.mention for role in selected_roles])} from {channel.mention}.",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )


class UnbanRole(ui.DesignerModal):
    def __init__(self) -> None:
        super().__init__(title="Unban Role")
        self.add_item(
            ui.Label(
                "Select roles to unban",
                ui.Select(
                    select_type=discord.ComponentType.role_select, placeholder="Select a role to unban", max_values=10
                ),
            )
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        verified = await _verify_j2c_owner(interaction)
        if verified is None:
            return
        channel, _ = verified

        label = cast(ui.Label, self.children[0])
        select = cast(ui.Select, label.item)
        selected_roles = cast(list[discord.Role], list(select.values or []))
        if not selected_roles:
            return

        client = cast(Bot, interaction.client)
        async with _get_channel_lock(channel.id):
            overwrites = await create_overwrite_from_select(
                channel=channel,
                overwrite_items=cast(list[discord.Role | discord.Member], selected_roles),
                banning=False,
                bot=client,
            )
            try:
                await channel.edit(overwrites=overwrites)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                await interaction.respond("Failed to update channel permissions.", ephemeral=True)
                return

        await interaction.respond(
            f"Unbanned {'\n'.join([role.mention for role in selected_roles])} from {channel.mention}.",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )


def _is_team_member(
    user: discord.Member | discord.User,
    guild: discord.Guild | None,
    team_role_id: int | None,
) -> bool:
    if team_role_id is None:
        return False
    member = user if isinstance(user, discord.Member) else (guild.get_member(user.id) if guild else None)
    if member is None:
        return False
    return any(getattr(r, "id", None) == team_role_id for r in getattr(member, "roles", []))


class BanUser(ui.DesignerModal):
    def __init__(self) -> None:
        super().__init__(title="Ban User")
        self.add_item(
            ui.Label(
                "Select user to ban",
                ui.Select(
                    select_type=discord.ComponentType.user_select, placeholder="Select a user to ban", max_values=10
                ),
            )
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        verified = await _verify_j2c_owner(interaction)
        if verified is None:
            return
        channel, _ = verified

        label = cast(ui.Label, self.children[0])
        select = cast(ui.Select, label.item)
        selected_users = cast(list[discord.Member], list(select.values or []))
        if not selected_users:
            return

        client = cast(Bot, interaction.client)
        team_role_setting = (
            await client.db.get_setting(setting=SettingsEnum.TeamRole, guild=interaction.guild)
            if interaction.guild
            else None
        )
        team_role_id = team_role_setting.value if isinstance(team_role_setting, Settings) else None
        bot_user_id = client.user.id if client.user else None
        caller_id = interaction.user.id if interaction.user else None

        selected_users = [
            u
            for u in selected_users
            if u.id not in (caller_id, bot_user_id) and not _is_team_member(u, interaction.guild, team_role_id)
        ]
        if not selected_users:
            await interaction.respond("You cannot ban yourself, the bot, or team members.", ephemeral=True)
            return

        async with _get_channel_lock(channel.id):
            overwrites = await create_overwrite_from_select(
                channel=channel,
                overwrite_items=cast(list[discord.Role | discord.Member], selected_users),
                banning=True,
                bot=client,
            )
            try:
                await channel.edit(overwrites=overwrites)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                await interaction.respond("Failed to update channel permissions.", ephemeral=True)
                return

        for user in selected_users:
            if user in channel.members:
                try:
                    await user.move_to(None, reason=f"Banned from {channel.name} by {interaction.user}")
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    pass

        await interaction.respond(
            f"Banned {'\n'.join([u.mention for u in selected_users])} from {channel.mention}.",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )


class UnbanUser(ui.DesignerModal):
    def __init__(self) -> None:
        super().__init__(title="Unban User")
        self.add_item(
            ui.Label(
                "Select user to unban",
                ui.Select(
                    select_type=discord.ComponentType.user_select, placeholder="Select a user to unban", max_values=10
                ),
            )
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        verified = await _verify_j2c_owner(interaction)
        if verified is None:
            return
        channel, temp_voice = verified

        label = cast(ui.Label, self.children[0])
        select = cast(ui.Select, label.item)
        selected_users = cast(list[discord.Member], list(select.values or []))
        if not selected_users:
            return

        selected_users = [u for u in selected_users if u.id != temp_voice.owner_id]
        if not selected_users:
            await interaction.respond("You cannot unban the channel owner.", ephemeral=True)
            return

        client = cast(Bot, interaction.client)
        async with _get_channel_lock(channel.id):
            overwrites = await create_overwrite_from_select(
                channel=channel,
                overwrite_items=cast(list[discord.Role | discord.Member], selected_users),
                banning=False,
                bot=client,
            )
            try:
                await channel.edit(overwrites=overwrites)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                await interaction.respond("Failed to update channel permissions.", ephemeral=True)
                return

        await interaction.respond(
            f"Unbanned {'\n'.join([u.mention for u in selected_users])} from {channel.mention}.",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )


class ChangeBitRate(ui.DesignerModal):
    def __init__(self, max_bitrate_kbps: int) -> None:
        super().__init__(title="Change Bitrate")
        self.add_item(
            ui.Label("Set the bitrate in KB/s").set_input_text(
                placeholder=f"Minimum: 8; Maximum: {max_bitrate_kbps} KB/s",
            )
        )
        self.bit_multiplicator = 10**3

    async def callback(self, interaction: discord.Interaction) -> None:
        verified = await _verify_j2c_owner(interaction)
        if verified is None:
            return
        channel, _ = verified

        guild = interaction.guild
        bitrate_limit = guild.bitrate_limit if guild is not None else 96_000
        label = cast(ui.Label, self.children[0])
        component = cast(ui.InputText, label.item)
        try:
            if component.value is None:
                raise ValueError
            new_limit = int(component.value)
            if not (8 * self.bit_multiplicator <= new_limit * self.bit_multiplicator <= bitrate_limit):
                raise ValueError
        except ValueError:
            await interaction.respond(
                f"Please only enter values between 8 and {int(bitrate_limit / self.bit_multiplicator)}",
                ephemeral=True,
            )
            return

        async with _get_channel_lock(channel.id):
            try:
                await channel.edit(bitrate=new_limit * self.bit_multiplicator)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                await interaction.respond("Failed to update channel bitrate.", ephemeral=True)
                return

        await interaction.respond(f"Changed bitrate to `{new_limit}`KB/s!", ephemeral=True)


async def reset_permission(
    interaction: discord.Interaction,
    channel: discord.VoiceChannel,
    current_join2create: Join2CreateModel,
) -> None:
    bot = cast(Bot, interaction.client)
    derived_channel = await bot.get_or_fetch(discord.VoiceChannel, current_join2create.derived_channel)
    if not isinstance(derived_channel, discord.VoiceChannel):
        await interaction.respond(
            "Couldn't find original join2create channel. Couldn't reset permissions!", ephemeral=True
        )
        return

    owner: discord.Member | None = channel.guild.get_member(current_join2create.owner_id) if channel.guild else None
    if (
        owner is None
        and interaction.user is not None
        and interaction.user.id == current_join2create.owner_id
        and isinstance(interaction.user, discord.Member)
    ):
        owner = interaction.user
    if owner is None and channel.guild and hasattr(channel.guild, "fetch_member"):
        try:
            owner = await channel.guild.fetch_member(current_join2create.owner_id)
        except (discord.NotFound, discord.HTTPException):
            owner = None

    async with _get_channel_lock(channel.id):
        overwrites = await build_join2create_overwrites(
            derived_overwrites=dict(derived_channel.overwrites),
            guild=channel.guild,
            owner=owner,
            bot=bot,
        )
        try:
            await channel.edit(overwrites=overwrites)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            await interaction.respond("Failed to reset channel permissions.", ephemeral=True)
            return

    await interaction.respond(f"Reset permissions to the permissions of {derived_channel.mention}", ephemeral=True)


class VoiceBoard(ui.DesignerView):
    """Interactive view for voice channel owners to manage their temporary voice channel settings."""

    def __init__(self, client: Bot, voice_owner: discord.Member | None = None) -> None:
        super().__init__(timeout=None)
        self.logger = CustomLogger("Join2Create/VoiceBoard", client.boot_time)
        self.voice_owner = voice_owner

        container: ui.Container[Any] = ui.Container(color=client.user.color if client.user else discord.Color.blue())
        if self.voice_owner and self.voice_owner.display_avatar and self.voice_owner.display_avatar.url:
            container.add_section(
                ui.TextDisplay(
                    f"## Voice Board\nHere can {self.voice_owner.display_name} change settings for this channel."
                ),
                accessory=ui.Thumbnail(self.voice_owner.display_avatar.url),
            )
        elif self.voice_owner:
            container.add_text(f"## Voice Board\nHere can {self.voice_owner.mention} change settings for this channel.")
        else:
            container.add_text("## Voice Board\nHere can the owner change settings for this channel.")

        limit = CallbackButton(
            label="Set User Limit",
            style=discord.ButtonStyle.blurple,
            emoji=":1234:",
            custom_id="j2c__user_limit_button",
            callback=partial(_next_button_func, next_function=ButtonEnum.SET_USER_LIMIT),
        )
        owner = CallbackButton(
            label="Claim Ownership",
            style=discord.ButtonStyle.blurple,
            emoji=":crown:",
            custom_id="j2c__claim_ownership_button",
            callback=partial(_next_button_func, next_function=ButtonEnum.CLAIM_OWNERSHIP),
        )
        container.add_row(limit, owner)

        r_ban = CallbackButton(
            label="Ban role",
            style=discord.ButtonStyle.blurple,
            emoji=":no_entry_sign:",
            custom_id="j2c__role_ban_button",
            callback=partial(_next_button_func, next_function=ButtonEnum.BAN_ROLE),
        )
        r_unban = CallbackButton(
            label="Unban role",
            style=discord.ButtonStyle.blurple,
            emoji=":ticket:",
            custom_id="j2c__role_unban_button",
            callback=partial(_next_button_func, next_function=ButtonEnum.UNBAN_ROLE),
        )
        container.add_row(r_ban, r_unban)

        u_ban = CallbackButton(
            label="Ban user",
            style=discord.ButtonStyle.blurple,
            emoji=":hammer:",
            custom_id="j2c__ban_button",
            callback=partial(_next_button_func, next_function=ButtonEnum.BAN_USER),
        )
        u_unban = CallbackButton(
            label="Unban user",
            style=discord.ButtonStyle.blurple,
            emoji=":love_letter:",
            custom_id="j2c__unban_button",
            callback=partial(_next_button_func, next_function=ButtonEnum.UNBAN_USER),
        )
        container.add_row(u_ban, u_unban)

        bitrate = CallbackButton(
            label="Change Bitrate",
            style=discord.ButtonStyle.blurple,
            emoji=":space_invader:",
            custom_id="j2c__bitrate_button",
            callback=partial(_next_button_func, next_function=ButtonEnum.CHANGE_BITRATE),
        )
        reset = CallbackButton(
            label="Reset permissions",
            style=discord.ButtonStyle.blurple,
            emoji=":arrows_counterclockwise:",
            custom_id="j2c__reset_permission_button",
            callback=partial(_next_button_func, next_function=ButtonEnum.RESET_PERMISSIONS),
        )
        container.add_row(bitrate, reset)
        self.add_item(container)


class Join2Create(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)
        self.join2create_repo = Join2CreateRepository(self.client.db.session_maker)
        with open("assets/suffix.json", encoding="utf-8") as file_obj:
            self.status: dict[str, dict[str, Any]] = json.load(file_obj)
            self.suffixes: list[str] = [*self.status]

    async def _safe_delete_channel(self, channel: discord.VoiceChannel, reason: str) -> None:
        try:
            await channel.delete(reason=reason)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
            self.logger.warning(f"Failed to delete voice channel {channel.id} ({reason}): {exc}")
        finally:
            _channel_locks.pop(channel.id, None)

    async def _handle_join(self, member: discord.Member, trigger_channel: discord.VoiceChannel) -> None:
        join2create_setting = await self.client.db.get_setting(
            setting=SettingsEnum.Join2CreateChannel, guild=member.guild
        )
        if not isinstance(join2create_setting, Settings) or trigger_channel.id != join2create_setting.value:
            return

        if not self.suffixes:
            self.logger.error("No channel suffixes configured in assets/suffix.json")
            return

        channel_name = choice(self.suffixes)
        member_name = member.display_name
        if member_name and member_name[-1].lower() != "s" and self.status[channel_name].get("s_flag"):
            member_name += "s"

        overwrites = await build_join2create_overwrites(
            derived_overwrites=dict(trigger_channel.overwrites),
            guild=member.guild,
            owner=member,
            bot=self.client,
        )

        try:
            channel = await member.guild.create_voice_channel(
                name=f"{member_name}{channel_name}",
                category=trigger_channel.category,
                user_limit=25,
                reason="Join2Create",
                overwrites=overwrites,
            )
        except (discord.Forbidden, discord.HTTPException, discord.InvalidArgument) as exc:
            self.logger.error(f"Failed to create J2C channel: {exc}")
            return

        if self.status[channel_name].get("status"):
            status_text = choice(self.status[channel_name]["status"])
            try:
                await channel.set_status(status=status_text, reason="Join2Create")
            except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
                self.logger.warning(f"Couldn't set voice channel status for {channel.id}: {exc}")

        check = await self.join2create_repo.create(channel, member, derived_channel=trigger_channel)
        if not check:
            await self._safe_delete_channel(channel, reason="Join2Create-Failed")
            self.logger.error("Database entry for temp voice channel could not be created")
            return

        self.logger.debug(f"{member.name} created {channel.name} in {member.guild}")
        try:
            await member.move_to(channel)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
            self.logger.error(f"Couldn't move member | {exc}")
            await self.join2create_repo.delete(channel)
            await self._safe_delete_channel(channel, reason="Join2Create-MoveFailed")
            return

        try:
            await channel.send(view=VoiceBoard(client=self.client, voice_owner=member))
        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
            self.logger.warning(f"Couldn't send VoiceBoard to {channel.id}: {exc}")

    async def _handle_leave(self, member: discord.Member, channel: discord.VoiceChannel) -> None:
        async with _get_channel_lock(channel.id):
            if await self.join2create_repo.get(channel):
                if len([m for m in channel.members if not m.bot]) == 0:
                    await self.join2create_repo.delete(channel)
                    self.logger.debug(f"{channel.name} was deleted on {member.guild}")
                    await self._safe_delete_channel(channel, reason="Join2Delete")

    @commands.Cog.listener("on_voice_state_update")
    async def on_join2create(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        """Creates a temporary voice channel on trigger join and deletes it when empty."""
        if before.channel == after.channel:
            return
        if isinstance(after.channel, discord.VoiceChannel):
            await self._handle_join(member, after.channel)
        if isinstance(before.channel, discord.VoiceChannel):
            await self._handle_leave(member, before.channel)

    @commands.Cog.listener("on_ready", once=True)
    async def on_ready(self) -> None:
        self.client.add_view(VoiceBoard(client=self.client))
        self.logger.info("Added persistent view for VoiceBoard")


def setup(client: Bot) -> None:
    client.add_cog(Join2Create(client))
