from collections.abc import Callable
from datetime import datetime, timedelta
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from extensions.moderation._helpers import has_team_role, send_ephemeral, validate_moderation_target
from extensions.moderation.ban import Ban
from extensions.moderation.kick import Kick
from extensions.moderation.purge_messages import MessagePurge
from extensions.moderation.timeout import Timeout, _parse_duration
from extensions.moderation.warn import Warn
from utils import Bot, InfractionsEnum


def _make_role(role_id: int, position: int) -> MagicMock:
    role = MagicMock(spec=discord.Role)
    role.id = role_id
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
    bot: bool = False,
    roles: list[MagicMock] | None = None,
) -> MagicMock:
    member = MagicMock(spec=discord.Member)
    member.id = user_id
    member.bot = bot
    member.mention = f"<@{user_id}>"
    member.name = f"user_{user_id}"
    top_role = _make_role(user_id * 10, role_pos)
    member.top_role = top_role
    member.roles = roles if roles is not None else [top_role]
    return member


def _make_ctx(
    *,
    guild_id: int = 1,
    owner_id: int = 999,
    caller_id: int = 10,
    caller_role_pos: int = 5,
    bot_id: int = 100,
    bot_role_pos: int = 10,
) -> AsyncMock:
    ctx = AsyncMock(spec=discord.ApplicationContext)
    guild = MagicMock(spec=discord.Guild)
    guild.id = guild_id
    guild.owner_id = owner_id
    guild.me = _make_member(bot_id, role_pos=bot_role_pos, bot=True)
    guild.get_member = MagicMock(return_value=None)
    ctx.guild = guild
    ctx.author = _make_member(caller_id, role_pos=caller_role_pos)
    ctx.response = MagicMock()
    ctx.response.is_done = MagicMock(return_value=False)
    ctx.response.send_message = AsyncMock(return_value=MagicMock(spec=discord.Interaction))
    ctx.followup = MagicMock()
    ctx.followup.send = AsyncMock()
    ctx.defer = AsyncMock()
    return ctx


class TestModerationHelpers(unittest.IsolatedAsyncioTestCase):
    def test_validate_target_blocks_dm(self) -> None:
        ctx = _make_ctx()
        ctx.guild = None
        target = _make_member(20)
        error = validate_moderation_target(ctx, target, "ban")
        self.assertIsNotNone(error)
        self.assertIn("server", error or "")

    def test_validate_target_blocks_self(self) -> None:
        ctx = _make_ctx(caller_id=10)
        target = _make_member(10)
        error = validate_moderation_target(ctx, target, "kick")
        self.assertEqual(error, "You cannot kick yourself.")

    def test_validate_target_blocks_bot_itself_and_other_bots(self) -> None:
        ctx = _make_ctx(bot_id=100)
        self.assertEqual(
            validate_moderation_target(ctx, _make_member(100, bot=True), "ban"),
            "I cannot ban myself.",
        )
        self.assertEqual(
            validate_moderation_target(ctx, _make_member(101, bot=True), "timeout"),
            "I cannot timeout a bot.",
        )

    def test_validate_target_blocks_guild_owner(self) -> None:
        ctx = _make_ctx(owner_id=999, caller_id=10, caller_role_pos=50, bot_role_pos=100)
        owner = _make_member(999, role_pos=1)
        self.assertEqual(
            validate_moderation_target(ctx, owner, "ban"),
            "You cannot ban the server owner.",
        )

    def test_validate_target_blocks_caller_lower_or_equal_role(self) -> None:
        ctx = _make_ctx(caller_role_pos=5, bot_role_pos=20)
        senior = _make_member(20, role_pos=5)
        error = validate_moderation_target(ctx, senior, "ban")
        self.assertIsNotNone(error)
        self.assertIn("yours", error or "")

    def test_validate_target_allows_guild_owner_over_any_non_bot_role(self) -> None:
        ctx = _make_ctx(owner_id=10, caller_id=10, caller_role_pos=1, bot_role_pos=20)
        admin = _make_member(20, role_pos=15)
        self.assertIsNone(validate_moderation_target(ctx, admin, "ban"))

    def test_validate_target_blocks_bot_lower_or_equal_role(self) -> None:
        ctx = _make_ctx(owner_id=10, caller_id=10, caller_role_pos=50, bot_role_pos=10)
        target = _make_member(20, role_pos=10)
        error = validate_moderation_target(ctx, target, "kick")
        self.assertIsNotNone(error)
        self.assertIn("mine", error or "")

    def test_validate_target_upgrades_cached_user_to_member_for_hierarchy(self) -> None:
        ctx = _make_ctx(caller_role_pos=5, bot_role_pos=20)
        user = MagicMock(spec=discord.User)
        user.id = 20
        user.bot = False
        user.mention = "<@20>"
        cached_member = _make_member(20, role_pos=10)
        ctx.guild.get_member.return_value = cached_member
        error = validate_moderation_target(ctx, user, "ban")
        self.assertIsNotNone(error)
        self.assertIn("yours", error or "")

    def test_validate_target_allows_non_guild_user(self) -> None:
        ctx = _make_ctx(caller_role_pos=5, bot_role_pos=20)
        user = MagicMock(spec=discord.User)
        user.id = 20
        user.bot = False
        user.mention = "<@20>"
        self.assertIsNone(validate_moderation_target(ctx, user, "ban"))

    async def test_has_team_role_checks_setting_and_handles_errors(self) -> None:
        client = MagicMock(spec=Bot)
        client.db = AsyncMock()
        guild = MagicMock(spec=discord.Guild)
        member = _make_member(10, roles=[_make_role(777, 2)])

        client.db.get_setting.return_value = SimpleNamespace(value=777)
        self.assertTrue(await has_team_role(client, guild, member))

        client.db.get_setting.return_value = SimpleNamespace(value=888)
        self.assertFalse(await has_team_role(client, guild, member))

        client.db.get_setting.side_effect = RuntimeError("db down")
        self.assertFalse(await has_team_role(client, guild, member))

    async def test_send_ephemeral_routes_based_on_response_state(self) -> None:
        ctx = _make_ctx()
        await send_ephemeral(ctx, "hello")
        ctx.response.send_message.assert_awaited_once_with("hello", ephemeral=True)

        ctx.response.is_done.return_value = True
        await send_ephemeral(ctx, "after")
        ctx.followup.send.assert_awaited_once_with("after", ephemeral=True)


