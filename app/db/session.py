"""Async engine and session factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

Sessions = async_sessionmaker[AsyncSession]


def create_engine_and_sessions(url: str) -> tuple[AsyncEngine, Sessions]:
    # pool_pre_ping: Neon closes idle connections, so check before reusing one.
    # prepare_threshold=None: Neon's pooled connections don't support prepared statements.
    # hide_parameters: errors are logged, and what they were about can be a phone number.
    engine = create_async_engine(
        url,
        pool_pre_ping=True,
        connect_args={"prepare_threshold": None},
        hide_parameters=True,
    )
    return engine, async_sessionmaker(engine, expire_on_commit=False)


@asynccontextmanager
async def read_only(sessions: Sessions) -> AsyncIterator[AsyncSession]:
    """A session that only reads. Autocommit saves the round trips for BEGIN and ROLLBACK,
    which adds up: every tool call reads at least the login token."""
    async with sessions() as session:
        await session.connection(execution_options={"isolation_level": "AUTOCOMMIT"})
        yield session
