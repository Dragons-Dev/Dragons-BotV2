from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import tempfile
from typing import Any, cast
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from discord.ext import commands
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from extensions.administration import extensions_commands, settings as settings_module
from extensions.administration.extensions_commands import ExtensionsCommands
from extensions.administration.feedback import Feedback, FeedbackModal
from extensions.administration.models import BotStatus
from extensions.administration.repository import BotStatusRepository
from extensions.administration.settings import REMOVE_SETTING_VALUE, SettingsCog, value_choices
from extensions.commandgroups import CommandGroups
from extensions.internal.enabled_commands import EnabledCommands, autocomplete_commands
from extensions.internal.error_handler import ErrorHandler
from extensions.internal.models import EnabledCommands as EnabledCommandsModel
from extensions.internal.repository import EnabledCommandsRepository
from extensions.internal.sts_clear import STSClear
from extensions.internal.webhooks import InternalHooks
from utils.classes import CommandDisabledError, InsufficientPermission
from utils.enums import SettingsEnum, WebhookType
from utils.orm_database.models import Base, Settings


class TestCommandGroups(unittest.TestCase):
    def test_unused_join2create_group_and_logger_removed(self):
        bot = MagicMock()
        cog = CommandGroups(bot)
        self.assertFalse(hasattr(cog, "join2create"))
        self.assertFalse(hasattr(cog, "logger"))
        for expected in ("mod", "event", "user", "economy", "gamble"):
            self.assertTrue(hasattr(cog, expected))


