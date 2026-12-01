from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any
import unittest
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import aiohttp
import discord
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config import SERVER_TZ
from extensions.fun.event_reminder import (
    EventDeleteModal,
    EventEditModal,
    EventInviteModal,
    EventReminder,
    EventRequestInviteModal,
    InviteReminderSelectModal,
    InviteRequestView,
    ParticipationView,
    event_choices,
)
from extensions.fun.nato_translate import NatoTranslator
from extensions.fun.noooo import Noooo
from extensions.fun.repository import EventRepository, GuildEvent
from extensions.moderation.models import Infractions
from extensions.stats.botstats import BotStats
from extensions.stats.repository import UserStatsRepository
from extensions.stats.userinfo import InfractionButton, UserInfo
from extensions.tools.password_generator import (
    MAX_PASSWORD_LENGTH,
    PasswordGenerator,
    PasswordSelector,
    PasswordView,
)
from migrations import v3_3_0_events_guild_id
from utils.enums import StatTypeEnum
from utils.orm_database import Base, ORMDataBase
from utils.orm_database.models import Settings


def _make_mock_bot(session_maker: async_sessionmaker[AsyncSession] | None = None) -> MagicMock:
    bot = MagicMock()
    bot.boot_time = datetime.now(tz=SERVER_TZ)
    bot.logger = MagicMock()
    bot.guilds = []
    bot.latency = 0.042
    bot.wait_until_ready = AsyncMock()
    bot.db = MagicMock()
    bot.db.session_maker = session_maker
    bot.db.get_setting = AsyncMock(return_value=None)
    bot.get_or_fetch_user = AsyncMock(return_value=None)
    bot.fetch_user = AsyncMock(return_value=None)
    bot.add_view = MagicMock()
    return bot


def _make_member(
    user_id: int,
    *,
    name: str = "User",
    bot: bool = False,
    role_ids: list[int] | None = None,
    admin: bool = False,
    manage_guild: bool = False,
    guild: MagicMock | None = None,
    joined_at: datetime | None = None,
) -> MagicMock:
    member = MagicMock(spec=discord.Member)
    member.id = user_id
    member.name = name
    member.global_name = name
    member.bot = bot
    member.mention = f"<@{user_id}>"
    member.display_avatar = SimpleNamespace(url=f"https://cdn.example/{user_id}.png")
    member.top_role = SimpleNamespace(mention="@Member")
    member.created_at = datetime(2020, 1, 1, tzinfo=SERVER_TZ)
    member.joined_at = joined_at
    member.roles = [SimpleNamespace(id=rid) for rid in (role_ids or [])]
    member.guild_permissions = SimpleNamespace(administrator=admin, manage_guild=manage_guild)
    member.guild = guild or SimpleNamespace(id=100)
    member.send = AsyncMock()
    member.configure_mock(**{"__str__.return_value": name})
    return member


def _make_ctx(
    author: MagicMock,
    guild: Any = None,
    bot: MagicMock | None = None,
) -> MagicMock:
    ctx = MagicMock(spec=discord.ApplicationContext)
    ctx.author = author
    ctx.guild = guild
    ctx.bot = bot
    ctx.response = MagicMock()
    ctx.response.send_message = AsyncMock()
    ctx.response.send_modal = AsyncMock()
    ctx.respond = AsyncMock()
    ctx.interaction = MagicMock()
    ctx.interaction.user = author
    ctx.interaction.guild_id = guild.id if guild is not None else None
    ctx.interaction.response = MagicMock()
    ctx.interaction.response.send_message = AsyncMock()
    ctx.interaction.response.send_modal = AsyncMock()
    return ctx


def _make_interaction(user: MagicMock | None, guild_id: int | None = 100) -> MagicMock:
    interaction = MagicMock(spec=discord.Interaction)
    interaction.user = user
    interaction.guild_id = guild_id
    interaction.response = MagicMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.send_modal = AsyncMock()
    return interaction


