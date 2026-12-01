from collections.abc import Sequence

import discord
from sqlalchemy import select

from utils.orm_database.repository import BaseRepository

from .models import BotStatus

__all__ = ["BotStatusRepository"]


class BotStatusRepository(BaseRepository):
    """Repository for BotStatus operations."""

    async def create_bot_status(
        self, activity_type: discord.ActivityType, status: discord.Status, activity_name: str
    ) -> None:
        async with self.session() as session:
            session.add(BotStatus(activity_type=int(activity_type), status=str(status), activity_name=activity_name))

    async def edit_bot_status(
        self,
        id_: int,
        activity_type: discord.ActivityType | None = None,
        status: discord.Status | None = None,
        activity_name: str | None = None,
    ) -> None:
        async with self.session() as session:
            query = select(BotStatus).where(BotStatus.id == id_)
            result = (await session.execute(query)).scalar_one_or_none()
            if result is None:
                return
            if activity_type is not None:
                result.activity_type = int(activity_type)
            if status is not None:
                result.status = str(status)
            if activity_name is not None:
                result.activity_name = activity_name

    async def get_by_id(self, id_: int) -> BotStatus | None:
        """Fetch a single BotStatus entry by primary key."""
        async with self.session() as session:
            query = select(BotStatus).where(BotStatus.id == id_)
            return (await session.execute(query)).scalar_one_or_none()

    async def list_all(self) -> list[BotStatus]:
        """Return all BotStatus entries."""
        async with self.session() as session:
            query = select(BotStatus)
            return list((await session.execute(query)).scalars().all())

    async def get_bot_status(self, id_: int | None) -> BotStatus | Sequence[BotStatus] | None:
        """
        Gets the bot status from the database.
        Args:
            id_: Optional primary key to fetch a specific status.

        Returns:
            A BotStatus object, a list of BotStatus objects, or None.
        """
        if id_ is not None:
            return await self.get_by_id(id_)
        bot_statuses = await self.list_all()
        if not bot_statuses:
            return None
        if len(bot_statuses) == 1:
            return bot_statuses[0]
        return bot_statuses

    async def delete_bot_status(self, id_: int) -> None:
        async with self.session() as session:
            query = select(BotStatus).where(BotStatus.id == id_)
            result = (await session.execute(query)).scalar_one_or_none()
            if result is None:
                return
            await session.delete(result)
