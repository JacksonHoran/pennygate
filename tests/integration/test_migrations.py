import pathlib
import subprocess
import sys

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.anyio

_REPO_ROOT = pathlib.Path(__file__).parents[2]


async def test_migrations_match_the_models_and_roll_back(
    db_engine: AsyncEngine,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Its own database, because rolling back would break the other tests.
    async with db_engine.connect() as connection:
        await connection.execution_options(isolation_level="AUTOCOMMIT")
        await connection.execute(sa.text("CREATE DATABASE migration_check"))
    url = sa.make_url(database_url).set(database="migration_check")
    monkeypatch.setenv(
        "PENNYGATE_DATABASE_URL", url.render_as_string(hide_password=False)
    )

    def alembic(*arguments: str) -> None:
        subprocess.run(
            [sys.executable, "-m", "alembic", *arguments],
            check=True,
            cwd=_REPO_ROOT,
        )

    alembic("upgrade", "head")
    # Fails if a model changed without a migration.
    alembic("check")
    alembic("downgrade", "base")
    # Fails if the downgrade left anything behind.
    alembic("upgrade", "head")
