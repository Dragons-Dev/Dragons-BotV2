from collections.abc import Sequence
from datetime import date, timedelta
import typing as t

import discord
from sqlalchemy import and_, delete, func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError

from utils.enums import StatTypeEnum
from utils.orm_database.repository import BaseRepository

from .models import UserStats

__all__ = ["UserStatsRepository"]


class UserStatsRepository(BaseRepository):
    """Repository for user statistics operations."""

    async def update_user_stat(
        self, user: discord.User | discord.Member, stat_type: StatTypeEnum, value: int, guild: discord.Guild
    ) -> None:
        """
        Atomically upsert a stat for the user. Automatically creates a new date row if necessary.
        :param user: the user to upsert the stat for
        :param stat_type: the Stat type to update
        :param value: the value to add
        :param guild: the guild associated with the stat
        :return: ``None``
        """
        today = date.today()
        update_stmt = (
            update(UserStats)
            .where(
                and_(
                    UserStats.user_id == user.id,
                    UserStats.stat_type == stat_type.value,
                    UserStats.guild_id == guild.id,
                    UserStats.day == today,
                )
            )
            .values(value=UserStats.value + value)
        )
        async with self.session() as session:
            result = t.cast(CursorResult[t.Any], await session.execute(update_stmt))
            if result.rowcount and result.rowcount > 0:
                return

            try:
                async with session.begin_nested():
                    session.add(
                        UserStats(
                            user_id=user.id,
                            stat_type=stat_type.value,
                            value=value,
                            guild_id=guild.id,
                            day=today,
                        )
                    )
            except IntegrityError:
                await session.execute(update_stmt)

    async def get_user_stat_days(
        self, user: discord.User | discord.Member, stat_type: StatTypeEnum, guild: discord.Guild, days_back: int
    ) -> Sequence[UserStats]:
        """
        Returns the stats for the specified date range
        :param user: the User to retrieve the stats for
        :param stat_type: the type of stat to return
        :param guild: the specific guild to retrieve the stats for
        :param days_back: ``int`` the date range to retrieve stats for
        :return: ``Sequence[UserStats]`` an iterable with ``UserStats`` objects
        """
        start_date = date.today() - timedelta(days=days_back)
        async with self.session() as session:
            query = (
                select(UserStats)
                .where(
                    and_(
                        UserStats.user_id == user.id,
                        UserStats.stat_type == stat_type.value,
                        UserStats.guild_id == guild.id,
                        UserStats.day >= start_date,
                    )
                )
                .order_by(UserStats.day.desc())
            )
            result = (await session.execute(query)).scalars().all()
            return result

    async def get_user_stat_total(
        self, user: discord.User | discord.Member, stat_type: StatTypeEnum, guild: discord.Guild
    ) -> int:
        """
        Returns an int consisting of all values this user has for the stat.
        :param user: the User to retrieve the stats for
        :param stat_type: the type of stat to return
        :param guild: the specific guild to retrieve the stats for
        :return: ``int`` sum of the values
        """
        async with self.session() as session:
            query = select(func.sum(UserStats.value)).where(
                and_(
                    UserStats.user_id == user.id, UserStats.stat_type == stat_type.value, UserStats.guild_id == guild.id
                )
            )
            result = (await session.execute(query)).scalar_one_or_none()
            return result or 0

    async def delete_user_stats(
        self, user: discord.User | discord.Member | None, stat_type: StatTypeEnum, guild: discord.Guild | None
    ) -> None:
        """
        Bulk-deletes all stats of a user for a specific stat type and/or guild.
        :param user: the User to delete the stats for
        :param stat_type: the type of stat to delete
        :param guild: the specific guild to delete the stats for
        :return: ``None``
        """
        conditions = [UserStats.stat_type == stat_type.value]
        if user is not None:
            conditions.append(UserStats.user_id == user.id)
        if guild is not None:
            conditions.append(UserStats.guild_id == guild.id)
        if len(conditions) == 1:
            return

        async with self.session() as session:
            await session.execute(delete(UserStats).where(and_(*conditions)))
