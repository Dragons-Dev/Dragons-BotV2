from __future__ import annotations

from typing import TYPE_CHECKING, Any

import discord
from discord.ext import commands
import pycord.multicog as pycog

from extensions.automation.repository import Join2CreateRepository
from extensions.moderation._helpers import has_team_role
from utils import Bot, ContainerPaginator, CustomLogger

if TYPE_CHECKING:
    pass


def _validate_voice_target(
    caller: discord.Member,
    target: discord.Member,
    guild: discord.Guild,
) -> str | None:
    """Validate that ``caller`` is allowed to server-mute/deafen ``target`` in ``guild``."""
    if target.bot:
        return "You cannot moderate bots in voice channels."
    if target.id == caller.id:
        return "You cannot server-mute or server-deafen yourself."
    if guild.owner_id is not None and target.id == guild.owner_id:
        return "You cannot moderate the server owner."
    if target.guild_permissions.administrator:
        return "You cannot moderate an administrator."
    if caller.id != guild.owner_id and target.top_role >= caller.top_role:
        return "You cannot moderate a member with a higher or equal role."
    if guild.me is not None and target.top_role >= guild.me.top_role:
        return "I cannot moderate a member whose top role is higher than or equal to mine."
    return None


class _VoiceActionButton(discord.ui.Button[Any]):
    """Base button for toggling server-mute or server-deafen on a voice channel member."""

    action_name: str
    active_emoji: str
    inactive_emoji: str
    voice_attr: str
    edit_kwarg: str

    def __init__(
        self,
        user: discord.Member,
        channel: discord.VoiceChannel,
        cog: InVoiceModeration,
    ) -> None:
        super().__init__(label=self.action_name)
        self.channel: discord.VoiceChannel = channel
        self.user: discord.Member = user
        self.cog: InVoiceModeration = cog
        self._sync_appearance()

    def _is_active(self) -> bool:
        voice = self.user.voice
        if voice is None:
            return False
        return bool(getattr(voice, self.voice_attr, False))

    def _sync_appearance(self) -> None:
        if self._is_active():
            self.emoji = self.active_emoji
            self.style = discord.ButtonStyle.red
        else:
            self.emoji = self.inactive_emoji
            self.style = discord.ButtonStyle.green

    def _tracking_set(self) -> set[tuple[int, int]]:
        if self.voice_attr == "mute":
            return self.cog.muted_users
        return self.cog.deafened_users

    async def callback(self, interaction: discord.Interaction) -> None:
        caller = interaction.user
        guild = self.channel.guild
        if not isinstance(caller, discord.Member):
            await interaction.response.send_message("This action can only be used in a server.", ephemeral=True)
            return

        if not self.cog.is_active_moderator(self.channel.id, caller):
            await interaction.response.send_message(
                "You are not authorized to moderate this voice channel.",
                ephemeral=True,
            )
            return

        target_error = _validate_voice_target(caller, self.user, guild)
        if target_error is not None:
            await interaction.response.send_message(target_error, ephemeral=True)
            return

        voice = self.user.voice
        if voice is None or voice.channel != self.channel:
            await interaction.response.send_message(
                f"{self.user.display_name} is no longer in this voice channel.",
                ephemeral=True,
            )
            return

        new_state = not self._is_active()
        try:
            if self.edit_kwarg == "mute":
                await self.user.edit(mute=new_state)
            else:
                await self.user.edit(deafen=new_state)
        except (discord.Forbidden, discord.HTTPException) as exc:
            self.cog.logger.warning(f"Failed to update voice state for {self.user.id}: {exc}")
            await interaction.response.send_message(
                f"Failed to update {self.user.display_name}'s voice state.",
                ephemeral=True,
            )
            return

        key = (guild.id, self.user.id)
        tracking = self._tracking_set()
        if new_state:
            tracking.add(key)
        else:
            tracking.discard(key)

        self.emoji = self.active_emoji if new_state else self.inactive_emoji
        self.style = discord.ButtonStyle.red if new_state else discord.ButtonStyle.green
        await interaction.response.edit_message(view=self.view)


class Mute(_VoiceActionButton):
    action_name = "Mute"
    active_emoji = "🙊"
    inactive_emoji = "🐵"
    voice_attr = "mute"
    edit_kwarg = "mute"


