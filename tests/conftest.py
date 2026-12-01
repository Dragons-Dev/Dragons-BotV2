from collections.abc import Iterator
import logging
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from utils.orm_database import Base, ORMDataBase


@pytest.fixture(autouse=True)
def _disable_custom_logger_file_io() -> Iterator[None]:
    """Prevent CustomLogger from creating real log files on disk during unit tests."""
    null_handler = logging.NullHandler()
    with patch("utils.logger._get_shared_file_handler", return_value=null_handler):
        yield


def mock_entity(entity_id: int, **attrs: Any) -> SimpleNamespace:
    """Create a lightweight mock Discord entity with an `id` and optional attributes."""
    return SimpleNamespace(id=entity_id, **attrs)


def make_mock_ctx(
    *,
    guild: Any = None,
    author: Any = None,
    bot: Any = None,
    channel: Any = None,
) -> MagicMock:
    """Create a mock discord.ApplicationContext with async respond/defer helpers."""
    ctx = MagicMock()
    ctx.guild = guild
    ctx.author = author
    ctx.bot = bot
    ctx.channel = channel
    ctx.respond = AsyncMock()
    ctx.defer = AsyncMock()
    ctx.response = MagicMock()
    ctx.response.send_message = AsyncMock()
    ctx.response.defer = AsyncMock()
    ctx.response.edit_message = AsyncMock()
    ctx.followup = MagicMock()
    ctx.followup.send = AsyncMock()
    return ctx


async def create_in_memory_db() -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Create an in-memory SQLite async engine with all ORM models registered and created."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    session_maker: async_sessionmaker[AsyncSession] = async_sessionmaker(engine, expire_on_commit=False)
    ORMDataBase._discover_models(SimpleNamespace(logger=None))  # type: ignore[arg-type]
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return engine, session_maker
