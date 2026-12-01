from datetime import datetime
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from extensions.moderation.in_voice_moderation import Deaf, InVoiceModeration, Mute, _build_mute_view
from utils import Bot


def _make_role(position: int) -> MagicMock:
    role = MagicMock(spec=discord.Role)
    role.position = position
    role.__ge__ = lambda self, other: self.position >= other.position
    role.__gt__ = lambda self, other: self.position > other.position
    role.__le__ = lambda self, other: self.position <= other.position
    role.__lt__ = lambda self, other: self.position < other.position
    return role


def _make_member(
    user_id: int,
    *,
    role_pos: int = 1,
    admin: bool = False,
    bot: bool = False,
    voice_channel: discord.VoiceChannel | None = None,
    mute: bool = False,
    deaf: bool = False,
    guild: discord.Guild | None = None,
) -> MagicMock:
    member = MagicMock(spec=discord.Member)
    member.id = user_id
    member.display_name = f"User{user_id}"
    member.bot = bot
    member.guild = guild or MagicMock(spec=discord.Guild, id=1)
    member.guild_permissions = discord.Permissions(administrator=admin)
    member.top_role = _make_role(role_pos)
    member.roles = []
    member.edit = AsyncMock()
    if voice_channel is not None:
        voice = MagicMock(spec=discord.VoiceState)
        voice.channel = voice_channel
        voice.mute = mute
        voice.deaf = deaf
        member.voice = voice
    else:
        member.voice = None
    return member