class TestAdminAndInternalRepositories(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.session_maker = async_sessionmaker(self.engine, expire_on_commit=False)

    async def asyncTearDown(self):
        await self.engine.dispose()

    async def test_bot_status_repository_get_by_id_list_all_and_zero_id(self):
        repo = BotStatusRepository(self.session_maker)
        await repo.create_bot_status(discord.ActivityType.playing, discord.Status.online, "Test")
        all_rows = await repo.list_all()
        self.assertEqual(len(all_rows), 1)
        self.assertIsInstance(all_rows[0], BotStatus)
        self.assertIsNone(await repo.get_by_id(0))
        self.assertIsNone(await repo.get_bot_status(0))
        fetched = await repo.get_by_id(all_rows[0].id)
        self.assertIsNotNone(fetched)
        assert fetched is not None
        self.assertEqual(fetched.activity_name, "Test")

    async def test_enabled_commands_repository_get_disabled_commands_multi_guild(self):
        repo = EnabledCommandsRepository(self.session_maker)
        guild_a = MagicMock(spec=discord.Guild)
        guild_a.id = 101
        guild_b = MagicMock(spec=discord.Guild)
        guild_b.id = 202

        await repo.toggle_command(guild_a, "economy balance")
        await repo.toggle_command(guild_a, "feedback")
        await repo.toggle_command(guild_b, "feedback")
        await repo.toggle_command(guild_b, "feedback")  # re-enabled

        self.assertEqual(await repo.get_disabled_commands(guild_a), {"economy balance", "feedback"})
        self.assertEqual(await repo.get_disabled_commands(guild_b), set())
        self.assertTrue(issubclass(EnabledCommandsModel, Base))


class TestExtensionsCommands(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.logger_patch = patch("extensions.administration.extensions_commands.CustomLogger")
        self.logger_patch.start()
        self.addCleanup(self.logger_patch.stop)

    async def test_autocomplete_requires_owner_and_blocks_path_traversal(self):
        ctx = MagicMock(spec=discord.AutocompleteContext)
        ctx.bot = MagicMock()
        ctx.interaction = MagicMock()
        ctx.interaction.user = MagicMock(spec=discord.User)
        ctx.value = ""
        ctx.options = {"folder": "../utils"}

        ctx.bot.is_owner = AsyncMock(return_value=False)
        self.assertEqual(await extensions_commands.folder(ctx), [])
        self.assertEqual(await extensions_commands.extension(ctx), [])

        ctx.bot.is_owner = AsyncMock(return_value=True)
        folders = await extensions_commands.folder(ctx)
        self.assertIn("administration", folders)
        self.assertNotIn("internal", folders)
        self.assertEqual(await extensions_commands.extension(ctx), [])

        ctx.options = {"folder": "administration"}
        exts = await extensions_commands.extension(ctx)
        self.assertIn("settings", exts)
        self.assertNotIn("extensions_commands", exts)

    async def test_activate_and_deactivate_atomic_and_no_delete_after(self):
        bot = MagicMock()
        bot.boot_time = MagicMock()
        cog = ExtensionsCommands(bot)

        with tempfile.TemporaryDirectory() as tmpdir:
            store_path = Path(tmpdir) / "disabled.json"
            store_path.write_text(json.dumps({"extensions.administration.settings": False}), encoding="utf-8")

            ctx = MagicMock(spec=discord.ApplicationContext)
            ctx.respond = AsyncMock()

            with patch.object(extensions_commands, "DISABLED_STORE_PATH", store_path):
                await cog._set_extension_state(ctx, "../utils", "bot", enabled=True)
                self.assertIn("doesn't exist", ctx.respond.call_args.args[0])
                self.assertTrue(ctx.respond.call_args.kwargs["ephemeral"])
                self.assertNotIn("delete_after", ctx.respond.call_args.kwargs)

                ctx.respond.reset_mock()
                await cog._set_extension_state(ctx, "administration", "settings.py", enabled=True)
                self.assertTrue(
                    json.loads(store_path.read_text(encoding="utf-8"))["extensions.administration.settings"]
                )
                self.assertTrue(ctx.respond.call_args.kwargs["ephemeral"])
                self.assertNotIn("delete_after", ctx.respond.call_args.kwargs)


class TestFeedback(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.logger_patch = patch("extensions.administration.feedback.CustomLogger")
        self.logger_patch.start()
        self.addCleanup(self.logger_patch.stop)

    async def test_feedback_command_checks_channel_before_modal(self):
        bot = MagicMock()
        bot.boot_time = MagicMock()
        bot.db.get_setting = AsyncMock(return_value=None)
        cog = Feedback(bot)

        ctx = MagicMock(spec=discord.ApplicationContext)
        ctx.guild = MagicMock(spec=discord.Guild)
        ctx.respond = AsyncMock()
        ctx.response = MagicMock()
        ctx.response.send_modal = AsyncMock()

        await cast(Any, cog.feedback.callback)(cog, ctx)

        ctx.response.send_modal.assert_not_called()
        ctx.respond.assert_awaited_once()
        self.assertTrue(ctx.respond.call_args.kwargs["ephemeral"])

    async def test_feedback_modal_reports_error_when_send_fails(self):
        bot = MagicMock()
        bot.logger = MagicMock()
        guild = MagicMock(spec=discord.Guild)
        guild.id = 123
        channel = MagicMock(spec=discord.TextChannel)
        channel.send = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), "Forbidden"))
        guild.get_or_fetch = AsyncMock(return_value=channel)
        bot.db.get_setting = AsyncMock(
            return_value=Settings(guild=123, setting=SettingsEnum.FeedbackChannel, value=456)
        )

        modal = FeedbackModal(guild=guild, client=bot, title="Feedback Modal")
        modal.children[1].value = "Great server!"  # type: ignore[attr-defined]
        self.assertEqual(modal.children[1].max_length, 4000)  # type: ignore[attr-defined]

        interaction = MagicMock(spec=discord.Interaction)
        interaction.respond = AsyncMock()

        await modal.callback(interaction)

        channel.send.assert_awaited_once()
        interaction.respond.assert_awaited_once()
        self.assertIn("Failed to deliver", interaction.respond.call_args.args[0])
        self.assertTrue(interaction.respond.call_args.kwargs["ephemeral"])