class Deaf(_VoiceActionButton):
    action_name = "Deaf"
    active_emoji = "🙉"
    inactive_emoji = "🐵"
    voice_attr = "deaf"
    edit_kwarg = "deafen"


def _build_mute_view(
    channel: discord.VoiceChannel,
    cog: InVoiceModeration,
    *,
    author: discord.User | discord.Member | None = None,
) -> ContainerPaginator | None:
    members = [m for m in channel.members if not m.bot]
    if not members:
        return None

    paginator = ContainerPaginator(author=author)  # type: ignore[arg-type]
    users_per_page = 5
    pages_required = (len(members) + users_per_page - 1) // users_per_page

    for i in range(pages_required):
        page_container: discord.ui.Container[Any] = discord.ui.Container()
        for user in members[i * users_per_page : (i + 1) * users_per_page]:
            name_button: discord.ui.Button[Any] = discord.ui.Button(
                label=user.display_name[:80],
                style=discord.ButtonStyle.gray,
                disabled=True,
            )
            mute_button = Mute(user=user, channel=channel, cog=cog)
            deafen_button = Deaf(user=user, channel=channel, cog=cog)
            action_row: discord.ui.ActionRow[Any] = discord.ui.ActionRow(name_button, mute_button, deafen_button)
            page_container.add_item(action_row)
        paginator.add_page(page_container)
    return paginator


