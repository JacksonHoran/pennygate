import pytest
import redis.asyncio as redis_asyncio
import sqlalchemy
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.anyio

# Each isolation test runs twice and expects an empty store both times, so
# whichever run is second fails if the first one leaked.
_run_twice = pytest.mark.parametrize("run", [1, 2])


@_run_twice
async def test_committed_rows_do_not_leak_between_tests(
    db_session: AsyncSession, run: int
) -> None:
    # Not a TEMPORARY table: that would vanish with its connection, and hide
    # a broken rollback.
    await db_session.execute(
        sqlalchemy.text("CREATE TABLE IF NOT EXISTS isolation_check (run int)")
    )
    count = sqlalchemy.text("SELECT count(*) FROM isolation_check")
    assert await db_session.scalar(count) == 0

    await db_session.execute(
        sqlalchemy.text("INSERT INTO isolation_check VALUES (:run)"),
        {"run": run},
    )
    await db_session.commit()

    assert await db_session.scalar(count) == 1


@_run_twice
async def test_redis_keys_do_not_leak_between_tests(
    redis_client: redis_asyncio.Redis, run: int
) -> None:
    assert await redis_client.dbsize() == 0

    await redis_client.set("isolation-check", run)

    assert await redis_client.dbsize() == 1


async def test_migrations_enable_vector_extension(
    db_session: AsyncSession,
) -> None:
    extension = await db_session.scalar(
        sqlalchemy.text(
            "SELECT extname FROM pg_extension WHERE extname = 'vector'"
        )
    )

    assert extension == "vector"