class TestPasswordGenerator(unittest.IsolatedAsyncioTestCase):
    async def test_uses_secrets_and_sends_ephemeral(self) -> None:
        selector = PasswordSelector(length=12)
        interaction = _make_interaction(_make_member(1))

        with (
            patch.object(PasswordSelector, "values", new_callable=PropertyMock, return_value=["uppercase", "numbers"]),
            patch("extensions.tools.password_generator.secrets.choice", side_effect=lambda c: c[0]) as mock_choice,
        ):
            await selector.callback(interaction)

        self.assertEqual(mock_choice.call_count, 12)
        interaction.response.send_message.assert_awaited_once()
        args, kwargs = interaction.response.send_message.call_args
        self.assertEqual(args[0], "A" * 12)
        self.assertTrue(kwargs["ephemeral"])
        self.assertIn("your password", selector.placeholder or "")

    async def test_empty_selection_returns_ephemeral_error(self) -> None:
        selector = PasswordSelector(length=12)
        interaction = _make_interaction(_make_member(1))

        with patch.object(PasswordSelector, "values", new_callable=PropertyMock, return_value=[]):
            await selector.callback(interaction)

        interaction.response.send_message.assert_awaited_once()
        _, kwargs = interaction.response.send_message.call_args
        self.assertTrue(kwargs["ephemeral"])

    async def test_generate_password_validates_bounds_and_typo_fixed(self) -> None:
        with patch("extensions.tools.password_generator.CustomLogger"):
            cog = PasswordGenerator(_make_mock_bot())
        ctx = _make_ctx(_make_member(1))

        await cog.generate_password.callback(cog, ctx, 0)  # type: ignore[misc,arg-type]
        ctx.response.send_message.assert_awaited_once()
        self.assertTrue(ctx.response.send_message.call_args.kwargs["ephemeral"])

        ctx.response.send_message.reset_mock()
        await cog.generate_password.callback(cog, ctx, MAX_PASSWORD_LENGTH + 1)  # type: ignore[misc,arg-type]
        ctx.response.send_message.assert_awaited_once()
        self.assertTrue(ctx.response.send_message.call_args.kwargs["ephemeral"])

        ctx.response.send_message.reset_mock()
        await cog.generate_password.callback(cog, ctx, 16)  # type: ignore[misc,arg-type]
        args, kwargs = ctx.response.send_message.call_args
        self.assertIn("your password", args[0])
        self.assertTrue(kwargs["ephemeral"])
        self.assertIsInstance(kwargs["view"], PasswordView)


class TestNatoTranslator(unittest.IsolatedAsyncioTestCase):
    async def test_translates_and_logs_debug_for_unknown_chars(self) -> None:
        with patch("extensions.fun.nato_translate.CustomLogger") as mock_logger_cls:
            logger_inst = mock_logger_cls.return_value
            cog = NatoTranslator(_make_mock_bot())
        ctx = _make_ctx(_make_member(1))

        await cog.nato_translator.callback(cog, ctx, "a 1!ä")  # type: ignore[misc,arg-type]

        logger_inst.warning.assert_not_called()
        logger_inst.debug.assert_called_once()
        ctx.response.send_message.assert_awaited_once()
        _, kwargs = ctx.response.send_message.call_args
        self.assertTrue(kwargs["ephemeral"])
        self.assertEqual(kwargs["embed"].description, "ALPHA | 1 ALPHA-ECHO")

    async def test_long_output_sends_bytesio_file_ephemerally(self) -> None:
        with patch("extensions.fun.nato_translate.CustomLogger"):
            cog = NatoTranslator(_make_mock_bot())
        ctx = _make_ctx(_make_member(1))

        await cog.nato_translator.callback(cog, ctx, "a" * 500)  # type: ignore[misc,arg-type]

        ctx.response.send_message.assert_awaited_once()
        _, kwargs = ctx.response.send_message.call_args
        self.assertTrue(kwargs["ephemeral"])
        self.assertIsInstance(kwargs["file"], discord.File)

    async def test_only_unsupported_chars_returns_ephemeral_notice(self) -> None:
        with patch("extensions.fun.nato_translate.CustomLogger"):
            cog = NatoTranslator(_make_mock_bot())
        ctx = _make_ctx(_make_member(1))

        await cog.nato_translator.callback(cog, ctx, "!!!")  # type: ignore[misc,arg-type]

        ctx.response.send_message.assert_awaited_once()
        args, kwargs = ctx.response.send_message.call_args
        self.assertIn("No translatable", args[0])
        self.assertTrue(kwargs["ephemeral"])


