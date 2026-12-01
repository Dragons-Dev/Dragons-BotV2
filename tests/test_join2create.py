import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from extensions.automation.join2create import (
    BanRole,
    BanUser,
    ChangeBitRate,
    Join2Create,
    SetUserLimit,
    UnbanRole,
    UnbanUser,
    build_join2create_overwrites,
    create_overwrite_from_select,
    reset_permission,
    transfer_ownership,
)
from extensions.automation.models import Join2Create as Join2CreateModel
from utils.enums import SettingsEnum
from utils.orm_database.models import Settings


class TestJoin2Create(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.logger_patch = patch("extensions.automation.join2create.CustomLogger")
        self.mock_logger = self.logger_patch.start()
        self.addCleanup(self.logger_patch.stop)

        self.bot = MagicMock()
        self.bot.boot_time = MagicMock()
        self.bot.user = MagicMock()
        self.bot.user.id = 9999
        self.bot.user.color = discord.Color.blue()
        self.bot.db = MagicMock()
        self.bot.get_or_fetch = AsyncMock()

        self.guild = MagicMock(spec=discord.Guild)
        self.guild.id = 500
        self.guild.bitrate_limit = 96_000
        self.team_role = MagicMock(spec=discord.Role)
        self.team_role.id = 1001
        self.team_role.mention = "<@&1001>"

        self.other_role = MagicMock(spec=discord.Role)
        self.other_role.id = 1002
        self.other_role.mention = "<@&1002>"

        self.owner = MagicMock(spec=discord.Member)
        self.owner.id = 2001
        self.owner.global_name = "Owner"
        self.owner.mention = "<@2001>"
        self.owner.roles = []

        self.team_member = MagicMock(spec=discord.Member)
        self.team_member.id = 2002
        self.team_member.mention = "<@2002>"
        self.team_member.roles = [self.team_role]

        self.regular_user = MagicMock(spec=discord.Member)
        self.regular_user.id = 2003
        self.regular_user.mention = "<@2003>"
        self.regular_user.roles = []

        self.guild.get_role.side_effect = lambda role_id: self.team_role if role_id == self.team_role.id else None
        self.guild.get_member.side_effect = lambda member_id: {
            self.owner.id: self.owner,
            self.team_member.id: self.team_member,
            self.regular_user.id: self.regular_user,
        }.get(member_id)

    def _make_owner_interaction(
        self,
        channel: MagicMock,
        user: MagicMock | None = None,
        *,
        in_voice: bool = True,
    ) -> MagicMock:
        actor = user or self.owner
        if in_voice:
            actor.voice = MagicMock(spec=discord.VoiceState)
            actor.voice.channel = channel
        else:
            actor.voice = None

        interaction = MagicMock(spec=discord.Interaction)
        interaction.client = self.bot
        interaction.user = actor
        interaction.guild = self.guild
        interaction.channel = channel
        interaction.respond = AsyncMock()
        return interaction

    async def test_build_overwrites_with_team_role_and_owner(self):
        existing_team_ow = discord.PermissionOverwrite(send_messages=True, move_members=False)
        derived_overwrites: dict[discord.Role | discord.Member, discord.PermissionOverwrite] = {
            self.team_role: existing_team_ow
        }

        team_setting = Settings(guild=self.guild.id, setting=SettingsEnum.TeamRole, value=self.team_role.id)
        self.bot.db.get_setting = AsyncMock(return_value=team_setting)

        overwrites = await build_join2create_overwrites(
            derived_overwrites=derived_overwrites,
            guild=self.guild,
            owner=self.owner,
            bot=self.bot,
        )

        team_ow = overwrites[self.team_role]
        self.assertTrue(team_ow.send_messages)
        self.assertTrue(team_ow.view_channel)
        self.assertTrue(team_ow.connect)
        self.assertTrue(team_ow.move_members)

        owner_ow = overwrites[self.owner]
        self.assertTrue(owner_ow.view_channel)
        self.assertTrue(owner_ow.connect)
        self.assertTrue(owner_ow.move_members)

    async def test_build_overwrites_does_not_mutate_derived_instances(self):
        orig_team_ow = discord.PermissionOverwrite(send_messages=True)
        derived_overwrites: dict[discord.Role | discord.Member, discord.PermissionOverwrite] = {
            self.team_role: orig_team_ow
        }

        team_setting = Settings(guild=self.guild.id, setting=SettingsEnum.TeamRole, value=self.team_role.id)
        self.bot.db.get_setting = AsyncMock(return_value=team_setting)

        overwrites = await build_join2create_overwrites(
            derived_overwrites=derived_overwrites,
            guild=self.guild,
            owner=self.owner,
            bot=self.bot,
        )

        self.assertIsNone(orig_team_ow.move_members)
        self.assertIsNone(orig_team_ow.view_channel)
        self.assertIsNone(orig_team_ow.connect)
        self.assertTrue(orig_team_ow.send_messages)

        self.assertIsNot(overwrites[self.team_role], orig_team_ow)
        self.assertTrue(overwrites[self.team_role].move_members)
        self.assertTrue(overwrites[self.team_role].send_messages)

    async def test_build_overwrites_without_team_role_setting(self):
        self.bot.db.get_setting = AsyncMock(return_value=None)
        derived_overwrites: dict[discord.Role | discord.Member, discord.PermissionOverwrite] = {}

        overwrites = await build_join2create_overwrites(
            derived_overwrites=derived_overwrites,
            guild=self.guild,
            owner=self.owner,
            bot=self.bot,
        )

        self.assertNotIn(self.team_role, overwrites)
        self.assertIn(self.owner, overwrites)
        self.assertTrue(overwrites[self.owner].move_members)

    async def test_build_overwrites_team_role_not_found_in_guild(self):
        team_setting = Settings(guild=self.guild.id, setting=SettingsEnum.TeamRole, value=9999)
        self.bot.db.get_setting = AsyncMock(return_value=team_setting)
        self.guild.get_role.return_value = None
        self.guild.get_or_fetch = AsyncMock(return_value=None)

        empty_derived_overwrites: dict[discord.Role | discord.Member, discord.PermissionOverwrite] = {}
        overwrites = await build_join2create_overwrites(
            derived_overwrites=empty_derived_overwrites,
            guild=self.guild,
            owner=self.owner,
            bot=self.bot,
        )

        self.assertNotIn(self.team_role, overwrites)
        self.assertIn(self.owner, overwrites)

    async def test_reset_permission_applies_team_role_and_owner_overwrites(self):
        interaction = MagicMock(spec=discord.Interaction)
        interaction.client = self.bot
        interaction.user = self.owner
        interaction.respond = AsyncMock()

        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id = 7001
        channel.guild = self.guild
        channel.edit = AsyncMock()

        derived_channel = MagicMock(spec=discord.VoiceChannel)
        derived_channel.id = 100
        derived_channel.overwrites = {self.team_role: discord.PermissionOverwrite(speak=True)}
        derived_channel.mention = "<#100>"

        self.bot.get_or_fetch = AsyncMock(return_value=derived_channel)
        team_setting = Settings(guild=self.guild.id, setting=SettingsEnum.TeamRole, value=self.team_role.id)
        self.bot.db.get_setting = AsyncMock(return_value=team_setting)

        current_j2c = Join2CreateModel(channel=channel.id, owner_id=self.owner.id, derived_channel=derived_channel.id)

        await reset_permission(interaction, channel, current_j2c)

        channel.edit.assert_awaited_once()
        saved_overwrites = channel.edit.call_args.kwargs["overwrites"]
        self.assertTrue(saved_overwrites[self.team_role].move_members)
        self.assertTrue(saved_overwrites[self.team_role].speak)
        self.assertTrue(saved_overwrites[self.owner].move_members)
        interaction.respond.assert_awaited_once()

    async def test_reset_permission_derived_channel_not_found(self):
        interaction = MagicMock(spec=discord.Interaction)
        interaction.client = self.bot
        interaction.respond = AsyncMock()
        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id = 7002

        self.bot.get_or_fetch = AsyncMock(return_value=None)
        current_j2c = Join2CreateModel(channel=channel.id, owner_id=self.owner.id, derived_channel=999)

        await reset_permission(interaction, channel, current_j2c)

        channel.edit.assert_not_called()
        interaction.respond.assert_awaited_once()
        self.assertIn("Couldn't find original", interaction.respond.call_args.args[0])

    async def test_transfer_ownership_updates_new_owner_permissions(self):
        interaction = MagicMock(spec=discord.Interaction)
        interaction.client = self.bot
        interaction.user = self.regular_user
        interaction.respond = AsyncMock()
        interaction.message = MagicMock()
        interaction.message.edit = AsyncMock()

        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id = 7003
        channel.guild = self.guild
        channel.members = [self.regular_user]
        channel.overwrites = {}
        channel.set_permissions = AsyncMock()

        self.bot.get_or_fetch = AsyncMock(return_value=None)
        temp_voice = Join2CreateModel(channel=channel.id, owner_id=self.owner.id, derived_channel=100)

        with patch("extensions.automation.join2create.Join2CreateRepository") as mock_repo_class:
            mock_repo = MagicMock()
            mock_repo.update = AsyncMock()
            mock_repo_class.return_value = mock_repo

            await transfer_ownership(interaction, channel, temp_voice)

            mock_repo.update.assert_awaited_once_with(channel, self.regular_user)
            self.assertEqual(channel.set_permissions.call_count, 2)
            first_call = channel.set_permissions.call_args_list[0]
            self.assertEqual(first_call[0][0], self.regular_user)
            self.assertTrue(first_call[1]["overwrite"].move_members)
            self.assertTrue(first_call[1]["overwrite"].view_channel)
            self.assertTrue(first_call[1]["overwrite"].connect)

            second_call = channel.set_permissions.call_args_list[1]
            self.assertEqual(second_call[0][0], self.owner)
            self.assertIsNone(second_call[1]["overwrite"])

    async def test_transfer_ownership_resets_old_owner_permissions_to_derived_overwrite(self):
        interaction = MagicMock(spec=discord.Interaction)
        interaction.client = self.bot
        interaction.user = self.regular_user
        interaction.respond = AsyncMock()
        interaction.message = MagicMock()
        interaction.message.edit = AsyncMock()

        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id = 7004
        channel.guild = self.guild
        channel.members = [self.regular_user]
        channel.overwrites = {}
        channel.set_permissions = AsyncMock()

        derived_channel = MagicMock(spec=discord.VoiceChannel)
        derived_channel.overwrites = {self.owner: discord.PermissionOverwrite(speak=True)}
        derived_channel.overwrites_for.return_value = discord.PermissionOverwrite(speak=True)
        self.bot.get_or_fetch = AsyncMock(return_value=derived_channel)

        temp_voice = Join2CreateModel(channel=channel.id, owner_id=self.owner.id, derived_channel=100)

        with patch("extensions.automation.join2create.Join2CreateRepository") as mock_repo_class:
            mock_repo = MagicMock()
            mock_repo.update = AsyncMock()
            mock_repo_class.return_value = mock_repo

            await transfer_ownership(interaction, channel, temp_voice)

            self.assertEqual(channel.set_permissions.call_count, 2)
            second_call = channel.set_permissions.call_args_list[1]
            self.assertEqual(second_call[0][0], self.owner)
            reset_ow = second_call[1]["overwrite"]
            self.assertIsNotNone(reset_ow)
            self.assertTrue(reset_ow.speak)
            self.assertIsNone(reset_ow.move_members)

    async def test_transfer_ownership_permission_grant_failure_aborts(self):
        interaction = MagicMock(spec=discord.Interaction)
        interaction.client = self.bot
        interaction.user = self.regular_user
        interaction.respond = AsyncMock()

        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id = 7005
        channel.guild = self.guild
        channel.members = [self.regular_user]
        channel.overwrites = {}
        channel.set_permissions = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), "Missing Permissions"))

        temp_voice = Join2CreateModel(channel=channel.id, owner_id=self.owner.id, derived_channel=100)

        with patch("extensions.automation.join2create.Join2CreateRepository") as mock_repo_class:
            mock_repo = MagicMock()
            mock_repo.update = AsyncMock()
            mock_repo_class.return_value = mock_repo

            await transfer_ownership(interaction, channel, temp_voice)

            mock_repo.update.assert_not_called()
            interaction.respond.assert_awaited_once_with(
                "Failed to update channel permissions. Ownership was not transferred.", ephemeral=True
            )

    async def test_transfer_ownership_previous_owner_not_in_guild(self):
        interaction = MagicMock(spec=discord.Interaction)
        interaction.client = self.bot
        interaction.user = self.regular_user
        interaction.respond = AsyncMock()
        interaction.message = MagicMock()
        interaction.message.edit = AsyncMock()

        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id = 7006
        channel.guild = self.guild
        channel.members = [self.regular_user]
        channel.overwrites = {}
        channel.set_permissions = AsyncMock()

        self.guild.get_member.side_effect = lambda uid: self.regular_user if uid == self.regular_user.id else None
        self.guild.fetch_member = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), "User not found"))

        temp_voice = Join2CreateModel(channel=channel.id, owner_id=self.owner.id, derived_channel=100)

        with patch("extensions.automation.join2create.Join2CreateRepository") as mock_repo_class:
            mock_repo = MagicMock()
            mock_repo.update = AsyncMock()
            mock_repo_class.return_value = mock_repo

            await transfer_ownership(interaction, channel, temp_voice)

            mock_repo.update.assert_awaited_once_with(channel, self.regular_user)
            self.assertEqual(channel.set_permissions.call_count, 1)
            first_call = channel.set_permissions.call_args_list[0]
            self.assertEqual(first_call[0][0], self.regular_user)

    async def test_unban_role_preserves_team_role_overwrite(self):
        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id = 7007
        channel.guild = self.guild
        channel.overwrites = {self.team_role: discord.PermissionOverwrite(move_members=False)}

        team_setting = Settings(guild=self.guild.id, setting=SettingsEnum.TeamRole, value=self.team_role.id)
        self.bot.db.get_setting = AsyncMock(return_value=team_setting)

        with patch("extensions.automation.join2create.Join2CreateRepository") as mock_repo_class:
            mock_repo = MagicMock()
            mock_repo.get = AsyncMock(return_value=None)
            mock_repo_class.return_value = mock_repo

            res = await create_overwrite_from_select(
                channel=channel,
                overwrite_items=[self.team_role],
                banning=False,
                bot=self.bot,
            )

            self.assertIn(self.team_role, res)
            self.assertTrue(res[self.team_role].view_channel)
            self.assertTrue(res[self.team_role].connect)
            self.assertTrue(res[self.team_role].move_members)

    async def test_unban_role_preserves_team_role_overwrite_with_derived_permissions(self):
        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id = 7008
        channel.guild = self.guild
        channel.overwrites = {}

        derived_channel = MagicMock(spec=discord.VoiceChannel)
        derived_channel.overwrites = {self.team_role: discord.PermissionOverwrite(send_messages=True)}
        self.bot.get_or_fetch = AsyncMock(return_value=derived_channel)

        team_setting = Settings(guild=self.guild.id, setting=SettingsEnum.TeamRole, value=self.team_role.id)
        self.bot.db.get_setting = AsyncMock(return_value=team_setting)

        current_j2c = Join2CreateModel(channel=channel.id, owner_id=self.owner.id, derived_channel=100)

        with patch("extensions.automation.join2create.Join2CreateRepository") as mock_repo_class:
            mock_repo = MagicMock()
            mock_repo.get = AsyncMock(return_value=current_j2c)
            mock_repo_class.return_value = mock_repo

            res = await create_overwrite_from_select(
                channel=channel,
                overwrite_items=[self.team_role],
                banning=False,
                bot=self.bot,
            )

            self.assertIn(self.team_role, res)
            self.assertTrue(res[self.team_role].send_messages)
            self.assertTrue(res[self.team_role].move_members)

    async def test_ban_role_filters_team_role(self):
        modal = BanRole()
        select_mock = MagicMock()
        select_mock.values = [self.team_role, self.other_role]
        modal.children[0].item = select_mock  # type: ignore[attr-defined]

        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id = 7009
        channel.overwrites = {}
        channel.mention = "<#7009>"
        channel.edit = AsyncMock()
        interaction = self._make_owner_interaction(channel)

        team_setting = Settings(guild=self.guild.id, setting=SettingsEnum.TeamRole, value=self.team_role.id)
        self.bot.db.get_setting = AsyncMock(return_value=team_setting)
        temp_voice = Join2CreateModel(channel=channel.id, owner_id=self.owner.id, derived_channel=100)

        with (
            patch("extensions.automation.join2create.Join2CreateRepository") as mock_repo_class,
            patch("extensions.automation.join2create.create_overwrite_from_select") as mock_create_ow,
        ):
            mock_repo_class.return_value.get = AsyncMock(return_value=temp_voice)
            mock_create_ow.return_value = {self.other_role: discord.PermissionOverwrite()}
            await modal.callback(interaction)

            mock_create_ow.assert_awaited_once()
            passed_roles = mock_create_ow.call_args.kwargs["overwrite_items"]
            self.assertEqual(passed_roles, [self.other_role])
            channel.edit.assert_awaited_once()
            interaction.respond.assert_awaited_once()
            self.assertIn(self.other_role.mention, interaction.respond.call_args.args[0])
            self.assertTrue(interaction.respond.call_args.kwargs["ephemeral"])

    async def test_ban_role_only_team_role_selected(self):
        modal = BanRole()
        select_mock = MagicMock()
        select_mock.values = [self.team_role]
        modal.children[0].item = select_mock  # type: ignore[attr-defined]

        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id = 7010
        interaction = self._make_owner_interaction(channel)

        team_setting = Settings(guild=self.guild.id, setting=SettingsEnum.TeamRole, value=self.team_role.id)
        self.bot.db.get_setting = AsyncMock(return_value=team_setting)
        temp_voice = Join2CreateModel(channel=channel.id, owner_id=self.owner.id, derived_channel=100)

        with patch("extensions.automation.join2create.Join2CreateRepository") as mock_repo_class:
            mock_repo_class.return_value.get = AsyncMock(return_value=temp_voice)
            await modal.callback(interaction)

        channel.edit.assert_not_called()
        interaction.respond.assert_awaited_once_with("The team role cannot be banned.", ephemeral=True)

    async def test_ban_user_filters_team_member_self_and_bot(self):
        modal = BanUser()
        bot_user = MagicMock(spec=discord.Member)
        bot_user.id = 9999
        self.bot.user = bot_user

        select_mock = MagicMock()
        select_mock.values = [self.owner, bot_user, self.team_member, self.regular_user]
        modal.children[0].item = select_mock  # type: ignore[attr-defined]

        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id = 7011
        channel.name = "Temp Voice"
        channel.mention = "<#7011>"
        channel.members = [self.regular_user]
        channel.edit = AsyncMock()
        interaction = self._make_owner_interaction(channel)

        team_setting = Settings(guild=self.guild.id, setting=SettingsEnum.TeamRole, value=self.team_role.id)
        self.bot.db.get_setting = AsyncMock(return_value=team_setting)
        temp_voice = Join2CreateModel(channel=channel.id, owner_id=self.owner.id, derived_channel=100)

        with (
            patch("extensions.automation.join2create.Join2CreateRepository") as mock_repo_class,
            patch("extensions.automation.join2create.create_overwrite_from_select") as mock_create_ow,
        ):
            mock_repo_class.return_value.get = AsyncMock(return_value=temp_voice)
            mock_create_ow.return_value = {self.regular_user: discord.PermissionOverwrite()}
            self.regular_user.move_to = AsyncMock()

            await modal.callback(interaction)

            mock_create_ow.assert_awaited_once()
            passed_users = mock_create_ow.call_args.kwargs["overwrite_items"]
            self.assertEqual(passed_users, [self.regular_user])
            channel.edit.assert_awaited_once()
            self.regular_user.move_to.assert_awaited_once()
            interaction.respond.assert_awaited_once()
            self.assertEqual(
                interaction.respond.call_args.kwargs["allowed_mentions"].to_dict(),
                discord.AllowedMentions.none().to_dict(),
            )

    async def test_ban_user_only_team_members_selected(self):
        modal = BanUser()
        bot_user = MagicMock(spec=discord.Member)
        bot_user.id = 9999
        self.bot.user = bot_user

        select_mock = MagicMock()
        select_mock.values = [self.owner, bot_user, self.team_member]
        modal.children[0].item = select_mock  # type: ignore[attr-defined]

        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id = 7012
        interaction = self._make_owner_interaction(channel)

        team_setting = Settings(guild=self.guild.id, setting=SettingsEnum.TeamRole, value=self.team_role.id)
        self.bot.db.get_setting = AsyncMock(return_value=team_setting)
        temp_voice = Join2CreateModel(channel=channel.id, owner_id=self.owner.id, derived_channel=100)

        with patch("extensions.automation.join2create.Join2CreateRepository") as mock_repo_class:
            mock_repo_class.return_value.get = AsyncMock(return_value=temp_voice)
            await modal.callback(interaction)

        channel.edit.assert_not_called()
        interaction.respond.assert_awaited_once_with(
            "You cannot ban yourself, the bot, or team members.", ephemeral=True
        )

    async def test_ban_user_filters_team_member_when_passed_as_user_instance(self):
        modal = BanUser()
        team_user = MagicMock(spec=discord.User)
        team_user.id = self.team_member.id
        del team_user.roles

        select_mock = MagicMock()
        select_mock.values = [team_user, self.regular_user]
        modal.children[0].item = select_mock  # type: ignore[attr-defined]

        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id = 7013
        channel.name = "Temp Voice"
        channel.mention = "<#7013>"
        channel.members = [self.regular_user]
        channel.edit = AsyncMock()
        interaction = self._make_owner_interaction(channel)

        team_setting = Settings(guild=self.guild.id, setting=SettingsEnum.TeamRole, value=self.team_role.id)
        self.bot.db.get_setting = AsyncMock(return_value=team_setting)
        temp_voice = Join2CreateModel(channel=channel.id, owner_id=self.owner.id, derived_channel=100)

        with (
            patch("extensions.automation.join2create.Join2CreateRepository") as mock_repo_class,
            patch("extensions.automation.join2create.create_overwrite_from_select") as mock_create_ow,
        ):
            mock_repo_class.return_value.get = AsyncMock(return_value=temp_voice)
            mock_create_ow.return_value = {self.regular_user: discord.PermissionOverwrite()}
            self.regular_user.move_to = AsyncMock()

            await modal.callback(interaction)

            mock_create_ow.assert_awaited_once()
            passed_users = mock_create_ow.call_args.kwargs["overwrite_items"]
            self.assertEqual(passed_users, [self.regular_user])
            channel.edit.assert_awaited_once()
            interaction.respond.assert_awaited_once()

    async def test_all_modals_reject_stale_non_owner_on_submit(self):
        """F-09: Former/non-owner submitting an already-open modal must be rejected."""
        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id = 7014
        channel.edit = AsyncMock()
        temp_voice = Join2CreateModel(channel=channel.id, owner_id=self.regular_user.id, derived_channel=100)

        modals = [
            SetUserLimit(),
            BanRole(),
            UnbanRole(),
            BanUser(),
            UnbanUser(),
            ChangeBitRate(96),
        ]

        with patch("extensions.automation.join2create.Join2CreateRepository") as mock_repo_class:
            mock_repo_class.return_value.get = AsyncMock(return_value=temp_voice)
            for modal in modals:
                interaction = self._make_owner_interaction(channel, user=self.owner, in_voice=True)
                await modal.callback(interaction)
                channel.edit.assert_not_called()
                interaction.respond.assert_awaited_once()
                self.assertTrue(interaction.respond.call_args.kwargs["ephemeral"])
                self.assertIn("not the owner", interaction.respond.call_args.args[0])

    async def test_unban_user_protects_channel_owner(self):
        """F-35: UnbanUser must never strip permissions from the channel owner."""
        modal = UnbanUser()
        select_mock = MagicMock()
        select_mock.values = [self.owner]
        modal.children[0].item = select_mock  # type: ignore[attr-defined]

        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id = 7015
        channel.edit = AsyncMock()
        interaction = self._make_owner_interaction(channel)
        temp_voice = Join2CreateModel(channel=channel.id, owner_id=self.owner.id, derived_channel=100)

        with patch("extensions.automation.join2create.Join2CreateRepository") as mock_repo_class:
            mock_repo_class.return_value.get = AsyncMock(return_value=temp_voice)
            await modal.callback(interaction)

        channel.edit.assert_not_called()
        interaction.respond.assert_awaited_once_with("You cannot unban the channel owner.", ephemeral=True)

    async def test_change_bitrate_handles_none_value(self):
        """F-35: ChangeBitRate must respond ephemerally when value is None."""
        modal = ChangeBitRate(96)
        input_mock = MagicMock()
        input_mock.value = None
        modal.children[0].item = input_mock  # type: ignore[attr-defined]

        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id = 7016
        channel.edit = AsyncMock()
        interaction = self._make_owner_interaction(channel)
        temp_voice = Join2CreateModel(channel=channel.id, owner_id=self.owner.id, derived_channel=100)

        with patch("extensions.automation.join2create.Join2CreateRepository") as mock_repo_class:
            mock_repo_class.return_value.get = AsyncMock(return_value=temp_voice)
            await modal.callback(interaction)

        channel.edit.assert_not_called()
        interaction.respond.assert_awaited_once()
        self.assertTrue(interaction.respond.call_args.kwargs["ephemeral"])

    async def test_on_join2create_creates_channel_with_team_role_overwrites(self):
        client = MagicMock()
        client.boot_time = MagicMock()
        client.user = MagicMock()
        client.user.color = discord.Color.blue()
        cog = Join2Create(client)
        cog.join2create_repo = MagicMock()
        cog.join2create_repo.create = AsyncMock(return_value=True)

        j2c_channel_id = 5001
        j2c_setting = Settings(guild=self.guild.id, setting=SettingsEnum.Join2CreateChannel, value=j2c_channel_id)
        team_setting = Settings(guild=self.guild.id, setting=SettingsEnum.TeamRole, value=self.team_role.id)

        async def mock_get_setting(setting, guild):
            if setting == SettingsEnum.Join2CreateChannel:
                return j2c_setting
            if setting == SettingsEnum.TeamRole:
                return team_setting
            return None

        client.db.get_setting = AsyncMock(side_effect=mock_get_setting)

        before = MagicMock(spec=discord.VoiceState)
        before.channel = None

        category = MagicMock(spec=discord.CategoryChannel)
        new_channel = MagicMock(spec=discord.VoiceChannel)
        new_channel.id = 6001
        new_channel.name = "Test Channel"
        new_channel.send = AsyncMock()
        new_channel.set_status = AsyncMock()
        self.guild.create_voice_channel = AsyncMock(return_value=new_channel)

        trigger_channel = MagicMock(spec=discord.VoiceChannel)
        trigger_channel.id = j2c_channel_id
        trigger_channel.category = category
        trigger_channel.overwrites = {}

        after = MagicMock(spec=discord.VoiceState)
        after.channel = trigger_channel

        member = MagicMock(spec=discord.Member)
        member.guild = self.guild
        member.display_name = "Dragon"
        member.name = "dragon"
        member.move_to = AsyncMock()

        await cog.on_join2create(member, before, after)

        self.guild.create_voice_channel.assert_awaited_once()
        self.assertIs(self.guild.create_voice_channel.call_args.kwargs["category"], category)
        created_overwrites = self.guild.create_voice_channel.call_args.kwargs["overwrites"]

        self.assertIn(self.team_role, created_overwrites)
        self.assertTrue(created_overwrites[self.team_role].move_members)
        self.assertIn(member, created_overwrites)
        self.assertTrue(created_overwrites[member].move_members)

    async def test_on_join2create_works_without_category_and_cleans_up_on_move_failure(self):
        """F-35: No crash when trigger_channel.category is None, and full cleanup on move_to failure."""
        client = MagicMock()
        client.boot_time = MagicMock()
        client.user = MagicMock()
        client.user.color = discord.Color.blue()
        cog = Join2Create(client)
        cog.join2create_repo = MagicMock()
        cog.join2create_repo.create = AsyncMock(return_value=True)
        cog.join2create_repo.delete = AsyncMock()

        j2c_channel_id = 5002
        j2c_setting = Settings(guild=self.guild.id, setting=SettingsEnum.Join2CreateChannel, value=j2c_channel_id)
        client.db.get_setting = AsyncMock(
            side_effect=lambda setting, guild: j2c_setting if setting == SettingsEnum.Join2CreateChannel else None
        )

        new_channel = MagicMock(spec=discord.VoiceChannel)
        new_channel.id = 6002
        new_channel.name = "Orphan Channel"
        new_channel.set_status = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), "Forbidden"))
        new_channel.delete = AsyncMock()
        new_channel.send = AsyncMock()
        self.guild.create_voice_channel = AsyncMock(return_value=new_channel)

        trigger_channel = MagicMock(spec=discord.VoiceChannel)
        trigger_channel.id = j2c_channel_id
        trigger_channel.category = None
        trigger_channel.overwrites = {}

        before = MagicMock(spec=discord.VoiceState)
        before.channel = None
        after = MagicMock(spec=discord.VoiceState)
        after.channel = trigger_channel

        member = MagicMock(spec=discord.Member)
        member.guild = self.guild
        member.display_name = "Dragon"
        member.name = "dragon"
        member.move_to = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), "Cannot move"))

        await cog.on_join2create(member, before, after)

        self.guild.create_voice_channel.assert_awaited_once()
        self.assertIsNone(self.guild.create_voice_channel.call_args.kwargs["category"])
        cog.join2create_repo.delete.assert_awaited_once_with(new_channel)
        new_channel.delete.assert_awaited_once()
        new_channel.send.assert_not_called()

    async def test_handle_leave_deletes_empty_channel_safely(self):
        client = MagicMock()
        client.boot_time = MagicMock()
        cog = Join2Create(client)
        cog.join2create_repo = MagicMock()
        cog.join2create_repo.get = AsyncMock(return_value=Join2CreateModel(channel=6003, owner_id=1, derived_channel=2))
        cog.join2create_repo.delete = AsyncMock()

        bot_member = MagicMock(spec=discord.Member)
        bot_member.bot = True
        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id = 6003
        channel.name = "Temp"
        channel.members = [bot_member]
        channel.delete = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), "Already gone"))

        await cog._handle_leave(self.owner, channel)

        cog.join2create_repo.delete.assert_awaited_once_with(channel)
        channel.delete.assert_awaited_once()