class TestModerationCommands(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.logger_patcher = patch("utils.logger.CustomLogger", return_value=MagicMock())
        self.logger_patcher.start()
        self.addCleanup(self.logger_patcher.stop)

        self.client = MagicMock(spec=Bot)
        self.client.boot_time = datetime.now()
        self.client.dispatch = MagicMock()

    def test_commands_have_guild_only_and_no_local_error_handlers(self) -> None:
        ban_cog = Ban(self.client)
        kick_cog = Kick(self.client)
        timeout_cog = Timeout(self.client)
        warn_cog = Warn(self.client)

        for cmd in (ban_cog.ban, kick_cog.kick, timeout_cog.timeout, warn_cog.warn):
            self.assertFalse(cmd.has_error_handler())
            self.assertEqual(cmd.contexts, {discord.InteractionContextType.guild})

    @patch("extensions.moderation.ban.confirm_moderation_action", new_callable=AsyncMock, return_value=True)
    async def test_ban_dispatches_on_confirm_and_blocks_hierarchy(self, mock_confirm: AsyncMock) -> None:
        cog = Ban(self.client)
        cog.ban.cog = cog
        ctx = _make_ctx(caller_role_pos=5, bot_role_pos=10)

        # Higher-role target blocked with ephemeral message
        senior = _make_member(20, role_pos=8)
        await cog.ban(ctx, senior, "rule violation")
        ctx.response.send_message.assert_awaited_once()
        self.assertTrue(ctx.response.send_message.call_args.kwargs.get("ephemeral"))
        mock_confirm.assert_not_awaited()
        self.client.dispatch.assert_not_called()

        # Valid target confirmed -> dispatches moderation_action
        regular = _make_member(21, role_pos=2)
        await cog.ban(ctx, regular, "spam")
        mock_confirm.assert_awaited_once()
        self.client.dispatch.assert_called_once_with(
            "moderation_action",
            InfractionsEnum.Ban,
            regular,
            ctx.guild,
            "spam",
            ctx.author,
            ctx=ctx,
        )

    @patch("extensions.moderation.kick.confirm_moderation_action", new_callable=AsyncMock, return_value=False)
    async def test_kick_cancelled_does_not_dispatch(self, mock_confirm: AsyncMock) -> None:
        cog = Kick(self.client)
        cog.kick.cog = cog
        ctx = _make_ctx(caller_role_pos=5, bot_role_pos=10)
        target = _make_member(21, role_pos=2)

        await cog.kick(ctx, target, "noise")
        mock_confirm.assert_awaited_once()
        self.client.dispatch.assert_not_called()

    @patch("extensions.moderation.warn.confirm_moderation_action", new_callable=AsyncMock, return_value=True)
    async def test_warn_dispatches_for_valid_user(self, mock_confirm: AsyncMock) -> None:
        cog = Warn(self.client)
        warn_cmd = cog.warn
        warn_cmd.cog = cog
        ctx = _make_ctx(caller_role_pos=5, bot_role_pos=10)
        target = _make_member(21, role_pos=2)

        await warn_cmd(ctx, target, "language")
        mock_confirm.assert_awaited_once()
        self.client.dispatch.assert_called_once_with(
            "moderation_action",
            InfractionsEnum.Warn,
            target,
            ctx.guild,
            "language",
            ctx.author,
            ctx=ctx,
        )

    def test_parse_duration_valid_and_invalid(self) -> None:
        self.assertEqual(_parse_duration("10s"), timedelta(seconds=10))
        self.assertEqual(_parse_duration("30m"), timedelta(minutes=30))
        self.assertEqual(_parse_duration("2h"), timedelta(hours=2))
        self.assertEqual(_parse_duration("1d"), timedelta(days=1))
        self.assertEqual(_parse_duration("4w"), timedelta(days=27, hours=23, minutes=59))

        for bad in ("", "abc", "0m", "5w", "29d", "10x", "-5m"):
            with self.assertRaises(ValueError):
                _parse_duration(bad)

    async def test_timeout_rejects_invalid_duration_and_dispatches_valid(self) -> None:
        cog = Timeout(self.client)
        cog.timeout.cog = cog
        ctx = _make_ctx(caller_role_pos=5, bot_role_pos=10)
        target = _make_member(21, role_pos=2)

        await cog.timeout(ctx, target, "5w", "too long")
        ctx.response.send_message.assert_awaited_once()
        self.assertTrue(ctx.response.send_message.call_args.kwargs.get("ephemeral"))
        self.client.dispatch.assert_not_called()

        await cog.timeout(ctx, target, "10m", "cooldown")
        self.client.dispatch.assert_called_once_with(
            "moderation_action",
            InfractionsEnum.Timeout,
            target,
            ctx.guild,
            "cooldown",
            ctx.author,
            ctx=ctx,
            duration=timedelta(minutes=10),
        )


class TestMessagePurge(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.logger_patcher = patch("utils.logger.CustomLogger", return_value=MagicMock())
        self.logger_patcher.start()
        self.addCleanup(self.logger_patcher.stop)

        self.client = MagicMock(spec=Bot)
        self.client.boot_time = datetime.now()
        self.client.user = MagicMock(spec=discord.ClientUser)
        self.client.user.id = 100
        self.cog = MessagePurge(self.client)
        self.cog.purge.cog = self.cog

    async def test_purge_rejects_invalid_amount_ephemerally(self) -> None:
        ctx = _make_ctx()
        await self.cog.purge(ctx, None, 150)
        ctx.response.send_message.assert_awaited_once()
        self.assertTrue(ctx.response.send_message.call_args.kwargs.get("ephemeral"))
        ctx.defer.assert_not_awaited()

    async def test_purge_role_check_handles_webhook_or_non_member_author(self) -> None:
        ctx = _make_ctx()
        channel = MagicMock(spec=discord.TextChannel)
        channel.id = 555
        channel.name = "general"
        captured_check: Callable[[discord.Message], bool] | None = None

        async def fake_purge(*, limit: int, check=None, reason: str = ""):
            nonlocal captured_check
            captured_check = check
            return [MagicMock(), MagicMock()]

        channel.purge = AsyncMock(side_effect=fake_purge)
        ctx.channel = channel

        role = _make_role(42, 3)
        await self.cog.purge(ctx, role, 10)

        ctx.defer.assert_awaited_once_with(ephemeral=True)
        assert captured_check is not None

        # Webhook / departed user (discord.User without .roles) must return False, not AttributeError
        webhook_msg = MagicMock(spec=discord.Message)
        webhook_msg.author = MagicMock(spec=discord.User)
        self.assertFalse(captured_check(webhook_msg))

        # Member with target role returns True
        member_msg = MagicMock(spec=discord.Message)
        member_msg.author = _make_member(7, roles=[role])
        self.assertTrue(captured_check(member_msg))

        ctx.followup.send.assert_awaited_once_with("Deleted 2 messages.", ephemeral=True)

    async def test_purge_dm_counts_only_actually_deleted_bot_messages(self) -> None:
        ctx = _make_ctx()
        dm_channel = MagicMock(spec=discord.DMChannel)

        bot_msg = AsyncMock(spec=discord.Message)
        bot_msg.id = 1
        bot_msg.author = self.client.user
        other_msg = AsyncMock(spec=discord.Message)
        other_msg.id = 2
        other_msg.author = MagicMock(spec=discord.User)
        failing_bot_msg = AsyncMock(spec=discord.Message)
        failing_bot_msg.id = 3
        failing_bot_msg.author = self.client.user
        failing_bot_msg.delete.side_effect = discord.HTTPException(MagicMock(status=500), "error")

        history = MagicMock()
        history.flatten = AsyncMock(return_value=[bot_msg, other_msg, failing_bot_msg])
        dm_channel.history = MagicMock(return_value=history)
        ctx.channel = dm_channel

        await self.cog.purge(ctx, None, 10)

        bot_msg.delete.assert_awaited_once()
        other_msg.delete.assert_not_awaited()
        ctx.followup.send.assert_awaited_once_with("Deleted 1 messages.", ephemeral=True)

    async def test_purge_handles_forbidden_gracefully(self) -> None:
        ctx = _make_ctx()
        channel = MagicMock(spec=discord.TextChannel)
        channel.id = 555
        channel.name = "general"
        channel.purge = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), "Missing perms"))
        ctx.channel = channel

        await self.cog.purge(ctx, None, 5)
        ctx.followup.send.assert_awaited_once()
        self.assertTrue(ctx.followup.send.call_args.kwargs.get("ephemeral"))
        self.assertIn("missing permissions", ctx.followup.send.call_args.args[0].lower())
