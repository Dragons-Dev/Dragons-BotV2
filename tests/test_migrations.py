from datetime import UTC, datetime
import unittest

from sqlalchemy import inspect, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from migrations import run_migrations
from migrations.v2_2_0_join2create import migrate as migrate_j2c
from migrations.v3_2_0_modmail import migrate as migrate_modmail
from migrations.v3_3_0_settings_pk import migrate as migrate_settings_pk
from utils.orm_database.models import MigrationHistory
from utils.utils import VersionInfo


class TestMigrations(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.engine: AsyncEngine = create_async_engine("sqlite+aiosqlite:///:memory:")

    async def asyncTearDown(self) -> None:
        await self.engine.dispose()

    async def test_run_migrations_version_filtering_and_idempotency(self) -> None:
        boot = datetime.now(UTC)

        # Prerelease 3.2.0rc1 must NOT run 3.2.0 final migration, only 2.2.0
        await run_migrations(self.engine, boot, VersionInfo(3, 2, 0, "rc1"))
        async with self.engine.connect() as conn:
            applied = set((await conn.execute(select(MigrationHistory.script_name))).scalars().all())
        self.assertIn("v2_2_0_join2create", applied)
        self.assertNotIn("v3_2_0_modmail", applied)
        self.assertNotIn("v3_3_0_settings_pk", applied)

        # Running with 3.3.0 applies remaining migrations cleanly
        await run_migrations(self.engine, boot, VersionInfo(3, 3, 0, ""))
        async with self.engine.connect() as conn:
            applied_after = set((await conn.execute(select(MigrationHistory.script_name))).scalars().all())
        self.assertTrue({"v2_2_0_join2create", "v3_2_0_modmail", "v3_3_0_settings_pk"}.issubset(applied_after))

        # Re-running is idempotent
        await run_migrations(self.engine, boot, VersionInfo(3, 3, 0, ""))
        async with self.engine.connect() as conn:
            applied_again = list((await conn.execute(select(MigrationHistory.script_name))).scalars().all())
        self.assertEqual(len(applied_again), len(applied_after))

    async def test_v2_2_0_join2create_drops_legacy_table(self) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(text("CREATE TABLE join2create (channel BIGINT PRIMARY KEY)"))
            await migrate_j2c(conn)
            has_table = await conn.run_sync(lambda sc: inspect(sc).has_table("join2create"))
        self.assertFalse(has_table)

    async def test_v3_2_0_modmail_adds_column_and_is_idempotent(self) -> None:
        # Legacy table without thread_id
        async with self.engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    CREATE TABLE modmail (
                        uuid VARCHAR NOT NULL PRIMARY KEY,
                        user_id BIGINT NOT NULL,
                        guild_id BIGINT NOT NULL,
                        anon BOOLEAN NOT NULL DEFAULT FALSE
                    )
                    """
                )
            )
            await migrate_modmail(conn)
            cols = await conn.run_sync(lambda sc: {c["name"] for c in inspect(sc).get_columns("modmail")})
            self.assertIn("thread_id", cols)

            # Second run must remain healthy in the same transaction
            await migrate_modmail(conn)
            row_count = (await conn.execute(text("SELECT COUNT(*) FROM modmail"))).scalar_one()
            self.assertEqual(row_count, 0)

    async def test_v3_2_0_modmail_creates_table_when_missing(self) -> None:
        async with self.engine.begin() as conn:
            await migrate_modmail(conn)
            cols = await conn.run_sync(lambda sc: {c["name"] for c in inspect(sc).get_columns("modmail")})
        self.assertEqual(cols, {"uuid", "user_id", "guild_id", "thread_id", "anon"})

    async def test_v3_3_0_settings_pk_migrates_and_deduplicates(self) -> None:
        # Legacy settings table with (setting, value, guild) composite PK
        async with self.engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    CREATE TABLE settings (
                        setting VARCHAR NOT NULL,
                        value BIGINT NOT NULL,
                        guild BIGINT NOT NULL,
                        PRIMARY KEY (setting, value, guild)
                    )
                    """
                )
            )
            await conn.execute(text("INSERT INTO settings (setting, value, guild) VALUES ('Team Role', 100, 1)"))
            await conn.execute(text("INSERT INTO settings (setting, value, guild) VALUES ('Team Role', 200, 1)"))
            await conn.execute(text("INSERT INTO settings (setting, value, guild) VALUES ('Mod Log Channel', 300, 1)"))

            await migrate_settings_pk(conn)

            pk_cols = await conn.run_sync(
                lambda sc: set(inspect(sc).get_pk_constraint("settings")["constrained_columns"])
            )
            self.assertEqual(pk_cols, {"setting", "guild"})

            rows = (await conn.execute(text("SELECT setting, value, guild FROM settings ORDER BY setting"))).fetchall()
            self.assertEqual(rows, [("Mod Log Channel", 300, 1), ("Team Role", 200, 1)])

            # Idempotent re-run
            await migrate_settings_pk(conn)
            rows_after = (
                await conn.execute(text("SELECT setting, value, guild FROM settings ORDER BY setting"))
            ).fetchall()
            self.assertEqual(rows_after, rows)

    async def test_v3_3_0_settings_pk_noop_when_table_missing(self) -> None:
        async with self.engine.begin() as conn:
            await migrate_settings_pk(conn)
            has_table = await conn.run_sync(lambda sc: inspect(sc).has_table("settings"))
        self.assertFalse(has_table)
