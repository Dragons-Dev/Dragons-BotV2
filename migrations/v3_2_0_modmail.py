from sqlalchemy import Connection, inspect, text
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection

from utils.utils import VersionInfo

TARGET_VERSION = VersionInfo(3, 2, 0, "")


def _inspect_modmail_table(sync_conn: Connection) -> tuple[bool, bool]:
    inspector = inspect(sync_conn)
    if not inspector.has_table("modmail"):
        return False, False
    columns = {col["name"] for col in inspector.get_columns("modmail")}
    return True, "thread_id" in columns


async def migrate(conn: AsyncConnection) -> None:
    """
    Safely adds thread_id column to existing modmail table if present (using a savepoint so
    PostgreSQL transactions are never aborted), or creates the modmail table with the updated schema.
    """
    table_exists, has_thread_id = await conn.run_sync(_inspect_modmail_table)

    if table_exists and not has_thread_id:
        try:
            async with conn.begin_nested():
                await conn.execute(text("ALTER TABLE modmail ADD COLUMN thread_id BIGINT NULL"))
        except (OperationalError, DBAPIError):
            pass

    if not table_exists:
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS modmail (
                    uuid VARCHAR NOT NULL PRIMARY KEY,
                    user_id BIGINT NOT NULL,
                    guild_id BIGINT NOT NULL,
                    thread_id BIGINT NULL,
                    anon BOOLEAN NOT NULL DEFAULT FALSE
                )
                """
            )
        )
