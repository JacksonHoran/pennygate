"""Alembic environment: runs migrations on the async engine."""

import asyncio

from alembic import context
from sqlalchemy import Connection
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine

from pennygate.core import logging as logging_module
from pennygate.core import settings as settings_module
from pennygate.db import base
from pennygate.db import models  # noqa: F401  # adds the tables to the metadata

# The URL goes straight to the engine, not through Alembic's options:
# those treat "%" as interpolation, which breaks URL-escaped passwords.
_settings = settings_module.get_settings()
_database_url = _settings.database_url.get_secret_value()


def run_migrations_offline() -> None:
    """Prints the migration SQL without connecting (``--sql``)."""
    context.configure(
        url=_database_url,
        target_metadata=base.Base.metadata,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def _run_migrations(connection: Connection) -> None:
    """Runs the migrations on an open connection.

    Args:
        connection: The connection to migrate.
    """
    context.configure(connection=connection, target_metadata=base.Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    """Connects to the database and runs the migrations."""
    engine = create_async_engine(_database_url, poolclass=pool.NullPool)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(_run_migrations)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    # Online only: log lines on stdout would corrupt the --sql output.
    logging_module.configure_logging(_settings)
    asyncio.run(run_migrations_online())
