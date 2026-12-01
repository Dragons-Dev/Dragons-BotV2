from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection

from utils.utils import VersionInfo

TARGET_VERSION = VersionInfo(3, 3, 0, "")

_TABLE_INDEXES: dict[str, list[str]] = {
    "infractions": [
        "CREATE INDEX IF NOT EXISTS ix_infractions_user_id ON infractions (user_id)",
        "CREATE INDEX IF NOT EXISTS ix_infractions_guild ON infractions (guild)",
    ],
    "modmail": [
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_modmail_user_id ON modmail (user_id)",
        "CREATE INDEX IF NOT EXISTS ix_modmail_guild_id ON modmail (guild_id)",
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_modmail_thread_id ON modmail (thread_id)",
    ],
    "cached_attachments": [
        "CREATE INDEX IF NOT EXISTS ix_cached_attachments_channel_id ON cached_attachments (channel_id)",
        "CREATE INDEX IF NOT EXISTS ix_cached_attachments_message_id ON cached_attachments (message_id)",
        "CREATE INDEX IF NOT EXISTS ix_cached_attachments_attachment_id ON cached_attachments (attachment_id)",
        "CREATE INDEX IF NOT EXISTS ix_cached_attachments_created_at ON cached_attachments (created_at)",
    ],
    "archived_transcripts": [
        "CREATE INDEX IF NOT EXISTS ix_archived_transcripts_guild_id ON archived_transcripts (guild_id)",
        "CREATE INDEX IF NOT EXISTS ix_archived_transcripts_channel_id ON archived_transcripts (channel_id)",
        "CREATE INDEX IF NOT EXISTS ix_archived_transcripts_created_at ON archived_transcripts (created_at)",
    ],
}


def _inspect_schema(sync_conn: Connection) -> tuple[set[str], set[str]]:
    inspector = inspect(sync_conn)
    tables = set(inspector.get_table_names())
    cached_cols: set[str] = set()
    if "cached_attachments" in tables:
        cached_cols = {col["name"] for col in inspector.get_columns("cached_attachments")}
    return tables, cached_cols


async def _ensure_cached_attachment_created_at(conn: AsyncConnection, cached_cols: set[str]) -> None:
    if "created_at" in cached_cols:
        return
    try:
        async with conn.begin_nested():
            await conn.execute(
                text(
                    "ALTER TABLE cached_attachments ADD COLUMN created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP"
                )
            )
    except (OperationalError, DBAPIError):
        pass


async def _deduplicate_modmail(conn: AsyncConnection) -> None:
    """Removes duplicate modmail rows by user_id or thread_id before creating unique indexes."""
    await conn.execute(
        text(
            """
            DELETE FROM modmail
            WHERE uuid NOT IN (
                SELECT MIN(uuid) FROM modmail GROUP BY user_id
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            DELETE FROM modmail
            WHERE thread_id IS NOT NULL
              AND uuid NOT IN (
                  SELECT MIN(uuid) FROM modmail WHERE thread_id IS NOT NULL GROUP BY thread_id
              )
            """
        )
    )


async def migrate(conn: AsyncConnection) -> None:
    """
    Adds missing query indexes on moderation tables, enforces Modmail user_id/thread_id
    uniqueness, and adds created_at to cached_attachments for orphaned-attachment cleanup.
    """
    tables, cached_cols = await conn.run_sync(_inspect_schema)

    if "cached_attachments" in tables:
        await _ensure_cached_attachment_created_at(conn, cached_cols)

    if "modmail" in tables:
        await _deduplicate_modmail(conn)

    for table_name, statements in _TABLE_INDEXES.items():
        if table_name not in tables:
            continue
        for stmt in statements:
            try:
                async with conn.begin_nested():
                    await conn.execute(text(stmt))
            except (OperationalError, DBAPIError):
                pass
