"""Async database engine and session management."""

from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine

from pennygate.core import settings as settings_module


def create_engine(settings: settings_module.Settings) -> AsyncEngine:
    """Creates the async engine. It does not connect until first used.

    Args:
        settings: Settings that supply the database URL.

    Returns:
        The engine. The caller must dispose of it.
    """
    return create_async_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        # Keeps bound values out of exception messages, which are logged.
        hide_parameters=True,
    )


def create_sessionmaker(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    """Creates the factory for database sessions.

    Args:
        engine: The engine that sessions connect through.

    Returns:
        A factory whose sessions keep loaded attributes after a commit.
    """
    # Expired attributes reload on access, which fails outside an await.
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Provides one database session per request, as a FastAPI dependency.

    The caller must commit. FastAPI runs the code after ``yield`` once the
    response is sent, so a commit here could fail after the client was told
    the request succeeded. Uncommitted work is rolled back.

    Commit before calling a provider or streaming, even after only reading.
    A query opens a transaction that holds its pooled connection until it
    ends, so slow responses would otherwise use up the pool.

    Args:
        request: The current request.

    Yields:
        A session that is closed when the request ends.
    """
    sessionmaker: async_sessionmaker[AsyncSession] = (
        request.app.state.db_sessionmaker
    )
    async with sessionmaker() as session:
        yield session