class TestSettingsCog(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.logger_patch = patch("extensions.administration.settings.CustomLogger")
        self.logger_patch.start()
        self.addCleanup(self.logger_patch.stop)

        self.bot = MagicMock()
        self.bot.boot_time = MagicMock()
        self.bot.db = MagicMock()
        self.bot.db.update_setting = AsyncMock()
        self.bot.db.delete_setting = AsyncMock()

        self.guild = MagicMock(spec=discord.Guild)
        self.guild.id = 100

        self.team_role = MagicMock(spec=discord.Role)
        self.team_role.id = 201
        self.team_role.name = "Team"
        self.team_role.mention = "<@&201>"
        self.team_role.is_default.return_value = False

        self.everyone_role = MagicMock(spec=discord.Role)
        self.everyone_role.id = 100
        self.everyone_role.name = "@everyone"
        self.everyone_role.is_default.return_value = True

        self.text_channel = MagicMock(spec=discord.TextChannel)
        self.text_channel.id = 301
        self.text_channel.name = "general"
        self.text_channel.mention = "<#301>"

        self.voice_channel = MagicMock(spec=discord.VoiceChannel)
        self.voice_channel.id = 302
        self.voice_channel.name = "Join2Create"
        self.voice_channel.mention = "<#302>"

        self.guild.roles = [self.everyone_role, self.team_role]
        self.guild.channels = [self.text_channel, self.voice_channel]
        self.guild.get_role.side_effect = lambda rid: {201: self.team_role, 100: self.everyone_role}.get(rid)
        self.guild.get_channel.side_effect = lambda cid: {301: self.text_channel, 302: self.voice_channel}.get(cid)

    async def test_value_choices_blocks_unauthorized_and_filters_by_channel_type(self):
        regular = MagicMock(spec=discord.Member)
        regular.guild_permissions = discord.Permissions(administrator=False)
        regular.roles = []
        self.bot.db.get_setting = AsyncMock(return_value=Settings(guild=100, setting=SettingsEnum.TeamRole, value=201))

        ctx = MagicMock(spec=discord.AutocompleteContext)
        ctx.bot = self.bot
        ctx.value = ""
        ctx.options = {"setting": SettingsEnum.Join2CreateChannel.value}
        ctx.interaction = MagicMock()
        ctx.interaction.guild = self.guild
        ctx.interaction.user = regular

        self.assertEqual(await value_choices(ctx), [])

        admin = MagicMock(spec=discord.Member)
        admin.guild_permissions = discord.Permissions(administrator=True)
        admin.roles = []
        ctx.interaction.user = admin

        choices = await value_choices(ctx)
        values = [c.value for c in choices]
        self.assertIn(REMOVE_SETTING_VALUE, values)
        self.assertIn(str(self.voice_channel.id), values)
        self.assertNotIn(str(self.text_channel.id), values)

    async def test_setting_command_enforces_admin_for_team_role_and_channel_type(self):
        cog = SettingsCog(self.bot)
        team_member = MagicMock(spec=discord.Member)
        team_member.guild_permissions = discord.Permissions(administrator=False)
        team_member.roles = [self.team_role]

        ctx = MagicMock(spec=discord.ApplicationContext)
        ctx.guild = self.guild
        ctx.author = team_member
        ctx.respond = AsyncMock()

        # Non-admin cannot change TeamRole
        await cast(Any, cog.setting.callback)(cog, ctx, SettingsEnum.TeamRole.value, str(self.team_role.id))
        self.bot.db.update_setting.assert_not_called()
        self.assertTrue(ctx.respond.call_args.kwargs["ephemeral"])
        self.assertIn("administrators", ctx.respond.call_args.args[0])

        # Admin cannot set @everyone as TeamRole
        admin = MagicMock(spec=discord.Member)
        admin.guild_permissions = discord.Permissions(administrator=True)
        ctx.author = admin
        ctx.respond.reset_mock()
        await cast(Any, cog.setting.callback)(cog, ctx, SettingsEnum.TeamRole.value, str(self.everyone_role.id))
        self.bot.db.update_setting.assert_not_called()
        self.assertIn("@everyone", ctx.respond.call_args.args[0])

        # Wrong channel type for Join2CreateChannel rejected
        ctx.respond.reset_mock()
        await cast(Any, cog.setting.callback)(
            cog, ctx, SettingsEnum.Join2CreateChannel.value, str(self.text_channel.id)
        )
        self.bot.db.update_setting.assert_not_called()
        self.assertIn("VoiceChannel", ctx.respond.call_args.args[0])

        # Valid ID-based channel succeeds
        ctx.respond.reset_mock()
        await cast(Any, cog.setting.callback)(
            cog, ctx, SettingsEnum.Join2CreateChannel.value, str(self.voice_channel.id)
        )
        self.bot.db.update_setting.assert_awaited_once_with(
            setting=SettingsEnum.Join2CreateChannel, value=self.voice_channel.id, guild=self.guild
        )
        self.assertTrue(ctx.respond.call_args.kwargs["ephemeral"])
        self.assertIsNotNone(settings_module.CHANNEL_TYPE_BY_SETTING)


class TestEnabledCommandsAndErrorHandler(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.p1 = patch("extensions.internal.enabled_commands.CustomLogger")
        self.p2 = patch("extensions.internal.error_handler.CustomLogger")
        self.p1.start()
        self.p2.start()
        self.addCleanup(self.p1.stop)
        self.addCleanup(self.p2.stop)

    async def test_toggle_command_contexts_and_lockout_protection(self):
        bot = MagicMock()
        bot.boot_time = MagicMock()
        bot.db = MagicMock()
        bot.db.session_maker = MagicMock()
        cmd_feedback = MagicMock()
        cmd_feedback.name = "feedback"
        cmd_feedback.qualified_name = "feedback"
        bot.walk_application_commands.return_value = [cmd_feedback]

        cog = EnabledCommands(bot)
        self.assertEqual(cog.toggle_command.contexts, {discord.InteractionContextType.guild})

        ctx = MagicMock(spec=discord.ApplicationContext)
        ctx.guild = MagicMock(spec=discord.Guild)
        ctx.respond = AsyncMock()
        cog.enabled_commands_repo = MagicMock()
        cog.enabled_commands_repo.toggle_command = AsyncMock(return_value=False)

        # Cannot disable toggle-command
        await cast(Any, cog.toggle_command.callback)(cog, ctx, "🟢 toggle-command")
        cog.enabled_commands_repo.toggle_command.assert_not_called()
        self.assertTrue(ctx.respond.call_args.kwargs["ephemeral"])

        # Cannot toggle unknown command
        ctx.respond.reset_mock()
        await cast(Any, cog.toggle_command.callback)(cog, ctx, "nonexistent")
        cog.enabled_commands_repo.toggle_command.assert_not_called()

        # Valid command toggles
        ctx.respond.reset_mock()
        await cast(Any, cog.toggle_command.callback)(cog, ctx, "🟢 feedback")
        cog.enabled_commands_repo.toggle_command.assert_awaited_once_with(ctx.guild, "feedback")
        self.assertTrue(ctx.respond.call_args.kwargs["ephemeral"])

        # command_enabled_check always allows toggle-command
        check_ctx = MagicMock(spec=discord.ApplicationContext)
        check_ctx.guild = ctx.guild
        check_ctx.command = MagicMock()
        check_ctx.command.name = "toggle-command"
        check_ctx.command.qualified_name = "toggle-command"
        self.assertTrue(await cog.command_enabled_check(check_ctx))

    async def test_autocomplete_commands_uses_single_query_and_caps_at_25(self):
        bot = MagicMock()
        bot.db = MagicMock()
        bot.db.session_maker = MagicMock()
        cmds = []
        for idx in range(30):
            c = MagicMock()
            c.name = f"cmd_{idx:02d}"
            c.qualified_name = f"cmd_{idx:02d}"
            cmds.append(c)
        bot.walk_application_commands.return_value = cmds

        ctx = MagicMock(spec=discord.AutocompleteContext)
        ctx.bot = bot
        ctx.value = ""
        ctx.interaction = MagicMock()
        ctx.interaction.guild = MagicMock(spec=discord.Guild)

        with patch("extensions.internal.enabled_commands.EnabledCommandsRepository") as repo_cls:
            repo_cls.return_value.get_disabled_commands = AsyncMock(return_value={"cmd_00"})
            result = await autocomplete_commands(ctx)
            repo_cls.return_value.get_disabled_commands.assert_awaited_once()
            self.assertEqual(len(result), 25)
            self.assertEqual(result[0], "🔴 cmd_00")
            self.assertEqual(result[1], "🟢 cmd_01")

    async def test_error_handler_unwraps_invoke_error_and_handles_check_any_failure(self):
        bot = MagicMock()
        bot.boot_time = MagicMock()
        cog = ErrorHandler(bot)

        ctx = MagicMock(spec=discord.ApplicationContext)
        ctx.command = MagicMock()
        ctx.command.qualified_name = "setting"
        ctx.command.has_error_handler.return_value = False
        ctx.respond = AsyncMock()

        # F-61: commands.CheckAnyFailure (subclass of commands.CheckFailure)
        await cog.app_cmd_error(ctx, commands.CheckAnyFailure([], []))
        ctx.respond.assert_awaited_once()
        self.assertEqual(ctx.respond.call_args.kwargs["embed"].title, "Check failure")
        self.assertTrue(ctx.respond.call_args.kwargs["ephemeral"])

        # F-42: unwrap ApplicationCommandInvokeError
        ctx.respond.reset_mock()
        wrapped = discord.ApplicationCommandInvokeError(InsufficientPermission("No access"))
        await cog.app_cmd_error(ctx, wrapped)
        self.assertEqual(ctx.respond.call_args.kwargs["embed"].title, "Insufficient Permission")

        # CommandDisabledError
        ctx.respond.reset_mock()
        await cog.app_cmd_error(ctx, CommandDisabledError("disabled"))
        self.assertEqual(ctx.respond.call_args.kwargs["embed"].title, "Command disabled")

        # Unexpected error with ctx.command is None
        ctx.command = None
        ctx.respond.reset_mock()
        await cog.app_cmd_error(ctx, discord.ApplicationCommandInvokeError(RuntimeError("boom")))
        self.assertEqual(ctx.respond.call_args.kwargs["embed"].title, "Unexpected Error")
        self.assertTrue(ctx.respond.call_args.kwargs["ephemeral"])


class TestSTSClearAndWebhooks(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.p1 = patch("extensions.internal.sts_clear.CustomLogger")
        self.p2 = patch("extensions.internal.webhooks.CustomLogger")
        self.p1.start()
        self.p2.start()
        self.addCleanup(self.p1.stop)
        self.addCleanup(self.p2.stop)

    async def test_sts_clear_handles_naive_and_aware_and_guards_start(self):
        bot = MagicMock()
        bot.boot_time = MagicMock()
        past_naive = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=1)
        future_aware = datetime.now(UTC) + timedelta(hours=1)
        bot.sts.get_tagesschau_rows = AsyncMock(
            return_value=[
                {"id": "old", "expires": past_naive},
                {"id": "new", "expires": future_aware},
            ]
        )
        bot.sts.delete_tagesschau_id = AsyncMock()

        cog = STSClear(bot)
        await cog.delete_expired.coro(cog)
        bot.sts.delete_tagesschau_id.assert_awaited_once_with("old")

        with (
            patch.object(cog.delete_expired, "is_running", return_value=True),
            patch.object(cog.delete_expired, "start") as mock_start,
            patch.object(cog.delete_expired, "cancel") as mock_cancel,
        ):
            await cog.start_done()
            mock_start.assert_not_called()
            cog.cog_unload()
            mock_cancel.assert_called_once()

    async def test_webhooks_resilience_non_tagesschau_type_and_per_guild_isolation(self):
        bot = MagicMock()
        bot.boot_time = MagicMock()
        bot.user = MagicMock(spec=discord.ClientUser)
        bot.user.name = "DragonsBot"

        cog = InternalHooks(bot)

        # Queue containing only Modmail type should not KeyError
        cog.send_queue.append((discord.Embed(title="Test"), WebhookType.Modmail))
        await cog.send_news.coro(cog)
        self.assertEqual(cog.send_queue, [])

        # Per-guild isolation: guild 1 fails with Forbidden, guild 2 still receives
        embed = discord.Embed(title="News")
        cog.send_queue.append((embed, WebhookType.Tagesschau))
        bot.db.get_all_settings = AsyncMock(
            return_value=[
                Settings(guild=1, setting=SettingsEnum.TagesschauChannel, value=11),
                Settings(guild=2, setting=SettingsEnum.TagesschauChannel, value=22),
            ]
        )

        hook_1 = MagicMock(spec=discord.Webhook)
        hook_1.send = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), "Forbidden"))
        hook_2 = MagicMock(spec=discord.Webhook)
        hook_2.send = AsyncMock()

        cog.webhooks = {1: {11: hook_1}, 2: {22: hook_2}}
        await cog.send_news.coro(cog)

        hook_1.send.assert_awaited_once()
        hook_2.send.assert_awaited_once()
        self.assertNotIn(11, cog.webhooks[1])  # evicted on Forbidden

    async def test_webhooks_matches_only_own_webhook_with_token(self):
        bot = MagicMock()
        bot.boot_time = MagicMock()
        bot.user = MagicMock(spec=discord.ClientUser)
        bot.user.name = "DragonsBot"

        foreign_hook = MagicMock(spec=discord.Webhook)
        foreign_hook.name = "DragonsBot Webhook"
        foreign_hook.user = MagicMock()  # different user
        foreign_hook.token = None

        created_hook = MagicMock(spec=discord.Webhook)
        created_hook.name = "DragonsBot Webhook"
        created_hook.user = bot.user
        created_hook.token = "secret-token"

        guild = MagicMock(spec=discord.Guild)
        channel = MagicMock(spec=discord.TextChannel)
        channel.webhooks = AsyncMock(return_value=[foreign_hook])
        channel.create_webhook = AsyncMock(return_value=created_hook)

        cog = InternalHooks(bot)
        with patch("extensions.internal.webhooks.get_or_fetch", side_effect=[guild, channel]):
            result = await cog.get_or_fetch_webhook(1, 10)

        self.assertIs(result, created_hook)
        channel.create_webhook.assert_awaited_once_with(name="DragonsBot Webhook")
