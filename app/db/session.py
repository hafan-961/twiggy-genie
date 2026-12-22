"""Async engine and session factory."""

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
    engine = create_async_engine(url, pool_pre_ping=True, connect_args={"prepare_threshold": None})
    return engine, async_sessionmaker(engine, expire_on_commit=False)
