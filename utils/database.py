from datetime import datetime
from pathlib import Path
from typing import Any

import aiosqlite

from .logger import CustomLogger


def datetime_to_db(val: datetime) -> str:
    """Adapt datetime.datetime to ISO 8601 string."""
    return val.isoformat()


def db_to_datetime(val: bytes) -> datetime:
    """Convert ISO 8601 bytes to datetime.datetime object."""
    return datetime.fromisoformat(val.decode())


aiosqlite.register_adapter(datetime, datetime_to_db)
aiosqlite.register_converter("DATETIME", db_to_datetime)


class ShortTermStorage:
    def __init__(self, path: str | Path):
        self.db: aiosqlite.Connection | None = None
        self.logger: CustomLogger | None = None
        self.path: Path = Path(path)

    def _require_db(self) -> aiosqlite.Connection:
        if self.db is None:
            raise RuntimeError("ShortTermStorage is not initialized. Call setup() first.")
        return self.db

    async def setup(self, boot: datetime) -> None:
        """Create new tables in the database if they don't already exist."""
        self.logger = CustomLogger("shortstore", boot)
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.touch()
            self.logger.info("Created database path/file")
        self.db = await aiosqlite.connect(self.path, detect_types=1)
        async with self.db.cursor() as cursor:
            await cursor.execute("CREATE TABLE IF NOT EXISTS tagesschau (id TEXT, updated DATETIME, expires DATETIME)")
        await self.db.commit()
        self.logger.debug("ShortTermStorage set up!")

    async def close(self) -> None:
        if self.db is not None:
            await self.db.close()
            self.db = None

    async def enter_tagesschau_id(self, uuid: str, updated: datetime, expires: datetime) -> None:
        db = self._require_db()
        async with db.cursor() as cursor:
            await cursor.execute(
                "INSERT INTO tagesschau (id, updated, expires) VALUES (?, ?, ?)", (uuid, updated, expires)
            )
        await db.commit()

    async def get_tagesschau_id(self, uuid: str) -> dict[str, Any] | None:
        """Returns ID, Updated and Expires."""
        db = self._require_db()
        async with db.cursor() as cursor:
            await cursor.execute("SELECT * FROM tagesschau WHERE id = ?", (uuid,))
            resp = await cursor.fetchone()
        if resp is None:
            return None
        return {"id": uuid, "updated": resp[1], "expires": resp[2]}

    async def get_tagesschau_rows(self) -> list[dict[str, Any]]:
        """Returns first 50 entries ordered by expires: ID, Updated and Expires."""
        db = self._require_db()
        async with db.cursor() as cursor:
            await cursor.execute("SELECT * FROM tagesschau ORDER BY expires LIMIT 50")
            rows = await cursor.fetchall()
        return [{"id": resp[0], "updated": resp[1], "expires": resp[2]} for resp in rows]

    async def delete_tagesschau_id(self, uuid: str) -> None:
        db = self._require_db()
        async with db.cursor() as cursor:
            await cursor.execute("DELETE FROM tagesschau WHERE id = ?", (uuid,))
        await db.commit()
