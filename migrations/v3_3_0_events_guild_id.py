from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncConnection

from utils.utils import VersionInfo

TARGET_VERSION = VersionInfo(3, 3, 0, "")


def _get_events_table_state(sync_conn: Connection) -> tuple[bool, set[str], set[str]]:
    inspector = inspect(sync_conn)
    if not inspector.has_table("Events"):
        return False, set(), set()
    columns = {col["name"] for col in inspector.get_columns("Events")}
    indexes = {name for idx in inspector.get_indexes("Events") if (name := idx.get("name")) is not None}
    return True, columns, indexes


async def migrate(conn: AsyncConnection) -> None:
    """
    Safely adds guild_id column and index to the existing Events table for per-guild isolation.
    Idempotent on both SQLite and PostgreSQL without aborting the outer transaction.
    """
    has_table, columns, indexes = await conn.run_sync(_get_events_table_state)
    if not has_table:
        return

    if "guild_id" not in columns:
        await conn.execute(text('ALTER TABLE "Events" ADD COLUMN guild_id BIGINT NOT NULL DEFAULT 0'))

    if "ix_Events_guild_id" not in indexes:
        await conn.execute(text('CREATE INDEX IF NOT EXISTS "ix_Events_guild_id" ON "Events" (guild_id)'))
