import pathlib
import subprocess
import sys
from collections.abc import AsyncIterator
from collections.abc import Iterator

import httpx2
import pytest
import redis.asyncio as redis_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.ext.asyncio import AsyncSession
from testcontainers.community import postgres
from testcontainers.community import redis as redis_testcontainer

from pennygate import main
from pennygate.core import settings
from pennygate.db import session as session_module

_TESTS_DIR = pathlib.Path(__file__).parent
_REPO_ROOT = _TESTS_DIR.parents[1]

ADMIN_TOKEN = "test-admin-token-" + "x" * 32


# Runs first so that the marker exists when pytest applies "-m".
@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Marks every test in this directory as an integration test."""
    # Pytest passes all collected tests here, including the unit tests.
    for item in items:
        if _TESTS_DIR in item.path.parents:
            item.add_marker(pytest.mark.integration)


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    """Runs all async tests and fixtures on one asyncio event loop.

    Session scope is required: pooled connections in the shared engine only
    work on the event loop that opened them.
    """
    return "asyncio"


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """Starts PostgreSQL, applies all migrations and provides its URL."""
    with postgres.PostgresContainer(
        "pgvector/pgvector:pg16", driver="asyncpg"
    ) as container:
        url = container.get_connection_url()
        # A subprocess, because alembic/env.py reads the cached settings,
        # reconfigures logging and starts its own event loop.
        with pytest.MonkeyPatch.context() as monkeypatch:
            monkeypatch.setenv("PENNYGATE_DATABASE_URL", url)
            subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", "head"],
                check=True,
                cwd=_REPO_ROOT,
            )
        yield url


@pytest.fixture(scope="session")
async def db_engine(
    anyio_backend: str, database_url: str
) -> AsyncIterator[AsyncEngine]:
    """Provides the app's engine, connected to the test database."""
    engine = session_module.create_engine(
        settings.Settings(_env_file=None, database_url=database_url)
    )
    yield engine
    await engine.dispose()


@pytest.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Provides a session whose work is rolled back after the test."""
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        # With savepoints, a commit in the code under test stays inside the
        # outer transaction, so the rollback below still undoes it.
        async with AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        ) as session:
            yield session
        await transaction.rollback()


@pytest.fixture
async def api_client(
    database_url: str, db_session: AsyncSession
) -> AsyncIterator[httpx2.AsyncClient]:
    """Provides a client for the app, whose routes use ``db_session``."""
    app = main.create_app(
        settings.Settings(
            _env_file=None, database_url=database_url, admin_token=ADMIN_TOKEN
        )
    )
    app.dependency_overrides[session_module.get_session] = lambda: db_session
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://pennygate.test",
    ) as client:
        yield client


@pytest.fixture(scope="session")
def redis_container() -> Iterator[redis_testcontainer.RedisContainer]:
    """Starts Redis."""
    with redis_testcontainer.RedisContainer("redis:7-alpine") as container:
        yield container


@pytest.fixture
async def redis_client(
    anyio_backend: str,
    redis_container: redis_testcontainer.RedisContainer,
) -> AsyncIterator[redis_asyncio.Redis]:
    """Provides a Redis client. The database is emptied after the test."""
    async with redis_asyncio.Redis(
        host=redis_container.get_container_host_ip(),
        port=int(redis_container.get_exposed_port(6379)),
    ) as client:
        yield client
        await client.flushdb()