class InVoiceModeration(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)
        self.join2create_repo = Join2CreateRepository(self.client.db.session_maker)
        self.claimed: dict[int, discord.Member] = {}
        self.requested_message: dict[int, discord.Interaction | discord.WebhookMessage] = {}
        self.muted_users: set[tuple[int, int]] = set()
        self.deafened_users: set[tuple[int, int]] = set()

    def is_active_moderator(self, channel_id: int, member: discord.Member) -> bool:
        """Return True if ``member`` is the active claimer for ``channel_id`` or a guild administrator."""
        claimer = self.claimed.get(channel_id)
        if claimer is None:
            return False
        return claimer.id == member.id or member.guild_permissions.administrator

    async def _is_j2c_owner(self, channel: discord.VoiceChannel, member: discord.Member) -> bool:
        join2create = await self.join2create_repo.get(channel)
        return join2create is not None and join2create.owner_id == member.id

    async def _can_claim(self, channel: discord.VoiceChannel, member: discord.Member) -> bool:
        if member.guild_permissions.administrator or channel.permissions_for(member).mute_members:
            return True
        if await self._is_j2c_owner(channel, member):
            return True
        return await has_team_role(self.client, channel.guild, member)

    async def _can_unclaim(
        self,
        channel: discord.VoiceChannel,
        member: discord.Member,
        claimer: discord.Member,
    ) -> bool:
        if claimer.id == member.id or member.guild_permissions.administrator:
            return True
        return await self._is_j2c_owner(channel, member)

    async def _delete_control_message(self, channel_id: int) -> None:
        message = self.requested_message.pop(channel_id, None)
        if message is None:
            return
        try:
            await message.delete_original_message()  # type: ignore[union-attr]
        except (discord.NotFound, discord.HTTPException, AttributeError):
            pass

    async def _restore_member_voice(self, member: discord.Member) -> None:
        """Restore mute/deaf flags that were specifically applied by InVoiceModeration."""
        key = (member.guild.id, member.id)
        was_muted = key in self.muted_users
        was_deafened = key in self.deafened_users
        if not was_muted and not was_deafened:
            return

        voice = member.voice
        if voice is None or voice.channel is None:
            return

        clear_mute = was_muted and voice.mute
        clear_deaf = was_deafened and voice.deaf

        if clear_mute or clear_deaf:
            try:
                if clear_mute and clear_deaf:
                    await member.edit(mute=False, deafen=False)
                elif clear_mute:
                    await member.edit(mute=False)
                else:
                    await member.edit(deafen=False)
            except (discord.Forbidden, discord.HTTPException) as exc:
                self.logger.warning(f"Failed to restore voice state for {member.id}: {exc}")
                return

        self.muted_users.discard(key)
        self.deafened_users.discard(key)

    async def _release_channel_claim(self, channel: discord.VoiceChannel) -> None:
        self.claimed.pop(channel.id, None)
        await self._delete_control_message(channel.id)
        for member in list(channel.members):
            if member.bot:
                continue
            await self._restore_member_voice(member)

    @pycog.subcommand("voicemod", independent=True)
    @commands.slash_command(name="claim", description="Claim this channel to moderate it")
    @discord.guild_only()
    async def claim(self, ctx: discord.ApplicationContext) -> None:
        if not isinstance(ctx.channel, discord.VoiceChannel) or not isinstance(ctx.user, discord.Member):
            await ctx.response.send_message("This is not a voice channel.", ephemeral=True)
            return

        existing_claim = self.claimed.get(ctx.channel.id)
        if existing_claim is not None:
            await ctx.response.send_message(
                f"This channel is already claimed by {existing_claim.display_name}.",
                ephemeral=True,
            )
            return

        if ctx.user not in ctx.channel.members:
            await ctx.response.send_message("You can't claim a channel without being in it.", ephemeral=True)
            return

        if not await self._can_claim(ctx.channel, ctx.user):
            await ctx.response.send_message(
                "You do not have permission to claim this voice channel.",
                ephemeral=True,
            )
            return

        self.claimed[ctx.channel.id] = ctx.user
        await ctx.response.send_message("You claimed this channel.", ephemeral=True)

    @pycog.subcommand("voicemod", independent=True)
    @commands.slash_command(name="unclaim", description="Unclaims the channel")
    @discord.guild_only()
    async def unclaim(self, ctx: discord.ApplicationContext) -> None:
        if not isinstance(ctx.channel, discord.VoiceChannel) or not isinstance(ctx.user, discord.Member):
            await ctx.response.send_message("This is not a voice channel.", ephemeral=True)
            return

        claimer = self.claimed.get(ctx.channel.id)
        if claimer is None:
            await ctx.response.send_message("Channel is unclaimed.", ephemeral=True)
            return

        if not await self._can_unclaim(ctx.channel, ctx.user, claimer):
            await ctx.response.send_message("Only the owner or an admin can unclaim the channel.", ephemeral=True)
            return

        await self._release_channel_claim(ctx.channel)
        await ctx.response.send_message("You unclaimed this channel.", ephemeral=True)

    @pycog.subcommand("voicemod", independent=True)
    @commands.slash_command(name="moderate", description="Moderate users in this channel")
    @discord.guild_only()
    async def moderate(self, ctx: discord.ApplicationContext) -> None:
        if not isinstance(ctx.channel, discord.VoiceChannel) or not isinstance(ctx.user, discord.Member):
            await ctx.response.send_message("This is not a voice channel.", ephemeral=True)
            return

        if ctx.channel.id not in self.claimed:
            await ctx.response.send_message(
                f"Channel is unclaimed.\nClaim this channel by using the {self.claim.mention} command.",
                ephemeral=True,
            )
            return

        if not self.is_active_moderator(ctx.channel.id, ctx.user):
            await ctx.response.send_message("You are not the owner of this channel.", ephemeral=True)
            return

        paginator = _build_mute_view(ctx.channel, self, author=ctx.user)
        if paginator is None:
            await ctx.response.send_message("There are no members to moderate in this channel.", ephemeral=True)
            return

        view = paginator.update_view()
        view.timeout = None
        await self._delete_control_message(ctx.channel.id)
        message = await ctx.response.send_message(view=view, ephemeral=True)
        self.requested_message[ctx.channel.id] = message

    @commands.Cog.listener("on_voice_state_update")
    async def channel_left(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        """Restore InVoiceModeration-applied voice restrictions on join and release claims when claimers leave."""
        if before.channel == after.channel:
            return

        if after.channel is not None and not member.bot:
            await self._restore_member_voice(member)

        if isinstance(before.channel, discord.VoiceChannel):
            claimer = self.claimed.get(before.channel.id)
            if claimer is not None and claimer.id == member.id:
                await self._release_channel_claim(before.channel)


def setup(client: Bot) -> None:
    client.add_cog(InVoiceModeration(client))
