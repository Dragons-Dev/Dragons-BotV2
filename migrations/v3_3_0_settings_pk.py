from sqlalchemy import Connection, inspect, text
from sqlalchemy.ext.asyncio import AsyncConnection

from utils.utils import VersionInfo

TARGET_VERSION = VersionInfo(3, 3, 0, "")


def _needs_settings_pk_migration(sync_conn: Connection) -> bool:
    inspector = inspect(sync_conn)
    if not inspector.has_table("settings"):
        return False
    pk_info = inspector.get_pk_constraint("settings")
    pk_cols = set(pk_info.get("constrained_columns") or [])
    return pk_cols != {"setting", "guild"}


async def migrate(conn: AsyncConnection) -> None:
    """
    Rebuilds the legacy `settings` table so the primary key is `(setting, guild)` instead of
    `(setting, value, guild)`, deduplicating any conflicting rows per `(setting, guild)`.
    """
    if not await conn.run_sync(_needs_settings_pk_migration):
        return

    await conn.execute(
        text(
            """
            CREATE TABLE settings_new (
                setting VARCHAR NOT NULL,
                value BIGINT NOT NULL,
                guild BIGINT NOT NULL,
                PRIMARY KEY (setting, guild)
            )
            """
        )
    )
    await conn.execute(
        text(
            """
            INSERT INTO settings_new (setting, value, guild)
            SELECT setting, MAX(value), guild
            FROM settings
            GROUP BY setting, guild
            """
        )
    )
    await conn.execute(text("DROP TABLE settings"))
    await conn.execute(text("ALTER TABLE settings_new RENAME TO settings"))
