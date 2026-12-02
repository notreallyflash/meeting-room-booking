"""Database engine, session factory and the declarative base for models."""

from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings

# Predictable constraint names, so migrations can refer to them later.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """All ORM models inherit from this; Alembic reads Base.metadata."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


# Seconds to wait for a new connection. A scale-to-zero database (Neon) resumes
# within a few seconds; this bounds the wait if it cannot be reached at all.
CONNECT_TIMEOUT_SECONDS = 10


def create_engine_for(url: str) -> AsyncEngine:
    """The application's engine settings, in one place (tests build theirs here too).

    pool_pre_ping checks each pooled connection before handing it out. A hosted
    database that suspends when idle (Neon, after 5 minutes) closes every open
    connection; the ping notices, the dead connection is discarded and a fresh
    one is opened, so the first request after a quiet period does not fail.
    """
    return create_async_engine(
        url,
        pool_pre_ping=True,
        connect_args={"timeout": CONNECT_TIMEOUT_SECONDS},
    )


@lru_cache
def get_engine() -> AsyncEngine:
    return create_engine_for(get_settings().database_url)


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency that yields one session per request."""
    async with get_sessionmaker()() as session:
        yield session


DbSession = Annotated[AsyncSession, Depends(get_session)]