class TestNoooo(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_bot_target(self) -> None:
        with patch("extensions.fun.noooo.CustomLogger"):
            cog = Noooo(_make_mock_bot())
        author = _make_member(1, name="Sender")
        target_bot = _make_member(2, name="BotUser", bot=True)
        ctx = _make_ctx(author, guild=SimpleNamespace(id=100))

        await cog.noooo.callback(cog, ctx, target_bot)  # type: ignore[misc,arg-type]

        target_bot.send.assert_not_awaited()
        ctx.response.send_message.assert_awaited_once()
        self.assertTrue(ctx.response.send_message.call_args.kwargs["ephemeral"])

    async def test_sends_dm_with_display_avatar_and_handles_forbidden(self) -> None:
        with patch("extensions.fun.noooo.CustomLogger"):
            cog = Noooo(_make_mock_bot())
        author = _make_member(1, name="Sender")
        target = _make_member(2, name="Target")
        ctx = _make_ctx(author, guild=SimpleNamespace(id=100))

        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.json = AsyncMock(return_value={"reason": "Politely no."})
        mock_get_cm = AsyncMock()
        mock_get_cm.__aenter__.return_value = mock_resp
        mock_session = MagicMock()
        mock_session.get.return_value = mock_get_cm
        mock_session_cm = AsyncMock()
        mock_session_cm.__aenter__.return_value = mock_session

        with patch("extensions.fun.noooo.aiohttp.ClientSession", return_value=mock_session_cm):
            await cog.noooo.callback(cog, ctx, target)  # type: ignore[misc,arg-type]

        target.send.assert_awaited_once()
        sent_embed = target.send.call_args.kwargs["embed"]
        self.assertEqual(sent_embed.author.icon_url, author.display_avatar.url)
        self.assertTrue(ctx.response.send_message.call_args.kwargs["ephemeral"])

        # Now test Forbidden on target.send
        ctx.response.send_message.reset_mock()
        target.send.side_effect = discord.Forbidden(MagicMock(), "DMs closed")
        with patch("extensions.fun.noooo.aiohttp.ClientSession", return_value=mock_session_cm):
            await cog.noooo.callback(cog, ctx, target)  # type: ignore[misc,arg-type]

        self.assertIn("Could not deliver", ctx.response.send_message.call_args.args[0])
        self.assertTrue(ctx.response.send_message.call_args.kwargs["ephemeral"])

    async def test_handles_http_error(self) -> None:
        with patch("extensions.fun.noooo.CustomLogger"):
            cog = Noooo(_make_mock_bot())
        ctx = _make_ctx(_make_member(1), guild=SimpleNamespace(id=100))
        target = _make_member(2)

        with patch("extensions.fun.noooo.aiohttp.ClientSession", side_effect=aiohttp.ClientError("boom")):
            await cog.noooo.callback(cog, ctx, target)  # type: ignore[misc,arg-type]

        target.send.assert_not_awaited()
        self.assertTrue(ctx.response.send_message.call_args.kwargs["ephemeral"])


class TestUserInfo(unittest.IsolatedAsyncioTestCase):
    async def test_inverted_role_check_fixed_regular_user_cannot_view_team_stats(self) -> None:
        bot = _make_mock_bot()
        bot.db.get_setting = AsyncMock(return_value=Settings(setting="TeamRole", guild=100, value=999))
        with patch("extensions.stats.userinfo.CustomLogger"):
            cog = UserInfo(bot)
        cog.stats_repo = MagicMock()
        cog.stats_repo.get_user_stat_total = AsyncMock(return_value=42)
        cog.infractions_repo = MagicMock()
        cog.infractions_repo.get_infraction = AsyncMock(return_value=[])

        guild = MagicMock(spec=discord.Guild)
        guild.id = 100
        regular_caller = _make_member(1, name="Regular", role_ids=[111], guild=guild)
        team_target = _make_member(2, name="TeamMember", role_ids=[999], guild=guild, joined_at=None)
        guild.get_or_fetch = AsyncMock(return_value=team_target)
        ctx = _make_ctx(regular_caller, guild=guild, bot=bot)

        await cog.slash_test_command.callback(cog, ctx, team_target)

        # Must NOT query private stats or infractions for team_target when caller lacks TeamRole
        cog.stats_repo.get_user_stat_total.assert_not_awaited()
        cog.infractions_repo.get_infraction.assert_not_awaited()
        ctx.response.send_message.assert_awaited_once()
        self.assertTrue(ctx.response.send_message.call_args.kwargs["ephemeral"])

    async def test_team_member_can_view_regular_user_stats_and_single_infraction(self) -> None:
        bot = _make_mock_bot()
        bot.db.get_setting = AsyncMock(return_value=Settings(setting="TeamRole", guild=100, value=999))
        with patch("extensions.stats.userinfo.CustomLogger"):
            cog = UserInfo(bot)
        cog.stats_repo = MagicMock()
        cog.stats_repo.get_user_stat_total = AsyncMock(return_value=120)
        single_inf = Infractions(
            case_id=7,
            user_id=2,
            guild=100,
            infraction="Warn",
            reason="Test",
            date=datetime(2025, 1, 1, tzinfo=SERVER_TZ),
        )
        cog.infractions_repo = MagicMock()
        cog.infractions_repo.get_infraction = AsyncMock(return_value=single_inf)

        guild = MagicMock(spec=discord.Guild)
        guild.id = 100
        team_caller = _make_member(1, name="TeamCaller", role_ids=[999], guild=guild)
        regular_target = _make_member(2, name="Target", role_ids=[], guild=guild, joined_at=None)
        guild.get_or_fetch = AsyncMock(return_value=regular_target)
        ctx = _make_ctx(team_caller, guild=guild, bot=bot)

        await cog.slash_test_command.callback(cog, ctx, regular_target)

        self.assertEqual(cog.stats_repo.get_user_stat_total.await_count, 3)
        cog.infractions_repo.get_infraction.assert_awaited_once()
        ctx.response.send_message.assert_awaited_once()
        self.assertTrue(ctx.response.send_message.call_args.kwargs["ephemeral"])

    async def test_dm_context_and_empty_infraction_button_guarded(self) -> None:
        bot = _make_mock_bot()
        with patch("extensions.stats.userinfo.CustomLogger"):
            cog = UserInfo(bot)
        ctx = _make_ctx(_make_member(1), guild=None, bot=bot)

        await cog.slash_test_command.callback(cog, ctx, None)
        ctx.response.send_message.assert_awaited_once()
        self.assertTrue(ctx.response.send_message.call_args.kwargs["ephemeral"])

        # InfractionButton with empty list [] must not crash ContainerPaginator
        mock_repo = MagicMock()
        mock_repo.get_infraction = AsyncMock(return_value=[])
        btn = InfractionButton(client=bot, target=_make_member(2), infractions_repo=mock_repo)
        interaction = _make_interaction(_make_member(1))

        await btn.callback(interaction)
        interaction.response.send_message.assert_awaited_once()
        self.assertTrue(interaction.response.send_message.call_args.kwargs["ephemeral"])


class TestUserStatsRepository(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.session_maker: async_sessionmaker[AsyncSession] = async_sessionmaker(self.engine, expire_on_commit=False)
        ORMDataBase._discover_models(SimpleNamespace(logger=None))  # type: ignore[arg-type]
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.repo = UserStatsRepository(self.session_maker)

    async def asyncTearDown(self) -> None:
        await self.engine.dispose()

    async def test_atomic_upsert_and_bulk_delete_filters(self) -> None:
        u1 = SimpleNamespace(id=1)
        u2 = SimpleNamespace(id=2)
        g1 = SimpleNamespace(id=10)
        g2 = SimpleNamespace(id=20)

        await self.repo.update_user_stat(u1, StatTypeEnum.MessagesSent, 5, g1)  # type: ignore[arg-type]
        await self.repo.update_user_stat(u1, StatTypeEnum.MessagesSent, 7, g1)  # type: ignore[arg-type]
        await self.repo.update_user_stat(u1, StatTypeEnum.MessagesSent, 3, g2)  # type: ignore[arg-type]
        await self.repo.update_user_stat(u2, StatTypeEnum.MessagesSent, 9, g1)  # type: ignore[arg-type]

        self.assertEqual(await self.repo.get_user_stat_total(u1, StatTypeEnum.MessagesSent, g1), 12)  # type: ignore[arg-type]
        self.assertEqual(await self.repo.get_user_stat_total(u1, StatTypeEnum.MessagesSent, g2), 3)  # type: ignore[arg-type]

        # Delete by user across all guilds
        await self.repo.delete_user_stats(u1, StatTypeEnum.MessagesSent, None)  # type: ignore[arg-type]
        self.assertEqual(await self.repo.get_user_stat_total(u1, StatTypeEnum.MessagesSent, g1), 0)  # type: ignore[arg-type]
        self.assertEqual(await self.repo.get_user_stat_total(u1, StatTypeEnum.MessagesSent, g2), 0)  # type: ignore[arg-type]
        self.assertEqual(await self.repo.get_user_stat_total(u2, StatTypeEnum.MessagesSent, g1), 9)  # type: ignore[arg-type]

        # Delete by guild across all users
        await self.repo.delete_user_stats(None, StatTypeEnum.MessagesSent, g1)  # type: ignore[arg-type]
        self.assertEqual(await self.repo.get_user_stat_total(u2, StatTypeEnum.MessagesSent, g1), 0)  # type: ignore[arg-type]

    async def test_update_user_stat_recovers_from_integrity_error_race(self) -> None:
        u1 = SimpleNamespace(id=1)
        g1 = SimpleNamespace(id=10)
        await self.repo.update_user_stat(u1, StatTypeEnum.VoiceTime, 10, g1)  # type: ignore[arg-type]

        # Simulate initial UPDATE returning rowcount=0 followed by IntegrityError on INSERT
        class _FakeResult:
            rowcount = 0

        first_call = True
        orig_execute = AsyncSession.execute

        async def _patched_execute(self_sess: AsyncSession, stmt, *args, **kwargs):
            nonlocal first_call
            if first_call:
                first_call = False
                return _FakeResult()
            return await orig_execute(self_sess, stmt, *args, **kwargs)

        with (
            patch.object(AsyncSession, "execute", new=_patched_execute),
            patch.object(AsyncSession, "begin_nested", side_effect=IntegrityError("dup", {}, Exception())),
        ):
            await self.repo.update_user_stat(u1, StatTypeEnum.VoiceTime, 5, g1)  # type: ignore[arg-type]

        self.assertEqual(await self.repo.get_user_stat_total(u1, StatTypeEnum.VoiceTime, g1), 15)  # type: ignore[arg-type]


class TestBotStats(unittest.IsolatedAsyncioTestCase):
    def _make_voice_state(
        self,
        channel_id: int | None,
        guild_id: int = 100,
        *,
        afk_channel_id: int | None = None,
        self_deaf: bool = False,
        deaf: bool = False,
    ) -> MagicMock:
        state = MagicMock(spec=discord.VoiceState)
        state.self_deaf = self_deaf
        state.deaf = deaf
        if channel_id is None:
            state.channel = None
        else:
            guild = MagicMock(spec=discord.Guild)
            guild.id = guild_id
            guild.afk_channel = SimpleNamespace(id=afk_channel_id) if afk_channel_id is not None else None
            channel = MagicMock(spec=discord.VoiceChannel)
            channel.id = channel_id
            channel.guild = guild
            state.channel = channel
        return state

    async def test_avg_latency_empty_and_tasks_not_started_in_init(self) -> None:
        bot = _make_mock_bot()
        with patch("extensions.stats.botstats.CustomLogger"):
            cog = BotStats(bot)

        self.assertEqual(cog.avg_latency(), 0.0)
        self.assertFalse(cog.avg_ping.is_running())
        self.assertFalse(cog.save_voice_to_db.is_running())

        cog.pings = [0.05, 0.15]
        self.assertAlmostEqual(cog.avg_latency(), 100.0)

    async def test_voice_state_ignores_bots_afk_deaf_and_handles_guild_switch(self) -> None:
        bot = _make_mock_bot()
        with patch("extensions.stats.botstats.CustomLogger"):
            cog = BotStats(bot)
        cog.user_stats_repo = MagicMock()
        cog.user_stats_repo.update_user_stat = AsyncMock()

        # Bot is ignored
        bot_member = _make_member(1, bot=True)
        await cog.on_voice_state_update(bot_member, self._make_voice_state(None), self._make_voice_state(10, 100))
        self.assertEqual(cog.voice_time_cache, {})

        # AFK channel is ignored
        user = _make_member(2)
        await cog.on_voice_state_update(
            user,
            self._make_voice_state(None),
            self._make_voice_state(99, 100, afk_channel_id=99),
        )
        self.assertEqual(cog.voice_time_cache, {})

        # Server deaf is ignored
        await cog.on_voice_state_update(
            user,
            self._make_voice_state(None),
            self._make_voice_state(10, 100, deaf=True),
        )
        self.assertEqual(cog.voice_time_cache, {})

        # Join guild 100 -> switch to guild 200 (must flush guild 100 and start guild 200)
        state_g1 = self._make_voice_state(10, 100)
        state_g2 = self._make_voice_state(20, 200)
        await cog.on_voice_state_update(user, self._make_voice_state(None), state_g1)
        timed = cog._get_user(100, 2)
        self.assertIsNotNone(timed)
        assert timed is not None
        timed.time -= 60.0

        await cog.on_voice_state_update(user, state_g1, state_g2)

        cog.user_stats_repo.update_user_stat.assert_awaited_once()
        call_kwargs = cog.user_stats_repo.update_user_stat.call_args.kwargs
        self.assertEqual(call_kwargs["guild"].id, 100)
        self.assertGreaterEqual(call_kwargs["value"], 60)
        self.assertIsNone(cog._get_user(100, 2))
        self.assertIsNotNone(cog._get_user(200, 2))

    async def test_save_voice_to_db_snapshot_does_not_resurrect_left_user(self) -> None:
        bot = _make_mock_bot()
        with patch("extensions.stats.botstats.CustomLogger"):
            cog = BotStats(bot)

        user = _make_member(5)
        guild = MagicMock(spec=discord.Guild)
        guild.id = 100
        cog._add_or_update_user(user, guild)
        entry = cog._get_user(100, 5)
        assert entry is not None
        entry.time -= 30.0

        async def _remove_during_await(**kwargs) -> None:
            # Simulate user leaving voice while DB write is in-flight
            cog._delete_user(100, 5)

        cog.user_stats_repo = MagicMock()
        cog.user_stats_repo.update_user_stat = AsyncMock(side_effect=_remove_during_await)

        await cog.save_voice_to_db.coro(cog)

        # User must stay deleted (not re-inserted into cache)
        self.assertIsNone(cog._get_user(100, 5))
        cog.user_stats_repo.update_user_stat.assert_awaited_once()

    async def test_cog_unload_cancels_running_tasks(self) -> None:
        bot = _make_mock_bot()
        with patch("extensions.stats.botstats.CustomLogger"):
            cog = BotStats(bot)

        with (
            patch.object(cog.avg_ping, "is_running", return_value=True),
            patch.object(cog.avg_ping, "cancel") as cancel_ping,
            patch.object(cog.save_voice_to_db, "is_running", return_value=True),
            patch.object(cog.save_voice_to_db, "cancel") as cancel_save,
        ):
            cog.cog_unload()

        cancel_ping.assert_called_once()
        cancel_save.assert_called_once()


class TestEventMigrationAndRepository(unittest.IsolatedAsyncioTestCase):
    async def test_migration_adds_guild_id_and_is_idempotent(self) -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as conn:
                # No-op when Events table does not exist yet
                await v3_3_0_events_guild_id.migrate(conn)

                # Create legacy Events table without guild_id
                await conn.execute(
                    text(
                        'CREATE TABLE "Events" ('
                        "id VARCHAR PRIMARY KEY, "
                        "host BIGINT NOT NULL, "
                        "name VARCHAR NOT NULL, "
                        "time DATETIME NOT NULL, "
                        "mode VARCHAR NOT NULL)"
                    )
                )
                await v3_3_0_events_guild_id.migrate(conn)
                # Run a second time to verify idempotency
                await v3_3_0_events_guild_id.migrate(conn)

                def _inspect_cols(sync_conn) -> set[str]:
                    return {c["name"] for c in inspect(sync_conn).get_columns("Events")}

                cols = await conn.run_sync(_inspect_cols)
                self.assertIn("guild_id", cols)
        finally:
            await engine.dispose()

    async def test_event_repository_guild_isolation(self) -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        session_maker: async_sessionmaker[AsyncSession] = async_sessionmaker(engine, expire_on_commit=False)
        ORMDataBase._discover_models(SimpleNamespace(logger=None))  # type: ignore[arg-type]
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        try:
            repo = EventRepository(session_maker)
            future = datetime.now(tz=SERVER_TZ) + timedelta(hours=2)
            ev1 = await repo.create_event(host=1, name="G1 Event", time=future, invites=[], mode="OPEN", guild_id=100)
            ev2 = await repo.create_event(host=2, name="G2 Event", time=future, invites=[], mode="OPEN", guild_id=200)

            g1_events = await repo.get_events(guild_id=100)
            self.assertEqual([e.id for e in g1_events], [ev1])
            self.assertEqual(g1_events[0].guild_id, 100)

            self.assertIsNone(await repo.get_event_by_id(ev1, guild_id=200))
            self.assertIsNotNone(await repo.get_event_by_id(ev1, guild_id=100))
            self.assertFalse(await repo.update_event(id=ev1, name="Hacked", guild_id=200))
            self.assertFalse(await repo.delete_event(ev1, guild_id=200))
            self.assertTrue(await repo.delete_event(ev2, guild_id=200))
        finally:
            await engine.dispose()


class TestEventReminderSecurityAndBugs(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.session_maker: async_sessionmaker[AsyncSession] = async_sessionmaker(self.engine, expire_on_commit=False)
        ORMDataBase._discover_models(SimpleNamespace(logger=None))  # type: ignore[arg-type]
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.repo = EventRepository(self.session_maker)
        self.bot = _make_mock_bot(self.session_maker)
        with patch("extensions.fun.event_reminder.CustomLogger"):
            self.cog = EventReminder(self.bot)

    async def asyncTearDown(self) -> None:
        await self.engine.dispose()

    async def test_edit_and_delete_reject_non_host_and_support_pipe_in_name(self) -> None:
        future = (datetime.now(tz=SERVER_TZ) + timedelta(days=1)).replace(second=0, microsecond=0)
        await self.repo.create_event(
            host=10,
            name="Raid | Part 1",
            time=future,
            invites=[],
            mode="OPEN",
            guild_id=100,
        )
        choice = f"Raid | Part 1 | {future.strftime('%H:%M %d.%m.%Y')}"
        guild = SimpleNamespace(id=100)

        # Attacker (id=99) tries to edit/delete host's event
        attacker_ctx = _make_ctx(_make_member(99), guild=guild, bot=self.bot)
        await self.cog.edit.callback(self.cog, attacker_ctx, choice)
        attacker_ctx.interaction.response.send_modal.assert_not_awaited()
        attacker_ctx.interaction.response.send_message.assert_awaited_once()
        self.assertTrue(attacker_ctx.interaction.response.send_message.call_args.kwargs["ephemeral"])

        attacker_ctx.interaction.response.send_message.reset_mock()
        await self.cog.delete.callback(self.cog, attacker_ctx, choice)
        attacker_ctx.interaction.response.send_modal.assert_not_awaited()
        self.assertTrue(attacker_ctx.interaction.response.send_message.call_args.kwargs["ephemeral"])

        # Real host (id=10) succeeds even with " | " in event name
        host_ctx = _make_ctx(_make_member(10), guild=guild, bot=self.bot)
        await self.cog.edit.callback(self.cog, host_ctx, choice)
        host_ctx.interaction.response.send_modal.assert_awaited_once()

    async def test_modal_callbacks_enforce_host_ownership(self) -> None:
        future = (datetime.now(tz=SERVER_TZ) + timedelta(days=1)).replace(second=0, microsecond=0)
        ev_id = await self.repo.create_event(host=10, name="Raid", time=future, invites=[], mode="OPEN", guild_id=100)
        ev = await self.repo.get_event_by_id(ev_id, guild_id=100)
        assert ev is not None

        ctx = _make_ctx(_make_member(10), guild=SimpleNamespace(id=100), bot=self.bot)
        attacker = _make_interaction(_make_member(99), guild_id=100)

        edit_modal = EventEditModal(ctx, self.bot, ev, event_repo=self.repo, title="Edit")
        await edit_modal.callback(attacker)
        self.assertIn("only edit", attacker.response.send_message.call_args.args[0])
        self.assertTrue(attacker.response.send_message.call_args.kwargs["ephemeral"])

        attacker.response.send_message.reset_mock()
        del_modal = EventDeleteModal(ctx, self.bot, ev, event_repo=self.repo, title="Delete")
        await del_modal.callback(attacker)
        self.assertIn("only delete", attacker.response.send_message.call_args.args[0])
        self.assertTrue(attacker.response.send_message.call_args.kwargs["ephemeral"])

        attacker.response.send_message.reset_mock()
        inv_modal = EventInviteModal(ctx, self.bot, [ev], event_repo=self.repo, title="Invite")
        with patch.object(discord.ui.Select, "values", new_callable=PropertyMock, return_value=[ev.id]):
            await inv_modal.callback(attacker)
        self.assertIn("only invite", attacker.response.send_message.call_args.args[0])
        self.assertTrue(attacker.response.send_message.call_args.kwargs["ephemeral"])

    async def test_invite_request_view_receives_event_object_and_sends_ephemeral(self) -> None:
        future = (datetime.now(tz=SERVER_TZ) + timedelta(days=1)).replace(second=0, microsecond=0)
        ev_id = await self.repo.create_event(
            host=10, name="Secret Raid", time=future, invites=[], mode="INVITE_ONLY", guild_id=100
        )
        ev = await self.repo.get_event_by_id(ev_id, guild_id=100)
        assert ev is not None

        host_user = _make_member(10, name="Host")
        requester = _make_member(20, name="Requester")
        self.bot.get_or_fetch_user = AsyncMock(return_value=host_user)

        ctx = _make_ctx(requester, guild=SimpleNamespace(id=100), bot=self.bot)
        modal = EventRequestInviteModal(ctx, self.bot, [ev], event_repo=self.repo, title="Request")
        req_interaction = _make_interaction(requester, guild_id=100)

        with patch.object(discord.ui.Select, "values", new_callable=PropertyMock, return_value=[ev.id]):
            await modal.callback(req_interaction)

        host_user.send.assert_awaited_once()
        sent_view = host_user.send.call_args.kwargs["view"]
        self.assertIsInstance(sent_view, InviteRequestView)
        self.assertIsInstance(sent_view.event, GuildEvent)

        # Host clicks Accept -> must not raise AttributeError and must reply ephemerally
        host_interaction = _make_interaction(host_user, guild_id=None)
        await sent_view._respond(host_interaction, True)
        requester.send.assert_awaited_once()
        self.assertTrue(host_interaction.response.send_message.call_args.kwargs["ephemeral"])

        # Host clicks Reject -> polite ephemeral decline
        host_interaction.response.send_message.reset_mock()
        await sent_view._respond(host_interaction, False)
        self.assertIn("declined", host_interaction.response.send_message.call_args.args[0])
        self.assertTrue(host_interaction.response.send_message.call_args.kwargs["ephemeral"])

    async def test_participation_view_unique_custom_ids_and_ephemeral_reject(self) -> None:
        future = (datetime.now(tz=SERVER_TZ) + timedelta(days=1)).replace(second=0, microsecond=0)
        ev1 = GuildEvent(id="ev-1", guild_id=100, host=10, name="A", time=future, invites=[], mode="OPEN")
        ev2 = GuildEvent(id="ev-2", guild_id=100, host=10, name="B", time=future, invites=[], mode="OPEN")

        view1 = ParticipationView(self.bot, ev1, event_repo=self.repo)
        view2 = ParticipationView(self.bot, ev2, event_repo=self.repo)
        ids1 = {item.custom_id for item in view1.children}  # type: ignore[attr-defined]
        ids2 = {item.custom_id for item in view2.children}  # type: ignore[attr-defined]
        self.assertTrue(ids1.isdisjoint(ids2))

        # Test InviteReminderSelectModal converts string values to ints
        ev_id = await self.repo.create_event(
            host=10, name="A", time=future, invites=[_make_member(20)], mode="OPEN", guild_id=100
        )
        ev_db = await self.repo.get_event_by_id(ev_id, guild_id=100)
        assert ev_db is not None
        rem_modal = InviteReminderSelectModal(self.bot, ev_db, 20, True, event_repo=self.repo, title="Rem")
        guest_interaction = _make_interaction(_make_member(20))
        with patch.object(discord.ui.Select, "values", new_callable=PropertyMock, return_value=["60", "600"]):
            await rem_modal.callback(guest_interaction)

        conf = await self.repo.get_confirmation_for_event_and_user(event_id=ev_id, guest=20)
        assert conf is not None
        self.assertEqual(conf.reminders, [0, 60, 600])
        self.assertTrue(guest_interaction.response.send_message.call_args.kwargs["ephemeral"])

    async def test_reminder_loop_notifies_all_guests_before_deleting_event(self) -> None:
        past = datetime.now(tz=SERVER_TZ) - timedelta(seconds=5)
        guest1 = _make_member(101, name="Guest1")
        guest2 = _make_member(102, name="Guest2")
        ev_id = await self.repo.create_event(
            host=10, name="Launch", time=past, invites=[guest1, guest2], mode="OPEN", guild_id=100
        )
        await self.repo.update_confirmation(event_id=ev_id, guest=101, confirmation=True, reminders=[0])
        await self.repo.update_confirmation(event_id=ev_id, guest=102, confirmation=True, reminders=[0])

        user_map = {101: guest1, 102: guest2}
        self.bot.fetch_user = AsyncMock(side_effect=lambda uid: user_map[uid])

        await self.cog.reminder_loop.coro(self.cog)

        # Both guests must receive the start DM, and event is deleted afterwards
        guest1.send.assert_awaited_once()
        guest2.send.assert_awaited_once()
        self.assertIsNone(await self.repo.get_event_by_id(ev_id))

    async def test_event_choices_filters_by_guild_and_caps_at_25(self) -> None:
        future = datetime.now(tz=SERVER_TZ) + timedelta(days=2)
        for i in range(27):
            await self.repo.create_event(host=10, name=f"Ev{i}", time=future, invites=[], mode="OPEN", guild_id=100)
        await self.repo.create_event(host=10, name="OtherGuild", time=future, invites=[], mode="OPEN", guild_id=200)

        auto_ctx = MagicMock(spec=discord.AutocompleteContext)
        auto_ctx.bot = self.bot
        auto_ctx.interaction = MagicMock()
        auto_ctx.interaction.user = _make_member(10)
        auto_ctx.interaction.guild_id = 100

        choices = await event_choices(auto_ctx)
        self.assertEqual(len(choices), 25)
        self.assertTrue(all("OtherGuild" not in c for c in choices))

    async def test_request_invite_filters_by_guild(self) -> None:
        future = datetime.now(tz=SERVER_TZ) + timedelta(days=1)
        await self.repo.create_event(host=10, name="OtherGuildEv", time=future, invites=[], mode="OPEN", guild_id=200)
        ctx = _make_ctx(_make_member(20), guild=SimpleNamespace(id=100), bot=self.bot)

        await self.cog.request_invite.callback(self.cog, ctx)

        ctx.response.send_modal.assert_not_awaited()
        ctx.respond.assert_awaited_once()
        self.assertTrue(ctx.respond.call_args.kwargs["ephemeral"])

    async def test_cog_unload_cancels_reminder_loop(self) -> None:
        with (
            patch.object(self.cog.reminder_loop, "is_running", return_value=True),
            patch.object(self.cog.reminder_loop, "cancel") as mock_cancel,
        ):
            self.cog.cog_unload()
        mock_cancel.assert_called_once()


if __name__ == "__main__":
    unittest.main()
