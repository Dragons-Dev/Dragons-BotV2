from datetime import UTC, datetime, timedelta
import logging
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
from typing import Any
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
import warnings

import discord
from sqlalchemy.exc import IntegrityError

import config
from utils import (
    ButtonConfirm,
    ButtonInfo,
    CallbackButton,
    ContainerPaginator,
    CustomLogger,
    Event,
    InfractionsEnum,
    ORMDataBase,
    Settings,
    SettingsEnum,
    ShortTermStorage,
    VersionInfo,
    is_team,
    rem_log,
    sec_to_readable,
)
from utils.bot import Bot
from utils.classes import Confirmation, InsufficientPermission
from utils.logger import CustomFormatter, _get_shared_file_handler, close_shared_file_handlers
from utils.views import PageSelectModal


def _extract_check_predicate(decorator: object):
    def _dummy() -> None:
        pass

    decorated = decorator(_dummy)  # type: ignore[operator]
    return decorated.__commands_checks__[0]


class TestIsTeamCheck(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_dm_and_missing_guild(self) -> None:
        predicate = _extract_check_predicate(is_team())
        ctx = MagicMock()
        ctx.guild = None
        ctx.channel = MagicMock(spec=discord.DMChannel)
        ctx.author = MagicMock(spec=discord.User)

        with self.assertRaises(InsufficientPermission):
            await predicate(ctx)

    async def test_rejects_non_member_author(self) -> None:
        predicate = _extract_check_predicate(is_team())
        ctx = MagicMock()
        ctx.guild = MagicMock(spec=discord.Guild)
        ctx.author = MagicMock(spec=discord.User)

        with self.assertRaises(InsufficientPermission):
            await predicate(ctx)

    async def test_fallback_admin_and_manage_guild_when_no_team_role(self) -> None:
        predicate = _extract_check_predicate(is_team())
        guild = MagicMock(spec=discord.Guild)
        author = MagicMock(spec=discord.Member)
        author.guild_permissions = discord.Permissions(administrator=True)

        ctx = MagicMock()
        ctx.guild = guild
        ctx.author = author
        ctx.bot = MagicMock()
        ctx.bot.db.get_setting = AsyncMock(return_value=None)

        self.assertTrue(await predicate(ctx))

        author.guild_permissions = discord.Permissions(manage_guild=True)
        self.assertTrue(await predicate(ctx))

        author.guild_permissions = discord.Permissions.none()
        with self.assertRaises(InsufficientPermission):
            await predicate(ctx)

    async def test_team_role_missing_on_guild_raises_insufficient_permission(self) -> None:
        predicate = _extract_check_predicate(is_team())
        guild = MagicMock(spec=discord.Guild)
        author = MagicMock(spec=discord.Member)
        author.roles = []

        ctx = MagicMock()
        ctx.guild = guild
        ctx.author = author
        ctx.bot = MagicMock()
        ctx.bot.db.get_setting = AsyncMock(return_value=SimpleNamespace(value=12345))

        with patch("utils.checks.get_or_fetch", new=AsyncMock(return_value=None)):
            with self.assertRaises(InsufficientPermission):
                await predicate(ctx)

    async def test_team_role_membership_allows_or_raises(self) -> None:
        predicate = _extract_check_predicate(is_team())
        guild = MagicMock(spec=discord.Guild)
        role = MagicMock(spec=discord.Role)
        author = MagicMock(spec=discord.Member)
        author.roles = [role]

        ctx = MagicMock()
        ctx.guild = guild
        ctx.author = author
        ctx.bot = MagicMock()
        ctx.bot.db.get_setting = AsyncMock(return_value=SimpleNamespace(value=12345))

        with patch("utils.checks.get_or_fetch", new=AsyncMock(return_value=role)):
            self.assertTrue(await predicate(ctx))

        author.roles = []
        with patch("utils.checks.get_or_fetch", new=AsyncMock(return_value=role)):
            with self.assertRaises(InsufficientPermission):
                await predicate(ctx)


class TestViews(unittest.IsolatedAsyncioTestCase):
    async def test_button_info_validates_length(self) -> None:
        view = ButtonInfo("Short label")
        self.assertEqual(view.text, "Short label")
        with self.assertRaises(discord.ValidationError):
            ButtonInfo("x" * 81)

    async def test_button_confirm_author_check_and_none_original_msg(self) -> None:
        author = SimpleNamespace(id=100)
        other = SimpleNamespace(id=200)
        view = ButtonConfirm(cancel_title="Cancelled", author=author)  # type: ignore[arg-type]

        bad_interaction = MagicMock()
        bad_interaction.user = other
        bad_interaction.response = MagicMock()
        bad_interaction.response.send_message = AsyncMock()

        allowed = await view.interaction_check(bad_interaction)
        self.assertFalse(allowed)
        bad_interaction.response.send_message.assert_awaited_once()
        self.assertTrue(bad_interaction.response.send_message.call_args.kwargs["ephemeral"])

        good_interaction = MagicMock()
        good_interaction.user = author
        good_interaction.response = MagicMock()
        good_interaction.response.defer = AsyncMock()
        good_interaction.response.send_message = AsyncMock()
        self.assertTrue(await view.interaction_check(good_interaction))

        # confirm_callback with original_msg=None should not raise AttributeError
        await view.confirm_callback.callback(good_interaction)
        self.assertTrue(view.value)

        # cancel_callback with original_msg set edits original_msg and sends ephemeral embed
        view2 = ButtonConfirm(cancel_title="Cancelled", author=author)  # type: ignore[arg-type]
        view2.original_msg = MagicMock()
        view2.original_msg.edit = AsyncMock()
        await view2.cancel_callback.callback(good_interaction)
        self.assertFalse(view2.value)
        self.assertTrue(good_interaction.response.send_message.call_args.kwargs["ephemeral"])
        view2.original_msg.edit.assert_awaited_once()

    async def test_container_paginator_checks_bounds_and_component_limit(self) -> None:
        author = SimpleNamespace(id=42)
        other = SimpleNamespace(id=99)
        page1: discord.ui.Container[Any] = discord.ui.Container(discord.ui.TextDisplay("Page 1"))
        page2: discord.ui.Container[Any] = discord.ui.Container(discord.ui.TextDisplay("Page 2"))

        paginator = ContainerPaginator(author=author, pages=[page1, page2])  # type: ignore[arg-type]

        bad_inter = MagicMock()
        bad_inter.user = other
        bad_inter.response = MagicMock()
        bad_inter.response.send_message = AsyncMock()
        self.assertFalse(await paginator.interaction_check(bad_inter))
        self.assertTrue(bad_inter.response.send_message.call_args.kwargs["ephemeral"])

        good_inter = MagicMock()
        good_inter.user = author
        self.assertTrue(await paginator.interaction_check(good_inter))

        paginator.set_page(1)
        self.assertEqual(paginator.current_page, 1)
        paginator.update_view()
        self.assertEqual(len(paginator.children), 2)  # container + pagination action row

        with self.assertRaises(IndexError):
            paginator.set_page(-1)
        with self.assertRaises(IndexError):
            paginator.set_page(2)

        empty = ContainerPaginator()
        with self.assertRaises(IndexError):
            empty.set_page(0)
        with self.assertRaises(IndexError):
            empty.update_view()

        # Too many components (> 34 because 6 are reserved out of 40)
        huge_container: discord.ui.Container[Any] = discord.ui.Container(
            *[discord.ui.TextDisplay(f"Line {i}") for i in range(36)]
        )
        with self.assertRaises(ValueError):
            ContainerPaginator(pages=[huge_container])

    async def test_page_select_modal_handles_valid_invalid_and_none(self) -> None:
        page1: discord.ui.Container[Any] = discord.ui.Container(discord.ui.TextDisplay("P1"))
        page2: discord.ui.Container[Any] = discord.ui.Container(discord.ui.TextDisplay("P2"))
        paginator = ContainerPaginator(pages=[page1, page2])
        modal = PageSelectModal(trigger_view=paginator)

        inter = MagicMock()
        inter.response = MagicMock()
        inter.response.edit_message = AsyncMock()
        inter.response.send_message = AsyncMock()

        modal.page_input.value = None
        await modal.callback(inter)
        self.assertTrue(inter.response.send_message.call_args.kwargs["ephemeral"])

        inter.response.send_message.reset_mock()
        modal.page_input.value = "abc"
        await modal.callback(inter)
        self.assertTrue(inter.response.send_message.call_args.kwargs["ephemeral"])

        inter.response.send_message.reset_mock()
        modal.page_input.value = "9"
        await modal.callback(inter)
        self.assertTrue(inter.response.send_message.call_args.kwargs["ephemeral"])

        modal.page_input.value = "2"
        await modal.callback(inter)
        self.assertEqual(paginator.current_page, 1)
        inter.response.edit_message.assert_awaited_once()

    async def test_callback_button(self) -> None:
        with self.assertRaises(ValueError):
            CallbackButton(label="No CB")

        called = AsyncMock()
        btn = CallbackButton(label="Click", callback=called)
        inter = MagicMock()
        await btn.callback(inter)
        called.assert_awaited_once_with(inter)


class TestVersionInfoAndUtils(unittest.TestCase):
    def test_version_info_ordering_prerelease_and_parsing(self) -> None:
        v_alpha = VersionInfo.from_str("v3.2.0a1")
        v_beta = VersionInfo.from_str("3.2.0b1")
        v_rc = VersionInfo.from_str("3.2.0rc1")
        v_final = VersionInfo.from_str("3.2.0")
        v_next = VersionInfo.from_str("3.2.1")
        v_short = VersionInfo.from_str("3.2")

        self.assertEqual(v_short, v_final)
        self.assertEqual(v_final.mayor, 3)
        self.assertTrue(v_alpha < v_beta < v_rc < v_final < v_next)
        self.assertFalse(v_final <= v_rc)
        self.assertTrue(v_rc <= v_final)
        self.assertEqual(hash(v_final), hash(VersionInfo(3, 2, 0, "")))
        self.assertEqual(v_final.__eq__("3.2.0"), NotImplemented)
        self.assertEqual(v_final.__lt__("3.2.0"), NotImplemented)

        invalid = VersionInfo.from_str("not-a-version")
        self.assertEqual(invalid, VersionInfo(-1, -1, -1, ""))

    def test_sec_to_readable(self) -> None:
        self.assertEqual(sec_to_readable(0), "0m 0s")
        self.assertEqual(sec_to_readable(125), "2m 5s")
        self.assertEqual(sec_to_readable(3661.9), "1h 1m 1s")

    def test_dataclasses_and_enums(self) -> None:
        now = datetime.now(UTC)
        ev = Event(id="e1", host=1, name="Raid", time=now, invites=[], mode="OPEN")
        conf = Confirmation(event_id="e1", guest=2, confirmation=True, reminders=[0])
        self.assertEqual(ev.name, "Raid")
        self.assertEqual(conf.guest, 2)

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            from utils import enums

            alias = enums.ModerationEnum
            self.assertIs(alias, InfractionsEnum)
            self.assertTrue(any(issubclass(w.category, DeprecationWarning) for w in caught))

    def test_config_tz_fallback(self) -> None:
        self.assertEqual(str(config._load_server_tz("Invalid/Zone")), "UTC")
        self.assertEqual(str(config._load_server_tz("")), "UTC")
        self.assertEqual(str(config._load_server_tz("Europe/Berlin")), "Europe/Berlin")


class TestLoggerAndStorage(unittest.IsolatedAsyncioTestCase):
    def test_custom_formatter_unknown_level_and_rem_log(self) -> None:
        formatter = CustomFormatter()
        record = logging.LogRecord(
            name="test",
            level=25,  # custom level not in FORMATS
            pathname=__file__,
            lineno=1,
            msg="hello",
            args=(),
            exc_info=None,
        )
        formatted = formatter.format(record)
        self.assertIn("hello", formatted)

        with tempfile.TemporaryDirectory() as tmp:
            log_dir = Path(tmp)
            files: list[Path] = []
            for i in range(10):
                p = log_dir / f"2026-01-{i + 1:02d}_00+00.log"
                p.write_text(f"log {i}", encoding="utf-8")
                mtime = 1_700_000_000 + i * 60
                os.utime(p, (mtime, mtime))
                files.append(p)

            # Active file is the oldest one; rem_log must NOT delete it
            active = files[0]
            rem_log(active_log_file=active, log_dir=log_dir, max_files=7)
            remaining = sorted(p.name for p in log_dir.iterdir())
            self.assertEqual(len(remaining), 7)
            self.assertIn(active.name, remaining)
            # Files 1, 2, 3 (oldest non-active) should have been removed
            self.assertNotIn(files[1].name, remaining)
            self.assertNotIn(files[2].name, remaining)
            self.assertNotIn(files[3].name, remaining)

    def test_shared_utf8_file_handler(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = Path(tmp)
            stamp = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
            with patch("utils.logger._get_shared_file_handler", wraps=_get_shared_file_handler):
                try:
                    log1 = CustomLogger("mod_a", stamp, log_dir=log_dir)
                    log2 = CustomLogger("mod_b", stamp, log_dir=log_dir)
                    file_handlers_1 = [h for h in log1.handlers if isinstance(h, logging.FileHandler)]
                    file_handlers_2 = [h for h in log2.handlers if isinstance(h, logging.FileHandler)]
                    self.assertEqual(len(file_handlers_1), 1)
                    self.assertIs(file_handlers_1[0], file_handlers_2[0])
                    log1.info("Dragon scale 🐉")
                    file_handlers_1[0].flush()
                    log_file = log_dir / "2026-12-01_12+00.log"
                    self.assertIn("🐉", log_file.read_text(encoding="utf-8"))
                finally:
                    close_shared_file_handlers()

    async def test_short_term_storage_lifecycle_and_safe_close(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sts = ShortTermStorage(Path(tmp) / "nested" / "sts.sqlite")
            # Closing before setup must not crash
            await sts.close()

            with self.assertRaises(RuntimeError):
                await sts.get_tagesschau_rows()

            await sts.setup(datetime.now(UTC))
            self.assertEqual(await sts.get_tagesschau_rows(), [])

            now = datetime.now(UTC).replace(tzinfo=None)
            exp = now + timedelta(hours=1)
            await sts.enter_tagesschau_id("uuid-1", now, exp)
            fetched = await sts.get_tagesschau_id("uuid-1")
            self.assertIsNotNone(fetched)
            assert fetched is not None
            self.assertEqual(fetched["id"], "uuid-1")
            self.assertEqual(len(await sts.get_tagesschau_rows()), 1)

            await sts.delete_tagesschau_id("uuid-1")
            self.assertIsNone(await sts.get_tagesschau_id("uuid-1"))
            await sts.close()

    async def test_orm_database_safe_close_and_settings_pk(self) -> None:
        db = ORMDataBase("sqlite+aiosqlite:///:memory:")
        # Closing before setup (logger is None) must not crash
        await db.close()

        db2 = ORMDataBase("sqlite+aiosqlite:///:memory:")
        await db2.setup(datetime.now(UTC), version=None)
        try:
            async with db2.settings.session() as session:
                session.add(Settings(setting=SettingsEnum.TeamRole.value, value=111, guild=999))
            with self.assertRaises(IntegrityError):
                async with db2.settings.session() as session:
                    session.add(Settings(setting=SettingsEnum.TeamRole.value, value=222, guild=999))
        finally:
            await db2.close()

    async def test_bot_ipc_optional_and_close(self) -> None:
        with patch("utils.bot.IPC_SECRET", ""):
            bot = Bot(version=VersionInfo(3, 3, 0, ""), intents=discord.Intents.none())
            self.assertIsNone(bot.ipc)
            bot.sts.close = AsyncMock()  # type: ignore[method-assign]
            bot.db.close = AsyncMock()  # type: ignore[method-assign]
            await bot.close()
            bot.sts.close.assert_awaited_once()
            bot.db.close.assert_awaited_once()

    async def test_main_helpers(self) -> None:
        import main as main_module

        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "disabled.json"
            store, dirty = main_module._load_extension_store(missing)
            self.assertEqual(store, {})
            self.assertTrue(dirty)

            missing.write_text("{invalid json", encoding="utf-8")
            store2, dirty2 = main_module._load_extension_store(missing)
            self.assertEqual(store2, {})
            self.assertTrue(dirty2)

            main_module._save_extension_store(missing, {"extensions.fun.noooo": True})
            store3, dirty3 = main_module._load_extension_store(missing)
            self.assertEqual(store3, {"extensions.fun.noooo": True})
            self.assertFalse(dirty3)