class TestInVoiceModeration(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.logger_patcher = patch("extensions.moderation.in_voice_moderation.CustomLogger", return_value=MagicMock())
        self.logger_patcher.start()
        self.addCleanup(self.logger_patcher.stop)

        self.client = MagicMock(spec=Bot)
        self.client.boot_time = datetime.now()
        self.client.db = AsyncMock()
        self.client.db.session_maker = MagicMock()
        self.client.db.get_setting = AsyncMock(return_value=None)

        self.cog = InVoiceModeration(self.client)
        self.cog.claim.cog = self.cog
        self.cog.unclaim.cog = self.cog
        self.cog.moderate.cog = self.cog
        self.j2c_repo = AsyncMock()
        self.j2c_repo.get = AsyncMock(return_value=None)
        self.cog.join2create_repo = self.j2c_repo

        self.guild = MagicMock(spec=discord.Guild)
        self.guild.id = 1
        self.guild.owner_id = 999
        self.guild.me = _make_member(100, role_pos=50, bot=True, guild=self.guild)

        self.channel = MagicMock(spec=discord.VoiceChannel)
        self.channel.id = 123
        self.channel.guild = self.guild
        self.channel.members = []
        self.channel.permissions_for = MagicMock(return_value=discord.Permissions(mute_members=False))

    def _make_ctx(self, user: discord.Member, channel: object | None = None) -> AsyncMock:
        ctx = AsyncMock(spec=discord.ApplicationContext)
        ctx.guild = self.guild
        ctx.channel = self.channel if channel is None else channel
        ctx.channel_id = getattr(ctx.channel, "id", None)
        ctx.user = user
        ctx.author = user
        ctx.response = MagicMock()
        ctx.response.send_message = AsyncMock(return_value=AsyncMock(spec=discord.Interaction))
        return ctx

    async def test_claim_rejects_unauthenticated_regular_user(self) -> None:
        caller = _make_member(10, voice_channel=self.channel, guild=self.guild)
        self.channel.members = [caller]
        ctx = self._make_ctx(caller)

        await self.cog.claim(ctx)

        self.assertNotIn(self.channel.id, self.cog.claimed)
        ctx.response.send_message.assert_awaited_once()
        self.assertTrue(ctx.response.send_message.call_args.kwargs.get("ephemeral"))
        self.assertIn("permission", ctx.response.send_message.call_args.args[0].lower())

    async def test_claim_allows_j2c_owner_team_role_mute_perm_and_admin(self) -> None:
        caller = _make_member(10, voice_channel=self.channel, guild=self.guild)
        self.channel.members = [caller]
        ctx = self._make_ctx(caller)

        # 1. J2C owner
        self.j2c_repo.get.return_value = SimpleNamespace(owner_id=10)
        await self.cog.claim(ctx)
        self.assertEqual(self.cog.claimed.get(self.channel.id), caller)
        self.cog.claimed.clear()
        self.j2c_repo.get.return_value = None

        # 2. TeamRole
        self.client.db.get_setting.return_value = SimpleNamespace(value=555)
        caller.roles = [SimpleNamespace(id=555)]
        await self.cog.claim(ctx)
        self.assertEqual(self.cog.claimed.get(self.channel.id), caller)
        self.cog.claimed.clear()
        self.client.db.get_setting.return_value = None
        caller.roles = []

        # 3. Channel mute_members permission
        self.channel.permissions_for.return_value = discord.Permissions(mute_members=True)
        await self.cog.claim(ctx)
        self.assertEqual(self.cog.claimed.get(self.channel.id), caller)

    async def test_mute_button_enforces_claimer_hierarchy_and_tracks_state(self) -> None:
        claimer = _make_member(10, role_pos=5, voice_channel=self.channel, guild=self.guild)
        outsider = _make_member(11, role_pos=5, voice_channel=self.channel, guild=self.guild)
        admin_target = _make_member(20, role_pos=3, admin=True, voice_channel=self.channel, guild=self.guild)
        senior_target = _make_member(21, role_pos=8, voice_channel=self.channel, guild=self.guild)
        regular_target = _make_member(22, role_pos=2, voice_channel=self.channel, guild=self.guild)
        self.cog.claimed[self.channel.id] = claimer

        # Outsider blocked
        interaction = AsyncMock(spec=discord.Interaction)
        interaction.user = outsider
        interaction.response = MagicMock()
        interaction.response.send_message = AsyncMock()
        interaction.response.edit_message = AsyncMock()
        btn = Mute(user=regular_target, channel=self.channel, cog=self.cog)
        await btn.callback(interaction)
        regular_target.edit.assert_not_awaited()
        interaction.response.send_message.assert_awaited_once()
        self.assertTrue(interaction.response.send_message.call_args.kwargs.get("ephemeral"))

        # Admin target blocked
        interaction.user = claimer
        interaction.response.send_message.reset_mock()
        btn_admin = Mute(user=admin_target, channel=self.channel, cog=self.cog)
        await btn_admin.callback(interaction)
        admin_target.edit.assert_not_awaited()
        self.assertIn("administrator", interaction.response.send_message.call_args.args[0].lower())

        # Higher role target blocked
        interaction.response.send_message.reset_mock()
        btn_senior = Mute(user=senior_target, channel=self.channel, cog=self.cog)
        await btn_senior.callback(interaction)
        senior_target.edit.assert_not_awaited()
        self.assertIn("higher or equal", interaction.response.send_message.call_args.args[0].lower())

        # Valid target muted & tracked
        await btn.callback(interaction)
        regular_target.edit.assert_awaited_once_with(mute=True)
        self.assertIn((self.guild.id, regular_target.id), self.cog.muted_users)
        interaction.response.edit_message.assert_awaited_once()

    async def test_deaf_button_handles_disconnected_target(self) -> None:
        claimer = _make_member(10, role_pos=5, voice_channel=self.channel, guild=self.guild)
        disconnected = _make_member(22, role_pos=2, voice_channel=None, guild=self.guild)
        self.cog.claimed[self.channel.id] = claimer

        btn = Deaf(user=disconnected, channel=self.channel, cog=self.cog)
        interaction = AsyncMock(spec=discord.Interaction)
        interaction.user = claimer
        interaction.response = MagicMock()
        interaction.response.send_message = AsyncMock()

        await btn.callback(interaction)
        disconnected.edit.assert_not_awaited()
        interaction.response.send_message.assert_awaited_once()
        self.assertTrue(interaction.response.send_message.call_args.kwargs.get("ephemeral"))

    async def test_moderate_empty_channel_does_not_crash(self) -> None:
        claimer = _make_member(10, role_pos=5, guild=self.guild)
        self.cog.claimed[self.channel.id] = claimer
        self.channel.members = []
        ctx = self._make_ctx(claimer)

        self.assertIsNone(_build_mute_view(self.channel, self.cog, author=claimer))
        await self.cog.moderate(ctx)
        ctx.response.send_message.assert_awaited_once()
        self.assertTrue(ctx.response.send_message.call_args.kwargs.get("ephemeral"))
        self.assertIn("no members", ctx.response.send_message.call_args.args[0].lower())

    async def test_channel_left_never_unmutes_untracked_member(self) -> None:
        """F-04: Legitimately muted users joining voice must NOT be unmuted."""
        other_channel = MagicMock(spec=discord.VoiceChannel, id=456, guild=self.guild)
        legit_muted = _make_member(30, voice_channel=other_channel, mute=True, deaf=True, guild=self.guild)
        before = MagicMock(spec=discord.VoiceState, channel=None)
        after = MagicMock(spec=discord.VoiceState, channel=other_channel)

        await self.cog.channel_left(legit_muted, before, after)
        legit_muted.edit.assert_not_awaited()

    async def test_channel_left_restores_only_tracked_member_and_releases_claim(self) -> None:
        other_channel = MagicMock(spec=discord.VoiceChannel, id=456, guild=self.guild)
        tracked = _make_member(31, voice_channel=other_channel, mute=True, deaf=False, guild=self.guild)
        self.cog.muted_users.add((self.guild.id, tracked.id))

        before = MagicMock(spec=discord.VoiceState, channel=self.channel)
        after = MagicMock(spec=discord.VoiceState, channel=other_channel)
        await self.cog.channel_left(tracked, before, after)

        tracked.edit.assert_awaited_once_with(mute=False)
        self.assertNotIn((self.guild.id, tracked.id), self.cog.muted_users)

        # Claimer leaves -> claim released, expired control message ignored, only tracked members restored
        claimer = _make_member(10, voice_channel=None, guild=self.guild)
        still_in_channel_tracked = _make_member(32, voice_channel=self.channel, mute=True, deaf=True, guild=self.guild)
        still_in_channel_untracked = _make_member(
            33, voice_channel=self.channel, mute=True, deaf=False, guild=self.guild
        )
        self.channel.members = [still_in_channel_tracked, still_in_channel_untracked]
        self.cog.claimed[self.channel.id] = claimer
        self.cog.muted_users.add((self.guild.id, still_in_channel_tracked.id))
        old_msg = AsyncMock()
        old_msg.delete_original_message.side_effect = discord.NotFound(MagicMock(status=404), "Unknown Message")
        self.cog.requested_message[self.channel.id] = old_msg

        await self.cog.channel_left(
            claimer,
            MagicMock(spec=discord.VoiceState, channel=self.channel),
            MagicMock(spec=discord.VoiceState, channel=None),
        )

        self.assertNotIn(self.channel.id, self.cog.claimed)
        self.assertNotIn(self.channel.id, self.cog.requested_message)
        still_in_channel_tracked.edit.assert_awaited_once_with(mute=False)
        still_in_channel_untracked.edit.assert_not_awaited()
