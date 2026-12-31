"""Application factory and lifespan."""

import contextlib
from collections.abc import AsyncIterator

from fastapi import FastAPI

from pennygate.api import admin
from pennygate.api import errors
from pennygate.api import health
from pennygate.api import middleware
from pennygate.core import logging as logging_module
from pennygate.core import settings as settings_module
from pennygate.db import session as db_session


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Creates and closes clients shared across requests.

    Creates the database engine, which connects on first use, so the app
    starts even when PostgreSQL is down. Later issues add the Redis and
    httpx clients here.

    Args:
        app: The application being started.

    Yields:
        Control to the running application.
    """
    engine = db_session.create_engine(app.state.settings)
    app.state.db_engine = engine
    app.state.db_sessionmaker = db_session.create_sessionmaker(engine)
    try:
        yield
    finally:
        await engine.dispose()


def create_app(settings: settings_module.Settings | None = None) -> FastAPI:
    """Builds the PennyGate application.

    Args:
        settings: Settings to use. Defaults to the cached process settings;
            tests pass their own.

    Returns:
        The configured FastAPI application.
    """
    app = FastAPI(
        title="PennyGate",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app_settings = settings or settings_module.get_settings()
    logging_module.configure_logging(app_settings)
    app.state.settings = app_settings
    # Middleware added later wraps middleware added earlier, so the request
    # ID must come after the error handlers to cover their log lines.
    errors.register_exception_handlers(app)
    app.add_middleware(middleware.RequestIdMiddleware)
    app.include_router(health.router)
    app.include_router(admin.router)
    return app
