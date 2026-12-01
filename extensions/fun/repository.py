from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
import typing as t
import uuid

import discord
from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from config import SERVER_TZ
from utils.classes import Confirmation, Event
from utils.logger import CustomLogger
from utils.orm_database.repository import BaseRepository

from .models import ConfirmationDB, Events

__all__ = ["EventRepository", "GuildEvent"]


class GuildEvent(Event):
    """Event domain object carrying guild_id isolation and integer guest IDs."""

    invites: list[int]  # type: ignore[assignment]
    guild_id: int

    def __init__(
        self,
        *,
        id: str,
        host: int,
        name: str,
        time: datetime,
        invites: list[int],
        mode: str,
        guild_id: int = 0,
    ) -> None:
        super().__init__(
            id=id,
            host=host,
            name=name,
            time=time,
            invites=invites,  # type: ignore[arg-type]
            mode=mode,
        )
        self.guild_id = guild_id

    def __repr__(self) -> str:
        return (
            f"<GuildEvent(id={self.id}, guild_id={self.guild_id}, host={self.host}, "
            f"name={self.name}, time={self.time}, invites={self.invites}, mode={self.mode})>"
        )


class EventRepository(BaseRepository):
    """Repository for Event and Confirmation operations."""

    def __init__(self, session_maker: async_sessionmaker[AsyncSession], logger: CustomLogger | None = None) -> None:
        super().__init__(session_maker)
        self.logger = logger

    def _log_info(self, message: str) -> None:
        if self.logger is not None:
            self.logger.info(message)

    def _log_error(self, message: str) -> None:
        if self.logger is not None:
            self.logger.error(message)

    async def create_confirmation(
        self, *, event_id: str, guest: int, confirmation: bool | None, reminders: list[int]
    ) -> None:
        """
        Creates a new confirmation for an event.
        """
        async with self.session() as session:
            reminders_db = ",".join(map(str, reminders))
            session.add(
                ConfirmationDB(event_id=event_id, user_id=guest, confirmation=confirmation, reminders=reminders_db)
            )
        self._log_info(f"Confirmation for {event_id} and user {guest} created")

    async def update_confirmation(
        self, *, event_id: str, guest: int, confirmation: bool | None = None, reminders: list[int] | None = None
    ) -> bool:
        """
        Updates a confirmation for an event.
        """
        try:
            async with self.session() as session:
                confirmation_obj: ConfirmationDB | None = await session.get(ConfirmationDB, (event_id, guest))
                if confirmation_obj is None:
                    return False
                if confirmation is not None:
                    confirmation_obj.confirmation = confirmation
                if reminders is not None:
                    confirmation_obj.reminders = ",".join(map(str, reminders))
                stored_reminders = confirmation_obj.reminders
            self._log_info(
                f"Confirmation for {event_id} and user {guest} updated to {confirmation} and/or reminders to {stored_reminders}"
            )
            return True
        except SQLAlchemyError:
            return False

    async def get_confirmation_for_event_and_user(self, *, event_id: str, guest: int) -> Confirmation | None:
        """
        Gets the confirmation for a user invited to the event.
        """
        async with self.session() as session:
            confirm: ConfirmationDB | None = await session.get(ConfirmationDB, (event_id, guest))
            if confirm is None:
                self._log_error(f"Confirmation not found by event_id {event_id} and user {guest}")
                return None
            reminders = [] if confirm.reminders == "" else list(map(int, confirm.reminders.split(",")))
            return Confirmation(
                event_id=confirm.event_id,
                guest=confirm.user_id,
                confirmation=confirm.confirmation,
                reminders=reminders,
            )

    async def get_confirmations_for_event(self, *, event_id: str) -> list[int]:
        """
        Gets all users that accepted the invitation for the event.
        """
        async with self.session() as session:
            query = select(ConfirmationDB.user_id).where(
                ConfirmationDB.event_id == event_id, ConfirmationDB.confirmation.is_(True)
            )
            users_ids = (await session.execute(query)).scalars().all()
            return list(users_ids)

    async def get_complete_confirmations_for_event(self, *, event_id: str) -> list[Confirmation]:
        """
        Gets all confirmations that accepted the invitation for the event.
        """
        async with self.session() as session:
            query = select(ConfirmationDB).where(
                ConfirmationDB.event_id == event_id, ConfirmationDB.confirmation.is_(True)
            )
            confirmations = (await session.execute(query)).scalars().all()
            res: list[Confirmation] = []
            for confirmation in confirmations:
                reminders = [] if confirmation.reminders == "" else list(map(int, confirmation.reminders.split(",")))
                res.append(
                    Confirmation(
                        event_id=confirmation.event_id,
                        guest=confirmation.user_id,
                        confirmation=confirmation.confirmation,
                        reminders=reminders,
                    )
                )
            return res

    async def get_all_confirmations_for_event(self, *, event_id: str) -> list[int]:
        """
        Gets all users that were invited to the event.
        """
        async with self.session() as session:
            query = select(ConfirmationDB.user_id).where(ConfirmationDB.event_id == event_id)
            users_ids = (await session.execute(query)).scalars().all()
            return list(users_ids)

    async def delete_confirmation_of_event(self, event_id: str) -> bool:
        """
        Deletes all confirmations that are linked to the given event id.
        """
        try:
            async with self.session() as session:
                await session.execute(delete(ConfirmationDB).where(ConfirmationDB.event_id == event_id))
            self._log_info(f"Deleted all confirmations for event: {event_id}")
            return True
        except SQLAlchemyError:
            return False

    async def create_event(
        self,
        *,
        host: int,
        name: str,
        time: datetime,
        invites: Sequence[discord.User | discord.Member],
        mode: t.Literal["OPEN", "CLOSED", "INVITE_ONLY"],
        guild_id: int = 0,
    ) -> str:
        """
        Creates a new event scoped to guild_id.
        """
        event_id = f"{host}{datetime.now(tz=SERVER_TZ)}-{uuid.uuid4().hex[:6]}"
        async with self.session() as session:
            session.add(
                Events(
                    id=event_id,
                    guild_id=int(guild_id),
                    host=int(host),
                    name=str(name),
                    time=time,
                    mode=mode,
                )
            )
            await session.flush()
            for invite in invites:
                session.add(ConfirmationDB(event_id=event_id, user_id=invite.id, confirmation=None, reminders="0"))
        self._log_info(f"Event created {event_id}")
        return event_id

    async def get_event_by_id(self, id: str, guild_id: int | None = None) -> GuildEvent | None:
        """
        Gets an event by ID, optionally verifying it belongs to guild_id.
        """
        async with self.session() as session:
            event = await session.get(Events, id)
            if event is None:
                self._log_error(f"Event not found by id {id}")
                return None
            if guild_id is not None and event.guild_id != guild_id:
                return None
            query = select(ConfirmationDB.user_id).where(
                ConfirmationDB.event_id == id, ConfirmationDB.confirmation.is_(True)
            )
            users = list((await session.execute(query)).scalars().all())
            return GuildEvent(
                id=event.id,
                guild_id=event.guild_id,
                host=event.host,
                name=event.name,
                time=event.time,
                invites=users,
                mode=event.mode,
            )

    async def get_events(self, guild_id: int | None = None) -> list[GuildEvent]:
        """
        Gets all events (optionally filtered by guild_id) without N+1 queries.
        """
        async with self.session() as session:
            query = select(Events)
            if guild_id is not None:
                query = query.where(Events.guild_id == guild_id)
            events = list((await session.execute(query)).scalars().all())
            if not events:
                return []

            event_ids = [ev.id for ev in events]
            conf_query = select(ConfirmationDB.event_id, ConfirmationDB.user_id).where(
                ConfirmationDB.event_id.in_(event_ids),
                ConfirmationDB.confirmation.is_(True),
            )
            conf_rows = (await session.execute(conf_query)).all()
            invites_by_event: dict[str, list[int]] = defaultdict(list)
            for ev_id, user_id in conf_rows:
                invites_by_event[ev_id].append(user_id)

            return [
                GuildEvent(
                    id=event.id,
                    guild_id=event.guild_id,
                    host=event.host,
                    name=event.name,
                    time=event.time,
                    invites=invites_by_event[event.id],
                    mode=event.mode,
                )
                for event in events
            ]

    @staticmethod
    def _apply_event_updates(
        event: Events,
        *,
        host: int | None,
        name: str | None,
        time: datetime | None,
        mode: str | None,
    ) -> None:
        updates = {"host": host, "name": name, "time": time, "mode": mode}
        for field, value in updates.items():
            if value is not None:
                setattr(event, field, value)

    async def update_event(
        self,
        *,
        id: str,
        host: int | None = None,
        name: str | None = None,
        time: datetime | None = None,
        mode: str | None = None,
        guild_id: int | None = None,
    ) -> bool:
        """
        Updates an event.
        """
        try:
            async with self.session() as session:
                event = await session.get(Events, id)
                if event is None:
                    return False
                if guild_id is not None and event.guild_id != guild_id:
                    return False
                self._apply_event_updates(event, host=host, name=name, time=time, mode=mode)
            self._log_info(f"Event {id} updated")
            return True
        except SQLAlchemyError:
            return False

    async def delete_event(self, id: str, guild_id: int | None = None) -> bool:
        try:
            async with self.session() as session:
                event = await session.get(Events, id)
                if event is None:
                    return False
                if guild_id is not None and event.guild_id != guild_id:
                    return False
                await session.execute(delete(ConfirmationDB).where(ConfirmationDB.event_id == id))
                await session.execute(delete(Events).where(Events.id == id))
            self._log_info(f"Deleted all confirmations for event: {id}")
            self._log_info(f"Event {id} deleted")
            return True
        except SQLAlchemyError:
            return False
